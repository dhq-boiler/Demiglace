"""Real botocore request serialization and retry logic; replace the HTTP transport before creating clients."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from boto3.session import Session
from botocore.awsrequest import AWSResponse
from botocore.exceptions import ReadTimeoutError

import aws_inventory
from aws_reclaim import Ec2Recovery, dispatch_once, monitor_dispatch
from aws_reclaim_test import ReclaimFixture
from aws_reclaim_witness import head


class Body:
    def __init__(self, xml):
        self.data = xml.encode()

    def stream(self):
        yield self.data


class RecoverySDK(ReclaimFixture):
    def setUp(self):
        self.http = self.enterContext(patch("botocore.httpsession.URLLib3Session.send"))
        super().setUp()
        self.calls, self.options = [], []
        self.approved = Ec2Recovery(head(self.lease,"bound"))
        self.http.side_effect = self.exchange
        self.dry, self.effect = "DryRunOperation", "ok"
        self.on_check = lambda gone:self.resources(gone=gone)
        self.permitted = True
        self.enterContext(patch.dict(os.environ, {
            "AWS_MAX_ATTEMPTS":"8","AWS_RETRY_MODE":"adaptive",
            "AWS_ENDPOINT_URL_EC2":"https://example.invalid/",
            "AWS_DEFAULT_REGION":"us-west-2",
        }))

        def actual_sdk(service, region, credentials):
            with patch.object(aws_inventory.boto3,"Session",Session):
                client = aws_inventory.recovery_client(service,region,credentials)
            self.options.append((client.meta.region_name,client.meta.endpoint_url,
                                 client.meta.config.retries,client.meta.config.proxies))
            return client
        self.enterContext(patch("aws_reclaim.recovery_client",side_effect=actual_sdk))

    def exchange(self, request):
        body = request.body.decode("ascii") if isinstance(request.body,bytes) else request.body
        query = parse_qs(body, strict_parsing=True)
        self.calls.append((request.url,request.method,query,request.headers.get("X-Amz-Security-Token")))
        dry = query.get("DryRun")==["true"]
        effect = self.dry if dry else self.effect
        if dry and effect=="DryRunOperation":
            self.on_check(query["Action"]==["DeleteVolume"])
        status = 200
        if effect=="timeout":
            raise ReadTimeoutError(endpoint_url="https://example.invalid/private-message")
        if effect in ("DryRunOperation","UnauthorizedOperation","InternalError","RequestLimitExceeded"):
            status = {"DryRunOperation":412,"UnauthorizedOperation":403,
                      "RequestLimitExceeded":429,"InternalError":500}[effect]
            xml = (f"<Response><Errors><Error><Code>{effect}</Code><Message>private-message</Message>"
                   "</Error></Errors><RequestID>fixture</RequestID></Response>")
        elif query["Action"]==["TerminateInstances"]:
            target = self.vm if effect=="ok" else "i-aabbccdd"
            xml = ("<TerminateInstancesResponse><requestId>fixture</requestId>"
                   f"<instancesSet><item><instanceId>{target}</instanceId><currentState>"
                   "<code>32</code><name>shutting-down</name></currentState></item></instancesSet>"
                   "</TerminateInstancesResponse>")
        else:
            xml = "<DeleteVolumeResponse><requestId>fixture</requestId><return>true</return></DeleteVolumeResponse>"
        return AWSResponse(request.url,status,{"content-type":"text/xml"},Body(xml))

    def submit(self):
        return dispatch_once(self.folder,self.lease,self.refresh,self.approved,
                             witness=self.witness,creation_settled=True,permitted=lambda _:self.permitted)

    def process(self):
        prior = json.loads((self.folder/"journal.json").read_bytes())
        monitor_dispatch(self.folder,self.lease,prior,self.refresh,self.approved,self.witness,lambda _:self.permitted)

    def check_calls(self, *expected):
        self.assertEqual(len(self.calls),len(expected))
        for (url,method,query,token), (action,dry) in zip(self.calls,expected):
            self.assertEqual(url,"https://ec2.ap-northeast-1.amazonaws.com/")
            self.assertEqual(method,"POST")
            self.assertEqual(token,b"temporary")
            target = {"InstanceId.1":[self.vm]} if action=="TerminateInstances" else {"VolumeId":[self.disk]}
            fields = {"Action":[action],"Version":["2016-11-15"],**target}
            if dry:
                fields["DryRun"]=["true"]
            self.assertEqual(query,fields)
        for region,endpoint,retries,proxies in self.options:
            self.assertEqual(region,"ap-northeast-1")
            self.assertEqual(endpoint,"https://ec2.ap-northeast-1.amazonaws.com")
            self.assertEqual(retries,{"mode":"standard","total_max_attempts":1})
            self.assertEqual(proxies,{})
        for path in self.folder.iterdir():
            if path.suffix in {".intent",".unsent",".ack",".alert"}:
                for private in (b"private-message",b"temporary",b"Authorization"):
                    self.assertNotIn(private,path.read_bytes())

    def test_each_operation_is_checked_then_sent_once_with_no_extra_options(self):
        for gone, action in ((False,"Terminate"),(True,"DeleteDisk")):
            self.decide(gone)
            self.resources(gone=gone)
            self.assertEqual(self.submit(),"accepted")
            self.assertEqual(self.submit(),"reconcile")
            self.assertTrue((self.folder/(action+".ack")).exists())
            self.assertEqual(self.witness.inspect(self.lease),(action,action))
        self.check_calls(("TerminateInstances",True),("TerminateInstances",False),
                         ("DeleteVolume",True),("DeleteVolume",False))

    def test_pending_permission_never_reserves_or_sends(self):
        self.decide()
        for result in ("UnauthorizedOperation","ok","InternalError","RequestLimitExceeded","timeout"):
            with self.subTest(result=result):
                self.calls.clear()
                self.dry = result
                self.resources()
                self.process()
                self.check_calls(("TerminateInstances",True))
                self.assertEqual(self.witness.inspect(self.lease),("bound","bound"))
                self.assertFalse((self.folder/"Terminate.intent").exists())
                self.assertEqual(len(list(self.folder.glob("*-vm-held.alert"))),1)
                self.assertFalse(list(self.folder.glob("*-unknown.alert")))

    def test_mutable_refresh_result_cannot_change_the_sending_identity(self):
        self.decide()
        self.resources()
        values = ["temporary"]*3
        self.refresh.return_value = values
        with patch("aws_reclaim.inventory", wraps=aws_inventory.inventory) as observed:
            def checked(lease,credentials,expires,**kwargs):
                result = aws_inventory.inventory(lease,credentials,expires,**kwargs)
                values[:] = ["other"]*3
                return result
            observed.side_effect = checked
            self.assertEqual(self.submit(),"accepted")
        self.check_calls(("TerminateInstances",True),("TerminateInstances",False))

    def test_expired_decision_during_dry_run_does_not_consume_the_witness(self):
        self.decide()
        self.resources()
        def expire(gone):
            prior = json.loads((self.folder/"journal.json").read_bytes())
            prior["at"] = (datetime.now(timezone.utc)-timedelta(seconds=31)).isoformat()
            self.save("journal",prior)
        self.on_check = expire
        self.assertEqual(self.submit(),"inspect")
        self.check_calls(("TerminateInstances",True))
        self.assertEqual(self.witness.inspect(self.lease),("bound","bound"))

    def test_cancel_after_permission_does_not_send(self):
        self.decide(True)
        self.resources(gone=True)
        self.on_check = lambda gone:setattr(self,"permitted",False)
        self.assertEqual(self.submit(),"inspect")
        self.check_calls(("DeleteVolume",True))
        self.assertEqual(self.witness.inspect(self.lease),("bound","bound"))
        self.assertFalse((self.folder/"DeleteDisk.intent").exists())

    def test_reattached_disk_after_dry_run_never_reaches_deletion(self):
        self.decide(True)
        self.resources(gone=True)
        self.on_check = lambda gone:self.resources(gone=gone,link=self.vm)
        self.process()
        self.check_calls(("DeleteVolume",True))
        self.assertEqual(self.witness.inspect(self.lease),("bound","bound"))
        self.assertFalse((self.folder/"DeleteDisk.intent").exists())
        self.assertEqual(len(list(self.folder.glob("*-disk-held.alert"))),1)

    def test_new_attached_address_after_dry_run_prevents_termination(self):
        self.decide()
        self.resources()
        self.on_check = lambda gone:self.resources(unrelated=True)
        self.process()
        self.check_calls(("TerminateInstances",True))
        self.assertEqual(self.witness.inspect(self.lease),("bound","bound"))
        self.assertFalse((self.folder/"Terminate.intent").exists())
        self.assertEqual(len(list(self.folder.glob("*-vm-held.alert"))),1)

    def test_wrong_approval_never_uses_credentials(self):
        self.decide()
        self.approved = Ec2Recovery(head(dict(self.lease,account="555555555555"),"bound"))
        self.process()
        self.refresh.assert_not_called()
        self.check_calls()

    def test_wrong_role_cannot_trigger_permission_check(self):
        self.decide()
        self.identity("DemiglaceTrialLaunch")
        self.process()
        self.check_calls()
        self.assertFalse((self.folder/"Terminate.intent").exists())

    def test_last_role_check_is_mandatory_even_with_permission(self):
        self.decide(True)
        self.resources(gone=True)
        self.on_check = lambda gone:self.identity("DemiglaceTrialLaunch")
        self.process()
        self.check_calls(("DeleteVolume",True))
        self.assertEqual(self.witness.inspect(self.lease),("bound","bound"))
        self.assertFalse((self.folder/"DeleteDisk.intent").exists())
        self.sts.assert_no_pending_responses()

    def test_another_monitor_reserved_while_permission_check_was_in_flight(self):
        self.decide()
        self.resources()
        def reserve(gone):
            self.witness.claim(self.lease,"Terminate")
            self.resources()
        self.on_check = reserve
        self.process()
        self.check_calls(("TerminateInstances",True))
        self.assertEqual(self.witness.inspect(self.lease),("Terminate","Terminate"))
        self.assertFalse((self.folder/"Terminate.intent").exists())
        self.ec2.assert_no_pending_responses()

    def test_stop_after_reservation_is_held_and_never_submitted(self):
        self.decide()
        self.resources()
        claim = self.witness.claim
        def reserve(*args):
            result = claim(*args)
            self.permitted = False
            return result
        with patch.object(self.witness,"claim",side_effect=reserve):
            self.process()
        self.permitted = True
        self.process()
        self.check_calls(("TerminateInstances",True))
        self.assertTrue((self.folder/"Terminate.unsent").exists())
        self.assertEqual(len(list(self.folder.glob("*-vm-held.alert"))),1)
        self.assertFalse(list(self.folder.glob("*-unknown.alert")))

    def check_lost(self, effect, gone):
        self.decide(gone)
        before = Path(self.enterContext(TemporaryDirectory()))/"before"
        shutil.copytree(self.folder,before)
        self.effect = effect
        self.resources(gone=gone)
        self.process()
        self.process()
        action = "DeleteDisk" if gone else "Terminate"
        self.assertTrue((self.folder/(action+".intent")).exists())
        self.assertFalse((self.folder/(action+".ack")).exists())
        self.assertEqual(len(list(self.folder.glob("*-unknown.alert"))),1)
        self.folder = before
        self.witness = self.connect()
        self.assertEqual(self.submit(),"reconcile")
        self.refresh.assert_called_once()
        operation = "DeleteVolume" if gone else "TerminateInstances"
        self.check_calls((operation,True),(operation,False))

    def test_throttled_vm_is_not_retried_on_restore(self):
        self.check_lost("RequestLimitExceeded",False)

    def test_unconfirmed_disk_response_is_not_retried_on_restore(self):
        self.check_lost("timeout",True)

    def test_server_error_does_not_retry_delete(self):
        self.check_lost("InternalError",True)

    def test_mismatched_vm_never_gets_acknowledged(self):
        self.check_lost("other",False)


if __name__=="__main__":
    unittest.main()
