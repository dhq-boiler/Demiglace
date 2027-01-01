"""Synthetic owner-gate, evidence and cleanup checks. No initialization, sign-in, or cloud call."""
import base64
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock
from zipfile import ZipFile

from PIL import Image

import operator_trial as op
from stack_test import NOW, PLAN, VM


def png(i, color="white"):
    im=Image.new("RGB",(360,216),color)
    im.putpixel((10,90),(0,0,0))
    im.putpixel((5,190),(i,0,0))
    b=BytesIO()
    im.save(b,format="PNG")
    return base64.b64encode(b.getvalue()).decode()


def example():
    return dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=True,session=3,phase="done",
                 steps=dict(covered=210,before=470,invoked=690,observed=760,end=770),
                 frames=[png(i) for i in range(4)])


class Safety(unittest.TestCase):
    def setUp(self):
        p=patch.object(socket.socket,"connect",side_effect=AssertionError("offline only"))
        p.start()
        self.addCleanup(p.stop)
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.trial=op.Trial.__new__(op.Trial)
        self.trial.f=Path(folder.name)
        self.trial.t=PLAN["token"]
        self.trial.p=PLAN
        self.trial.machine="fake:stateMachine:demo"
        self.trial.table="test"
        self.trial.bucket="fixture"
        self.trial.states=MagicMock()
        self.trial.s3=MagicMock()
        self.trial.db=MagicMock()

    def test_guest_stops_name_a_fixed_stage_and_cannot_transfer_other_fields(self):
        stages=("exercise","task-setup","task-register","task-check","task-start",
                "task-observe","task-timeout","task-exit","task-receipt")
        for phase in stages:
            with self.subTest(phase=phase):
                failure=dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=False,phase=phase)
                with self.assertRaises(op.GuestFailure) as outcome:
                    op.check_output(json.dumps(failure).encode(),PLAN,VM)
                self.assertEqual(outcome.exception.phase,phase)
                for changes in (dict(phase="unknown"),dict(phase=["task-start"]),dict(instance="other"),
                                dict(kit="other"),dict(attempt="other"),dict(log="detail"),dict(frames=[])):
                    with self.assertRaises(op.Halt) as invalid:
                        op.check_output(json.dumps(dict(failure,**changes)).encode(),PLAN,VM)
                    self.assertNotIsInstance(invalid.exception,op.GuestFailure)

    def test_owner_witness_expires_missing_balance_is_not_zero(self):
        req=dict(attempt=PLAN["token"],free=True,onCall=True,month="2027-01",committed=2500,confirmed=NOW)
        prices=dict(issued=NOW,estimate=dict(reserved=500))
        op.validate_budget(req,PLAN,prices,NOW)
        for changes in [dict(committed=None),dict(committed=-1),dict(committed=2501),dict(confirmed=NOW-3600),
                        dict(attempt="other"),dict(free=False),dict(onCall=False),dict(month="2026-12")]:
            with self.assertRaises(op.Halt):
                op.validate_budget(dict(req,**changes),PLAN,prices,NOW)
        with self.assertRaises(op.Halt):
            op.validate_budget(req,PLAN,prices,NOW+721)

    def test_owner_pause_blocks_probe_and_send_before_any_service_call(self):
        t=self.trial
        (t.f/"HOLD").touch()
        for action in (t.probe,t.start):
            with self.assertRaisesRegex(op.Halt,"owner paused"):
                action()
        for client in (t.db,t.s3,t.states):
            self.assertEqual(client.mock_calls,[])

    def test_pending_balance_cannot_be_overridden_by_a_stale_zero_or_by_a_probe(self):
        t=self.trial
        t.slot=lambda:t.f/"reservation"
        op.save(t.f/"owner.json",dict(attempt=t.t,month="2027-01",confirmed=NOW,free=True,onCall=True,committed=0))
        (t.f/"BUDGET_PENDING").touch()
        op.gate(t.f,"probe")
        for action in ("status","observe","stop","audit","clean","retrieve"):
            op.gate(t.f,action)
        with patch.object(op,"collect") as price,self.assertRaisesRegex(op.Halt,"budget pending"):
            t.start()
        price.assert_not_called()
        for client in (t.db,t.s3,t.states):
            self.assertEqual(client.mock_calls,[])
        self.assertFalse(t.slot().exists())
        self.assertFalse((t.f/"submission.json").exists())

    def test_pause_while_retrieving_quote_prevents_reservation_and_upload(self):
        t=self.trial
        t.slot=lambda:t.f/"reservation"
        t.probe=MagicMock()
        t.row=MagicMock(return_value=None)
        op.save(t.f/"owner.json",dict(attempt=t.t,month="2027-01",confirmed=NOW,free=True,onCall=True,committed=0))
        def changing():
            (t.f/"BUDGET_PENDING").touch()
            return dict(issued=NOW,s3=t.p["s3"],estimate=dict(reserved=76))
        with patch.object(op,"collect",side_effect=changing),patch.object(op,"NOW",return_value=NOW):
            with self.assertRaisesRegex(op.Halt,"budget pending"):
                t.start()
        self.assertFalse(t.slot().exists())
        t.s3.put_object.assert_not_called()
        t.states.start_execution.assert_not_called()

    def test_japan_budget_year_rolls_over_before_aws_billing_month(self):
        def periods(stamp):
            return op.cost_periods(int(datetime.fromisoformat(stamp+"+00:00").timestamp()))
        self.assertEqual(periods("2026-12-31T14:59:59")["budgetMonth"],"2026-12")
        january=dict(budgetMonth="2027-01",awsMonth="2026-12",
                     fromInclusive="2026-12-31T15:00:00+00:00",toExclusive="2027-01-31T15:00:00+00:00")
        self.assertEqual(periods("2026-12-31T15:00:00"),january)
        self.assertEqual(periods("2026-12-31T23:59:59"),january)
        self.assertEqual(periods("2027-01-01T00:00:00"),dict(january,awsMonth="2027-01"))
        self.assertEqual(periods("2027-01-31T15:00:00")["budgetMonth"],"2027-02")
        self.assertEqual(periods("2028-02-29T14:59:59")["toExclusive"],"2028-02-29T15:00:00+00:00")

    def test_guest_bounded_frames_session_timings_and_no_extra_fields(self):
        good=example()
        op.check_output(json.dumps(good).encode(),PLAN,VM)
        for changes in [dict(instance="other"),dict(kit="other"),dict(attempt="other"),dict(ok=False),
                     dict(session=0),dict(fullDesktop="unused"),dict(frames=good["frames"][:3]),
                     dict(frames=[png(1)]*4),dict(frames=[png(0,"magenta")]+good["frames"][1:]),
                     dict(steps=dict(good["steps"],observed=100)),dict(steps=dict(good["steps"],extra="unused"))]:
            with self.assertRaises(op.Halt):
                op.check_output(json.dumps(dict(good,**changes)).encode(),PLAN,VM)

    def test_release_requires_two_independent_observations_and_concluded_execution(self):
        t=self.trial
        a=datetime.now(timezone.utc)
        t.states.describe_execution.return_value=dict(status="SUCCEEDED",startDate=a,stopDate=a+timedelta(seconds=100))
        t.row=MagicMock(return_value={"verified":True})
        def step(name,seconds):
            return dict(type="TaskStateExited",stateExitedEventDetails=dict(name=name,
                        output=json.dumps({"scan":{"state":"empty","at":seconds}})))
        first=step("Inspect",NOW)
        for rows in ([],[first],[first,step("Confirm",NOW+29)],[first,step("Inspect",NOW+40)]):
            t.history=MagicMock(return_value=rows)
            with self.assertRaises(op.Halt):
                t.clean()
            t.s3.delete_object.assert_not_called()
        t.history=MagicMock(return_value=[first,step("Confirm",NOW+31)])
        base=t.f
        for cause in (None,"arbitrary detail","deadline","stop","invalid","future","expired","unverified"):
            with self.subTest(cause=cause):
                t.f=base/str(cause)
                t.f.mkdir()
                record={"v":{"S":"true"}}
                if cause:
                    record["reason"]={"S":cause}
                t.row=MagicMock(return_value=record)
                t.audit()
                saved=json.loads((t.f/"recovery.json").read_bytes())
                self.assertTrue(saved["termination"])
                self.assertEqual(saved.get("terminationReason"),None if cause=="arbitrary detail" else cause)
                self.assertNotIn("arbitrary detail",str(saved))

    def test_unexpected_key_never_removed(self):
        t=self.trial
        t.audit=MagicMock()
        t.s3.list_objects_v2.return_value={"Contents":[{"Key":"unexpected","Size":12}]}
        with self.assertRaises(op.Halt):
            t.clean()
        t.s3.delete_object.assert_not_called()

    def test_bad_guest_result_stops_activity_without_stopping_recovery(self):
        for reason in [op.Halt("invalid frame"),op.GuestFailure("exercise")]:
            t=self.trial
            if not (t.f/"submission.json").exists():
                op.save(t.f/"submission.json",dict(at=NOW,request=dict(slot=t.t,kit=t.p["kit"])))
            t.states.describe_execution.side_effect=[dict(status="RUNNING"),dict(status="SUCCEEDED")]
            t.row=MagicMock(return_value=None)
            t.mark=MagicMock()
            t.retrieve=MagicMock(side_effect=reason)
            t.audit=MagicMock()
            with patch.object(op.time,"sleep"),patch.object(op,"NOW",return_value=NOW):
                with self.assertRaises(type(reason)):
                    t.observe(maintain=True)
            t.retrieve.assert_called_once()
            t.audit.assert_called_once()
            self.assertEqual([c.args[0] for c in t.mark.call_args_list],["active","stop"])
            t.states.start_execution.assert_not_called()

    def test_stop_matches_frozen_submission_and_does_not_restart_the_workflow(self):
        t=self.trial
        path=t.f/"submission.json"
        op.save(path,dict(at=NOW,request=dict(slot="wrong",kit=t.p["kit"])))
        with self.assertRaises(op.Halt):
            t.stop()
        t.db.put_item.assert_not_called()
        path.write_text(json.dumps(dict(at=NOW,request=dict(slot=t.t,kit=t.p["kit"]))))
        t.stop()
        args=t.db.put_item.call_args.kwargs
        self.assertEqual(args["TableName"],t.table)
        self.assertEqual(args["Item"]["k"],{"S":"beat"})
        self.assertEqual(args["Item"]["value"],{"S":"stop"})
        self.assertIn("attribute_exists",args["ConditionExpression"])
        t.states.start_execution.assert_not_called()

    def test_stalled_cloud_observer_triggers_stop_and_keeps_reading(self):
        t=self.trial
        def scan(age,state):
            return dict(timestamp=datetime.fromtimestamp(NOW-age,timezone.utc),type="TaskStateExited",
                        stateExitedEventDetails=dict(name="Inspect",output=json.dumps({"scan":{"state":state}})))
        for age,state,accepted in [(89,"watching",True),(90,"watching",False),
                                   (1,"unknown",False),(1,"empty",True),(1,"unexpected",False)]:
            t.states.get_execution_history.return_value=dict(events=[scan(age,state)])
            self.assertEqual(t.monitor_recent(NOW),accepted)
        t.states.get_execution_history.return_value=dict(events=[scan(92,"watching")])
        op.save(t.f/"submission.json",dict(at=NOW-95,request=dict(slot=t.t,kit=t.p["kit"])))
        t.mark=MagicMock()
        t.audit=MagicMock()
        t.row=MagicMock(return_value=None)
        t.retrieve=MagicMock(return_value=False)
        t.states.describe_execution.side_effect=[dict(status="RUNNING"),dict(status="SUCCEEDED")]
        with patch.object(op.time,"sleep"),patch.object(op,"NOW",return_value=NOW):
            with self.assertRaisesRegex(op.Halt,"uncertain cloud observation"):
                t.observe(maintain=True)
        self.assertEqual([c.args[0] for c in t.mark.call_args_list],["active","stop"])
        t.audit.assert_called_once()
        t.states.start_execution.assert_not_called()

    def test_only_bound_failure_allows_conditional_cleanup(self):
        t=self.trial
        failed=dict(attempt=t.t,instance=VM,kit=t.p["kit"],ok=False,phase="exercise")
        t.audit=MagicMock()
        t.row=MagicMock(return_value=dict(v=dict(S=json.dumps(dict(vm=VM)))))
        t.s3.head_object.return_value={"ETag":"observed"}
        for candidate in [dict(failed,phase="arbitrary"),dict(failed,account="other"),
                          dict(failed,instance="elsewhere"),dict(failed,ok=0)]:
            raw=json.dumps(candidate).encode()
            t.objects=MagicMock(return_value={"result.json":len(raw)})
            t.s3.get_object.side_effect=lambda **kwargs:{"Body":BytesIO(raw)}
            with self.assertRaises(op.Halt):
                t.clean()
            self.assertFalse((t.f/"failure.json").exists())
            t.s3.delete_object.assert_not_called()
        raw=json.dumps(failed).encode()
        t.objects=MagicMock(side_effect=[{"result.json":len(raw)},{"result.json":len(raw)},{}])
        t.clean()
        self.assertFalse((t.f/"evidence/proof.json").exists())
        self.assertEqual(json.loads((t.f/"failure.json").read_text())["phase"],"exercise")
        t.s3.delete_object.assert_called_once_with(Bucket=t.bucket,Key="result.json",IfMatch="observed")

    def test_no_partial_cleanup_when_second_object_changed(self):
        t=self.trial
        t.audit=MagicMock()
        t.row=MagicMock(return_value=dict(v=dict(S=json.dumps(dict(vm=VM)))))
        raw=json.dumps(example()).encode()
        t.objects=MagicMock(return_value={"kit.zip":100,"result.json":len(raw)})
        checksum=base64.b64encode(bytes.fromhex(t.p["kit"])).decode()
        t.s3.head_object.return_value={"ETag":"observed","ChecksumSHA256":checksum}
        t.s3.get_object.side_effect=[{"Body":BytesIO(raw)},{"Body":BytesIO(b"changed")}]
        with self.assertRaisesRegex(op.Halt,"unknown result"):
            t.clean()
        t.s3.delete_object.assert_not_called()

    def test_malformed_or_duplicate_verdict_never_becomes_a_failure_receipt(self):
        good=json.dumps(example()).encode()
        for payload in (b"[",b"[]",b'{"ok":false,'+good[1:],b'{"phase":"done",'+good[1:],
                        json.dumps(dict(example(),frames=["?"]*4)).encode(),
                        json.dumps(dict(example(),steps=None)).encode()):
            with self.assertRaises(op.Halt) as context:
                op.check_output(payload,PLAN,VM)
            self.assertNotIsInstance(context.exception,op.GuestFailure)

    def test_result_url_only_allows_the_regional_conditional_put(self):
        session=op.boto3.Session(aws_access_key_id="fixture",aws_secret_access_key="fixture",
                                 aws_session_token="fixture",region_name=op.REGION)
        s3=session.client("s3",config=op.SINGLE.merge(op.Config(signature_version="s3v4",
            s3={"addressing_style":"virtual"},request_checksum_calculation="when_required")))
        url=op.signed_return(s3,"dg50-"+PLAN["token"])["return"]
        for invalid in (url.replace("result.json","kit.zip"),url.replace("https://","http://"),
                        url.replace("ap-northeast-1","us-west-2"),url.replace("1800","3600"),
                        url.replace("if-none-match","authorization"),url+"a"*2100):
            with patch.object(s3,"generate_presigned_url",return_value=invalid),self.assertRaises(op.Halt):
                op.signed_return(s3,"dg50-"+PLAN["token"])

    def test_launch_timeout_never_creates_another_execution(self):
        t=self.trial
        t.slot=lambda:t.f/"lock"
        t.probe=MagicMock()
        t.row=MagicMock(return_value=None)
        t.mark=MagicMock()
        t.observe=MagicMock()
        kit=b"fake"
        (t.f/"fixture.zip").write_bytes(kit)
        t.p=dict(PLAN,kit=sha256(kit).hexdigest(),size=len(kit),s3=["net"])
        t.objects=MagicMock(return_value={"kit.zip":len(kit)})
        op.save(t.f/"owner.json",dict(attempt=t.t,month="2027-01",free=True,onCall=True,committed=0,confirmed=NOW))
        metadata={"return":"synthetic-conditional-result-url"}
        t.s3.head_object.return_value=dict(ChecksumSHA256=base64.b64encode(sha256(kit).digest()).decode(),
                                           ContentLength=len(kit),Metadata=metadata)
        t.states.start_execution.side_effect=TimeoutError()
        prices=dict(issued=NOW,s3=["net"],estimate=dict(reserved=78))
        with patch.object(op,"collect",return_value=prices),patch.object(op,"NOW",return_value=NOW), \
             patch.object(op,"signed_return",return_value=metadata):
            t.start()
            with self.assertRaises(op.Halt):
                t.start()
        self.assertEqual(t.s3.put_object.call_args.kwargs["Metadata"],metadata)
        self.assertNotIn(metadata["return"],t.states.start_execution.call_args.kwargs["input"])
        for file in t.f.iterdir():
            self.assertNotIn(metadata["return"].encode(),file.read_bytes())
        t.states.start_execution.assert_called_once()
        t.observe.assert_called_once_with(maintain=True)

    def test_redaction_omits_aws_identities(self):
        self.assertEqual(op.safe_cause("AccessDenied for arn:aws:iam::000000000000:user/example ec2:RunInstances"),
                         ["AccessDenied","ec2:RunInstances"])


def local_guest():
    p,_=op.local()
    with TemporaryDirectory() as folder, ZipFile(op.FOLDER/"fixture.zip") as z:
        root=Path(folder)
        z.extractall(root)
        work=root/"images"
        work.mkdir()
        subprocess.run([str(root/"Guest.exe")],cwd=work,check=True,timeout=65,capture_output=True)
        payload=dict(example(),kit=p["kit"],attempt=p["token"],
            steps=json.loads((work/"steps.json").read_text()),
            frames=[base64.b64encode((work/f"{i}.png").read_bytes()).decode() for i in range(4)])
        frames,steps,_=op.check_output(json.dumps(payload).encode(),p,VM)
        print("Local WPF envelope validated",len(frames),"images",steps)


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--fixture"]:
        local_guest()
    else:
        unittest.main()
