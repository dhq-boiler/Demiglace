"""Offline boundaries for the synthetic Azure handoff, timing and unsettled cost."""
from base64 import b64encode
from contextlib import ExitStack
from copy import deepcopy
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

import azure_rehearsal as lab
import handoff_supervisor as controller


def stamp(clock):
    return "2027-01-01T" + clock + "+00:00"


def example(delivered=True):
    ids = {k: str(uuid4()) for k in lab.IDS}
    kit = dict(Artifact="a"*64, Symbols="b"*64, Recipe="c"*64)
    binding = dict(ids, provider="azure", kit=kit)
    pin = "d"*64 if delivered else None
    recovery = dict(activity="Succeeded", foreignResource="Alert", evidence="Stored" if delivered else "Failed",
                    residuals=["Address", "Disk", "NetworkInterface", "Snapshot"])
    observed = dict(ids, simulationOnly=True, firstEmpty=stamp("00:00:07"), recordingSha256=pin, recovery=recovery,
                    infrastructure=dict(removed=["Subnet", "VirtualNetwork", "NetworkSecurityGroup",
                                                 "ServiceEndpointPolicy", "WorkloadGroup", "NetworkGroup"],
                                        preserved=["Evidence","Monitor"], releasedAt=stamp("00:00:06.5")),
                    **{key.lower(): value for key, value in kit.items()})
    sent = dict(ids, simulationOnly=True, scope=lab.SCOPE.copy(), state="submitted", revision=2,
                submittedAt=stamp("00:00:00"), deadline=stamp("00:30:00"), heldYen=95)
    sent["monitorRun"] = sent.pop("run")
    trial = dict(deepcopy(sent), state="pending", confirmedAt=stamp("00:00:37"), actualYen=None)
    warning = dict(reason="resources-present", at=stamp("00:00:06.8"))
    row = dict(trial=trial, estimate=35, synthetic=True, recoveryWarnings=[warning],
               recoveryTiming=dict(expectedSeconds=600, upperSeconds=1800, elapsedSeconds=37))
    balance = dict(reserved=0, pending=95, settled=0, remaining=2905)
    history = dict(total=1, items=[row], summary=dict(balance=balance, busy=False, simulationOnly=True))
    return dict(binding=binding, observation=observed, submitted=sent, history=history,
                protected=stamp("00:00:05") if delivered else None, removed=stamp("00:00:06"), pin=pin)


def supervision():
    return dict(armedAt=stamp("00:00:00"), controllerStoppedAt=stamp("00:00:01"),
                reclaimed=["Address","Disk","NetworkInterface","Snapshot","Vm"], foreignPreserved=True,
                lookupAt=stamp("00:00:02"), mode="independent-primary", runtime="win-x64-self-contained")


class StandbyTest(unittest.TestCase):
    def setUp(self):
        self.case = example()
        self.binding = self.case["binding"]
        self.submitted = self.case["submitted"]
        self.disk_set = ["Address", "Disk", "NetworkInterface", "Snapshot"]
        self.ticket = dict(nonce="a"*32, pending=self.disk_set, recordingSha256=self.case["pin"],
                           vmReleasedAt=stamp("00:00:06.1"), submittedAt=self.submitted["submittedAt"],
                           deadline=self.submitted["deadline"],
                           **{k: self.binding[k] for k in ("run", "attempt", "refresh")})
        self.claim = dict(claimedAt=stamp("00:00:06.3"), nonce=self.ticket["nonce"], digest="B"*64)
        self.takeover = dict(armedAt=stamp("00:00:00"), blockedWhileActive=True, pending=self.disk_set,
                             vmReleasedAt=self.ticket["vmReleasedAt"], deadline=self.ticket["deadline"],
                             primaryStoppedAt=stamp("00:00:06.2"), claimedAt=self.claim["claimedAt"])

    def test_g1_exclusion_and_both_observers_must_precede_dispatch(self):
        def check(handoff):
            watch = dict(supervision(), mode="primary-to-standby", takeover=handoff)
            lab.check_supervision(watch, self.submitted["submittedAt"], self.case["removed"],
                                  self.case["protected"], network=self.case["observation"]["infrastructure"],
                                  failover=True)

        check(self.takeover)
        for key, value in (("blockedWhileActive", False), ("blockedWhileActive", 1),
                           ("armedAt", stamp("00:00:00.0000001")), ("pending", self.disk_set + ["Vm"]),
                           ("primaryStoppedAt", stamp("00:00:06.09")), ("claimedAt", stamp("00:00:06.19")),
                           ("claimedAt", stamp("00:00:06.5000001")), ("deadline", stamp("00:30:00.0000001")),
                           ("vmReleasedAt", stamp("00:00:05.99")), ("unknown", True)):
            with self.subTest(field=key), self.assertRaises(ValueError):
                check(dict(self.takeover, **{key: value}))

    def test_g2_pending_snapshot_is_for_this_vm_receipt_and_original_deadline(self):
        def check(ticket):
            lab.standby.checkpoint(ticket, self.binding, self.case["pin"], self.submitted)

        check(self.ticket)
        for key, value in (("attempt", str(uuid4())), ("run", str(uuid4())), ("refresh", str(uuid4())),
                           ("nonce", None), ("recordingSha256", None), ("pending", self.disk_set[:-1]),
                           ("pending", self.disk_set+["Disk"]), ("extra", 1),
                           ("submittedAt", stamp("00:00:00.0000001")), ("deadline", stamp("00:30:00.0000001")),
                           ("vmReleasedAt", self.ticket["deadline"])):
            with self.subTest(field=key), self.assertRaises(ValueError):
                check(dict(self.ticket, **{key: value}))
        with self.assertRaises(ValueError):
            lab.standby.checkpoint(dict(self.ticket, deadline=stamp("00:31:00")), self.binding, self.case["pin"],
                                   dict(self.submitted, deadline=stamp("00:31:00")))

    def test_g2_recovered_packet_must_match_the_primary_without_sealing_transport_credentials(self):
        original = dict(Packet="packet", Project=self.binding["project"], Kit=self.binding["kit"], LookupOnly=True)
        digest = lab.standby.request_hash(original)
        self.assertEqual(digest, lab.standby.request_hash(dict(original, Token="test", Pin="test")))
        for changed in (dict(Packet="changed"), dict(Project=str(uuid4())), dict(LookupOnly=False),
                        dict(Kit=dict(original["Kit"], Symbols="1"*64))):
            self.assertNotEqual(digest, lab.standby.request_hash(dict(original, **changed)))

    def monitor_packet(self):
        b = self.binding
        submitted = dict(self.submitted, heldAt=stamp("00:00:00"))
        packet = b64encode(b"synthetic").decode()
        request = dict(Port=4411, Project=b["project"], Attempt=b["attempt"], Quote=b["quote"], Held=95,
                       Run=b["run"], Kit=b["kit"], Provider="azure", Monitor=True, WatchSilence=True,
                       Packet=packet, Digest=sha256(b"synthetic").hexdigest().upper(), LookupOnly=True,
                       IssuedAt=submitted["heldAt"], Refresh=b["refresh"])
        return submitted, request

    def test_g2_provider_rejects_swapped_controls_or_hidden_credentials_before_releasing_vm(self):
        submitted, request = self.monitor_packet()
        b, packet = self.binding, request["Packet"]
        lab.standby.verify_request(request, packet, b, submitted, 4411)
        for key, value in (("Held", 0), ("Port", 443), ("Monitor", 1), ("Digest", "A"*64), ("Attempt", str(uuid4())),
                           ("Token", "hidden"), ("LookupOnly", False), ("Kit", dict(b["kit"], Recipe="0"*64))):
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "Invalid primary request"):
                lab.standby.verify_request(dict(request, **{key:value}), packet, b, submitted, 4411)

    def staged(self, defect=None):
        submitted, request = self.monitor_packet()
        proof = dict(self.case["observation"], reclaimed=self.disk_set+["Vm"], foreignPreserved=True)
        window = {k: submitted[k] for k in ("submittedAt", "deadline")}
        with ExitStack() as stack:
            vm = Path(stack.enter_context(TemporaryDirectory()))/"vm"
            vm.mkdir()
            staged, resume, abort, report = (MagicMock() for _ in range(4))
            staged.wait.return_value = defect != "not-ready"
            resume.is_set.return_value = defect == "opened"
            abort.is_set.return_value = defect == "abort"
            stage = vm, None, (staged, resume), lab.observer.staging_id(vm)
            if defect == "shift":
                submitted.update(submittedAt=stamp("00:00:01"), deadline=stamp("00:30:01"))
            if defect == "attempt":
                request["Attempt"] = str(uuid4())
            challenge = dict(requestHash=lab.standby.request_hash(request), submitted=submitted)
            if defect == "request":
                request["Port"] = 4412

            def restore():
                if defect == "replaced":
                    vm.rename(vm.with_name("original"))
                    vm.mkdir()
                return None if defect == "lookup" else request

            stack.enter_context(patch.object(lab.standby, "wait_for_exit",
                                             return_value=(stamp("00:00:02"), stamp("00:00:03"))))
            stack.enter_context(patch.object(lab.observer, "read_window", return_value=window,
                                             side_effect=ValueError if defect == "revoked" else None))
            stack.enter_context(patch.object(lab.observer, "now", return_value=(
                window["deadline"] if defect == "expired" else stamp("00:00:04"))))
            finish = stack.enter_context(patch.object(lab.observer, "finish_guest",
                                         return_value=dict(observation=proof, recording=self.case["pin"])))
            args = None, challenge, self.binding, 4411, abort, restore, stage, report
            if defect:
                with self.assertRaises(ValueError):
                    lab.standby.collect_staged(*args)
                resume.set.assert_not_called()
                finish.assert_not_called()
                report.send_bytes.assert_not_called()
            else:
                lab.standby.collect_staged(*args)
                resume.set.assert_called_once()
                finish.assert_called_once()
                report.send_bytes.assert_called_once()

    def test_g1_transfer_waits_for_staging_and_a_single_opening(self):
        self.staged()
        for defect in ("not-ready", "opened", "abort", "replaced"):
            with self.subTest(defect=defect):
                self.staged(defect)

    def test_g2_original_lookup_and_authoritative_window_before_releasing_the_transfer(self):
        for defect in ("shift", "expired", "request", "attempt", "lookup", "revoked"):
            with self.subTest(defect=defect):
                self.staged(defect)

    def test_g4_replacement_at_delivery_is_not_removed(self):
        with TemporaryDirectory() as root:
            vm = Path(root)/"vm"
            vm.mkdir()
            identity = lab.observer.staging_id(vm)
            vm.rename(vm.with_name("original"))
            vm.mkdir()
            with patch.object(lab.observer, "reclaim") as reclaim, patch.object(
                    lab.observer.windows_fixture, "notice", return_value=(None, None, "withheld", None)):
                with self.assertRaisesRegex(ValueError, "Guest staging changed"):
                    lab.observer.finish_guest({}, {}, None, vm, None, windows=True, staging=identity)
                self.assertTrue(vm.is_dir())
                reclaim.assert_called_once_with(dict(RecordingSha256=None))

    def test_g5_window_lookup_requires_one_complete_reply(self):
        valid = '{"submittedAt":"start","deadline":"end"}'
        for invalid in ([valid, "rejected"], [valid, "confirmed", "confirmed"], ['{}', "confirmed"],
                        ['{"submittedAt":"a","deadline":"b","deadline":"c"}', "confirmed"]):
            with patch.object(lab.observer, "loopback", return_value=invalid), self.assertRaises(ValueError):
                lab.observer.read_window({})

    def test_g3_continuation_excludes_another_challenge_digest_or_expired_claim(self):
        def allow(claim, checked=None):
            return lab.standby.authorize(claim, self.ticket, self.claim["digest"], self.takeover["primaryStoppedAt"],
                                         checked or claim["claimedAt"])

        self.assertEqual(allow(self.claim), ("a"*32+"|"+"B"*64+"\n").encode())
        allow(dict(self.claim, claimedAt=stamp("00:29:59.9999999")))
        for checked in (stamp("00:00:06.2999999"), self.ticket["deadline"], stamp("00:30:00.0000001")):
            with self.subTest(checked=checked), self.assertRaises(ValueError):
                allow(self.claim, checked)
        for key, value in (("claimedAt", stamp("00:00:06.1999999")), ("claimedAt", self.ticket["deadline"]),
                           ("digest", "C"*64), ("nonce", "b"*32), ("retry", True)):
            with self.subTest(field=key), self.assertRaises(ValueError):
                allow(dict(self.claim, **{key: value}))

    def takeover_fixture(self, *, reply=b"confirmed\r\n"):
        observed = dict(self.case["observation"], reclaimed=self.disk_set+["Vm"], foreignPreserved=True)
        fixture = dict(Digest=self.claim["digest"], LookupOnly=True)
        self.challenge = dict(submitted=self.submitted, recording=self.case["pin"],
                              digest=fixture["Digest"], requestHash=lab.standby.request_hash(fixture))
        self.incoming = BytesIO(b"\n".join((lab.encode(self.ticket), lab.encode(observed), reply)))
        self.outgoing = MagicMock()
        self.outgoing.write.side_effect = len
        self.abort, self.lookup, self.report = MagicMock(), MagicMock(return_value=fixture), MagicMock()
        self.abort.is_set.return_value = False
        self.times = [stamp("00:00:06.15"), self.takeover["primaryStoppedAt"], self.claim["claimedAt"],
                      stamp("00:00:06.31")]

    def continue_after_stop(self, handle):
        with patch.object(lab.standby.primary, "now", side_effect=self.times):
            lab.standby.continue_once(handle, self.challenge, self.binding, self.abort, self.lookup,
                                      self.incoming, self.outgoing, self.report)

    @unittest.skipUnless(os.name == "nt", "Uses a Windows process handle")
    def test_g1_original_process_exit_is_sufficient_without_any_stop_notification(self):
        self.takeover_fixture()
        with subprocess.Popen([sys.executable, "-IB", "-c", "import sys; sys.stdin.buffer.read()"],
                              stdin=subprocess.PIPE) as child:
            def on_record(raw):
                if json.loads(raw) == "blocked":
                    self.assertIsNone(child.poll())
                    self.lookup.assert_not_called()
                    self.outgoing.write.assert_not_called()
                    child.stdin.close()
                    self.assertEqual(child.wait(5), 0)
            self.report.send_bytes.side_effect = on_record
            self.continue_after_stop(child._handle)

        self.lookup.assert_called_once()
        self.outgoing.write.assert_called_once_with(("a"*32+"|"+"B"*64+"\n").encode())
        self.assertEqual(self.report.send_bytes.call_count, 2)
        handoff = json.loads(self.report.send_bytes.call_args.args[0])["takeover"]
        self.assertEqual(handoff["method"], "process-handle-direct")
        self.assertEqual(handoff["blockedAt"], self.times[0])
        self.assertEqual(handoff["primaryStoppedAt"], self.times[1])

    @unittest.skipUnless(os.name == "nt", "Uses a Windows process handle")
    def test_g1_early_exit_or_primary_still_alive_never_grants_recovery(self):
        import _winapi
        for waits in ([_winapi.WAIT_OBJECT_0], [_winapi.WAIT_TIMEOUT]*2, [_winapi.WAIT_TIMEOUT, 0xffffffff]):
            self.takeover_fixture()
            with self.subTest(waits=waits), patch.object(_winapi, "WaitForSingleObject", side_effect=waits):
                with self.assertRaises(ValueError):
                    self.continue_after_stop(1)
                self.lookup.assert_not_called()
                self.outgoing.write.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Uses a Windows process handle")
    def test_g2_no_continuation_on_abort_replaced_lookup_or_expiry_during_lookup(self):
        import _winapi
        for fault in ("cancel-before", "cancel-after", "other", "missing", "late", "stale", "backwards"):
            self.takeover_fixture()
            if fault.startswith("cancel"):
                self.abort.is_set.side_effect = [False, fault == "cancel-before", True]
            elif fault == "other":
                self.lookup.return_value["LookupOnly"] = False
            elif fault == "missing":
                self.lookup.return_value = None
            elif fault == "late":
                self.times[3] = self.ticket["deadline"]
            elif fault == "stale":
                self.times[0] = self.ticket["deadline"]
            else:
                self.times[1] = stamp("00:00:06.14")
            with self.subTest(fault=fault), patch.object(_winapi, "WaitForSingleObject",
                                                         side_effect=[_winapi.WAIT_TIMEOUT, _winapi.WAIT_OBJECT_0]):
                with self.assertRaises(ValueError):
                    self.continue_after_stop(1)
                self.outgoing.write.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Uses a Windows process handle")
    def test_g3_lost_duplicate_or_invalid_result_neither_retries_nor_confirms(self):
        import _winapi
        for reply in (b"", b"denied\n", b"confirmed", b"confirmed\nconfirmed\n", b"confirmed\nextra"):
            self.takeover_fixture(reply=reply)
            with self.subTest(reply=reply), patch.object(_winapi, "WaitForSingleObject",
                                                         side_effect=[_winapi.WAIT_TIMEOUT, _winapi.WAIT_OBJECT_0]):
                with self.assertRaises(ValueError):
                    self.continue_after_stop(1)
                self.outgoing.write.assert_called_once()
                self.report.send_bytes.assert_called_once_with(lab.encode("blocked"))

    def test_g3_standby_confirms_the_original_inventory_only_after_takeover(self):
        obs = dict(self.case["observation"], reclaimed=self.disk_set+["Vm"], foreignPreserved=True)

        def check(item):
            lab.standby.check_release(item, self.binding, self.ticket, self.claim["claimedAt"])

        check(obs)
        for key, value in (("reclaimed", self.disk_set), ("reclaimed", self.disk_set+["Vm", "Vm"]),
                           ("project", str(uuid4())), ("quote", str(uuid4())), ("run", str(uuid4())),
                           ("symbols", "b"*63+"a"), ("simulationOnly", False), ("foreignPreserved", False),
                           ("recordingSha256", None), ("firstEmpty", self.ticket["deadline"]),
                           ("infrastructure", dict(obs["infrastructure"], releasedAt=stamp("00:00:06.29")))):
            with self.subTest(field=key), self.assertRaises(ValueError):
                check(dict(obs, **{key: value}))

    def test_g5_legacy_primary_receipts_cannot_certify_a_takeover(self):
        case = example(delivered=False)
        report = dict(lab.validate_closure(**case), binding=case["binding"], supervision=supervision(),
                      submittedAt=case["submitted"]["submittedAt"], protectedAt=None, removedAt=case["removed"],
                      recording="missing", evidenceSha256=None, reestimatedYen=None,
                      liveAcceptance="unverified", simulationOnly=True)
        root = Path(self.enterContext(TemporaryDirectory()))

        def save(item):
            body = lab.encode(item)
            (root/"rehearsal.json").write_bytes(body)
            return sha256(body).hexdigest()

        self.assertEqual(lab.verify(root, save(report), infrastructure=True), report)
        with self.assertRaisesRegex(ValueError, "Standby handoff missing"):
            lab.verify(root, save(report), failover=True)
        report["supervision"].update(mode="primary-to-standby", takeover=self.takeover)
        self.assertEqual(lab.verify(root, save(report), failover=True), report)
        with self.assertRaisesRegex(ValueError, "Missing direct standby proof"):
            lab.verify(root, save(report), direct=True)
        direct = dict(self.takeover, method="process-handle-direct", blockedAt=stamp("00:00:06.15"))
        report["supervision"]["takeover"] = direct
        self.assertEqual(lab.verify(root, save(report), direct=True), report)
        for bad in (dict(method="relay"), dict(blockedAt=stamp("00:00:06.0999999")),
                    dict(blockedAt=stamp("00:00:06.2000001")), dict(stoppedNotice=True)):
            report["supervision"]["takeover"] = dict(direct, **bad)
            with self.subTest(change=bad), self.assertRaises(ValueError):
                lab.verify(root, save(report))
        for key in ("method", "blockedAt"):
            report["supervision"]["takeover"] = {k:v for k,v in direct.items() if k != key}
            with self.assertRaises(ValueError):
                lab.verify(root, save(report))
        report["supervision"]["takeover"] = direct
        del report["infrastructure"]
        with self.assertRaises(ValueError):
            lab.verify(root, save(report))


class PrimaryObserverTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "The local WPF controller runs on Windows")
    def test_g3_controller_descriptor_is_not_readable_until_the_controller_releases_it(self):
        with controller.private_store() as store:
            root, seal = controller.roots(store)
            request = {key:str(uuid4()) for key in controller.FIELDS}
            request.update(Store=store, Provider="azure", Kit=example()["binding"]["kit"],
                           Held=95, stopAt="accepted")

            def acknowledge(*args, **kwargs):
                self.assertTrue((seal/"context.sha256").is_file())
                with self.assertRaises(PermissionError):
                    (root/"context.json").read_bytes()
                return controller.subprocess.CompletedProcess(args, 0, "accepted")

            with patch.object(controller.sys, "stdin", StringIO(json.dumps(request)+"\n")), \
                 patch.object(controller.subprocess, "run", side_effect=acknowledge) as called:
                controller.supervise()
            called.assert_called_once()
            self.assertEqual(sha256((root/"context.json").read_bytes()).digest(),
                             (seal/"context.sha256").read_bytes())

    def test_g3_lookup_must_follow_the_crash_and_precede_the_recording_and_removal(self):
        t = example()
        times = (t["submitted"]["submittedAt"], t["removed"], t["protected"])
        watch = supervision()
        lab.check_supervision(watch, *times)
        for key, value in [("armedAt",stamp("00:00:00.0000001")), ("lookupAt",stamp("00:00:00")),
                           ("controllerStoppedAt",stamp("00:00:02.0000001")), ("lookupAt",stamp("00:00:05.0000001")),
                           ("lookupAt",None), ("runtime","shared"), ("mode","legacy"), ("extra","value"),
                           ("reclaimed",watch["reclaimed"][:-1]), ("reclaimed",watch["reclaimed"]+["Disk"]),
                           ("foreignPreserved",False), ("foreignPreserved",1)]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                lab.check_supervision(dict(watch, **{key:value}), *times)
        with self.assertRaises(ValueError):
            lab.check_supervision(watch, times[0], times[1], times[1])

    def test_g3_no_handoff_no_guest_or_reclaim(self):
        abort = MagicMock()
        abort.wait.return_value = True
        with patch.object(lab.observer, "recover", return_value=None) as recover:
            self.assertIsNone(lab.observer.restore_monitor("store", {}, example()["binding"], "token",
                                                          1, "pin", 95, abort))
            self.assertEqual(recover.call_count, 1)
            self.assertTrue(recover.call_args.args[1]["lookupOnly"])

    def test_g3_monitor_can_recover_a_sealed_record_without_the_controller_signal(self):
        binding = example()["binding"]
        kit = binding["kit"]
        plan = dict(artifactDigest=kit["Artifact"], symbolDigest=kit["Symbols"], recipeDigest=kit["Recipe"])
        entry = dict(lookupOnly=True, operation=None, monitorRun=binding["run"], request=dict(plan=plan))
        monitor = dict(project=binding["project"], attempt=binding["attempt"], run=binding["run"],
                       provider=binding["provider"], rehearsalQuote=binding["quote"])
        token = "local-monitor-secret"
        with controller.private_store() as store:
            root, proof = controller.roots(store)
            context = dict(Store=store, Project=binding["project"], Run=binding["run"], Attempt=binding["attempt"],
                           Quote=binding["quote"], Refresh=binding["refresh"], IssuedAt=stamp("00:00:00"),
                           Provider="azure", Held=95, Kit=kit)
            raw = lab.encode(context)
            (root/"context.json").write_bytes(raw)
            (proof/"context.sha256").write_bytes(sha256(raw).digest())

            def recover(record):
                body = lab.encode(record)
                packet = dict(Packet=b64encode(body).decode(), Digest=sha256(body).hexdigest().upper())
                response = controller.subprocess.CompletedProcess([], 0, json.dumps(packet))
                with patch.object(controller.subprocess, "run", return_value=response):
                    return lab.observer.restore_monitor(store, monitor, binding, token, 1, "pin", 95, MagicMock())

            receipt = recover(entry)
            self.assertIs(receipt["LookupOnly"], True)
            self.assertEqual(receipt["Attempt"], binding["attempt"])
            self.assertFalse((root/"accepted").exists())
            for changes in (dict(lookupOnly=False), dict(operation="other"), dict(monitorRun=str(uuid4())),
                            dict(request=dict(plan=dict(plan, recipeDigest="0"*64))), dict(leaked=token)):
                with self.assertRaisesRegex(ValueError, "Wrong kit or operation"):
                    recover(dict(entry, **changes))

    def test_g3_other_run_or_monitor_key_never_arms(self):
        binding = example()["binding"]
        token = "simulation"
        monitor = dict(project=binding["project"], region="test", run=binding["run"], provider="azure",
                       attempt=binding["attempt"], rehearsalQuote=binding["quote"],
                       tokenHash=sha256(token.encode()).hexdigest())
        for key in monitor:
            report = MagicMock()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Unbound"):
                lab.observer.observe("store",dict(monitor, **{key:"other"}),binding,token,1,"pin",95,
                                     None,None,None,None,None,report)
            report.send.assert_not_called()

    def test_g4_no_ack_or_corrupt_recording_is_not_a_success(self):
        delivery = MagicMock()
        delivery.poll.side_effect = OSError()
        self.assertEqual(lab.observer.receive_recording(delivery,None,{}), (None,None,"failed"))
        delivery.poll.side_effect = None
        delivery.poll.return_value = False
        self.assertEqual(lab.observer.receive_recording(delivery,None,{}), (None,None,"timeout"))
        delivery.poll.return_value = True
        for bad in (EOFError(), OSError(), b'{"pin":"x","pin":"y"}', b'[]', b'{}', b'bad',lab.encode("z"*64)):
            delivery.recv_bytes.side_effect = [bad]
            self.assertEqual(lab.observer.receive_recording(delivery,None,{}), (None,None,"failed"))

    def test_g4_monitor_rejection_is_not_retried_and_diagnostics_exclude_response_data(self):
        fixture = dict(Kit=example()["binding"]["kit"], Token="never-copy-this-value")
        for stderr, expected in [(b"LOOPBACK progress HTTP 409\r\nprivate details", "LOOPBACK progress HTTP 409"),
                                 (b"LOOPBACK alerts HTTP 503\n", "LOOPBACK alerts HTTP 503"),
                                 (b"LOOPBACK progress HTTP 403 and extra data", "exit 00000001")]:
            failed = controller.subprocess.CompletedProcess([], 1, b"", stderr)
            refused = controller.subprocess.CompletedProcess([], 0, b"rejected\n", b"")
            with patch.object(controller.subprocess, "run", side_effect=[refused]*3 + [failed]) as call:
                with self.assertRaises(RuntimeError) as error:
                    lab.observer.reclaim(fixture)
                self.assertEqual(str(error.exception), "Local recovery failed: " + expected)
                self.assertEqual(call.call_count, 4)

    def test_g4_observer_rechecks_the_archive_and_times_its_own_receipt(self):
        delivery = MagicMock()
        delivery.recv_bytes.return_value = lab.encode("f"*64)
        binding = example()["binding"]
        archive = Path("unused")
        with patch.object(lab.wpf, "read_archive") as read, patch.object(lab.observer, "now", return_value="seen"):
            self.assertEqual(lab.observer.receive_recording(delivery,archive,binding), ("f"*64,"seen","stored"))
            read.assert_called_once_with(archive,binding,"f"*64,decode=False)
            read.side_effect = ValueError("wrong receipt")
            self.assertEqual(lab.observer.receive_recording(delivery,archive,binding), (None,None,"failed"))

    def staged_observer(self, *, windows=False):
        root = Path(self.enterContext(TemporaryDirectory()))
        source = root/"payload"
        source.mkdir()
        (source/"Guest.exe").write_bytes(b"local simulation")
        archive = root/"retained"
        archive.mkdir()
        receipt = archive/"proof"
        receipt.write_bytes(b"unrelated")
        binding = example()["binding"]
        token = "observer"
        monitor = dict(project=binding["project"], region="test", run=binding["run"], provider="azure",
                       attempt=binding["attempt"], rehearsalQuote=binding["quote"],
                       tokenHash=sha256(token.encode()).hexdigest())
        report, delivery, committed = MagicMock(), MagicMock(), MagicMock()
        self.enterContext(patch.object(lab.observer, "TemporaryDirectory",
                                       side_effect=lambda **kw: TemporaryDirectory(dir=root, **kw)))
        self.enterContext(patch.object(lab.wpf, "identify", return_value=binding["kit"]))
        self.enterContext(patch.object(lab.observer, "restore_monitor", return_value=dict(Packet="local")))

        def run():
            lab.observer.observe("store",monitor,binding,token,1,"pin",95,source,archive,None,committed,delivery,report,
                                 windows=windows)

        self.addCleanup(lambda: self.assertTrue((source/"Guest.exe").is_file()))
        self.addCleanup(lambda: self.assertEqual(receipt.read_bytes(), b"unrelated"))
        return run, report, delivery, committed

    def test_g4_loss_of_preparation_or_collector_notice_cannot_skip_recovery(self):
        for fault in (EOFError(), b'{"trial":"other","recording":null}', None):
            run, report, delivery, committed = self.staged_observer(windows=True)
            delivery.poll.return_value = fault is not None
            delivery.recv_bytes.side_effect = [fault]
            with self.subTest(fault=fault), patch.object(lab.observer, "reclaim") as reclaim:
                run()
                reclaim.assert_called_once_with(dict(Packet="local", RecordingSha256=None))
                committed.set.assert_called_once()
                self.assertFalse(report.send.call_args_list[0].args[0][1].exists())
                self.assertEqual(report.send.call_args.args[0]["delivery"], "failed")
                self.assertIsNone(report.send.call_args.args[0]["windowsSha256"])

    def test_g4_after_guest_loss_only_the_staged_work_is_removed_and_recovery_has_no_recording(self):
        run, report, delivery, committed = self.staged_observer()
        delivery.recv_bytes.side_effect = EOFError

        def inspect(fixture):
            staged = report.send.call_args.args[0][1]
            self.assertFalse(staged.exists())
            self.assertIsNone(fixture["RecordingSha256"])
            return {"simulationOnly":True}

        with patch.object(lab.observer, "reclaim", side_effect=inspect) as reclaim:
            run()
        committed.set.assert_called_once()
        reclaim.assert_called_once()
        self.assertEqual(report.send.call_args.args[0]["delivery"], "failed")

    @unittest.skipUnless(os.name == "nt", "A Windows handle denies deletion until close")
    def test_g4_locked_guest_does_not_skip_recovery_or_report_success(self):
        run, report, delivery, committed = self.staged_observer()
        handles = self.enterContext(ExitStack())

        def lock_file(_):
            vm = report.send.call_args.args[0][1]
            handles.enter_context((vm/"out/Guest.exe").open("rb"))
            raise EOFError

        def while_locked(fixture):
            self.assertIsNone(fixture["RecordingSha256"])
            self.assertTrue(report.send.call_args.args[0][1].exists())
            handles.close()

        delivery.recv_bytes.side_effect = lock_file
        with patch.object(lab.observer, "reclaim", side_effect=while_locked) as reclaim:
            with self.assertRaisesRegex(RuntimeError, "Guest staging removal failed"):
                run()
        committed.set.assert_called_once()
        reclaim.assert_called_once()
        report.send.assert_called_once()
        self.assertFalse(report.send.call_args.args[0][1].exists())

    def test_g4_unexpected_recording_error_still_reclaims_once_after_lookup(self):
        run, report, delivery, committed = self.staged_observer()
        delivery.poll.side_effect = RuntimeError("recording stopped")
        with patch.object(lab.observer, "reclaim") as reclaim:
            with self.assertRaisesRegex(RuntimeError, "recording stopped"):
                run()
        committed.set.assert_called_once()
        reclaim.assert_called_once_with(dict(Packet="local", RecordingSha256=None))
        report.send.assert_called_once()
        self.assertFalse(report.send.call_args.args[0][1].exists())

    def test_g3_observer_never_reclaims_without_a_verified_lookup(self):
        run, report, delivery, committed = self.staged_observer()
        with patch.object(lab.observer, "restore_monitor", return_value=None), \
             patch.object(lab.observer, "reclaim") as reclaim:
            run()
        committed.set.assert_not_called()
        delivery.poll.assert_not_called()
        reclaim.assert_not_called()
        report.send.assert_called_once()
        self.assertFalse(report.send.call_args.args[0][1].exists())


class AzureClosureTest(unittest.TestCase):
    def setUp(self):
        self.data = example()
        self.history = self.data["history"]
        self.row, = self.history["items"]
        self.trial = self.row["trial"]

    def rejects(self, target, **changes):
        for name, value in changes.items():
            old = target[name]
            target[name] = value
            try:
                with self.subTest(field=name, value=value), self.assertRaises(ValueError):
                    lab.validate_closure(**self.data)
            finally:
                target[name] = old

    def test_g1_every_stage_is_simulation_only(self):
        self.rejects(self.history["summary"], simulationOnly=False)
        self.rejects(self.row, synthetic=False)
        for step in (self.trial, self.data["submitted"], self.data["observation"]):
            self.rejects(step, simulationOnly=False)
        for scope in (self.trial["scope"], self.data["submitted"]["scope"]):
            self.rejects(scope, provider="gcp", account="other", region="other", purchase="spot")
        self.rejects(self.data["binding"], provider="aws")

    def test_g2_all_three_kit_digests_must_match(self):
        self.rejects(self.data["observation"], artifact="f"*64, recipe="d"*64, symbols="e"*64)
        self.rejects(self.data["binding"], kit={})

    def test_g3_recovered_monitor_cannot_substitute_a_recording_or_lose_its_scope(self):
        self.rejects(self.data["observation"], recordingSha256="0"*64)
        self.rejects(self.data["observation"]["recovery"], activity="Pending", evidence="Failed",
                     foreignResource="Reclaim", residuals=["Disk"])
        self.rejects(self.data, protected=None, pin=None)

    def test_g3_a_different_trial_project_run_or_quote_cannot_close_a_hold(self):
        for name in lab.IDS:
            self.rejects(self.data["observation"], **{name: str(uuid4())})
            field = "monitorRun" if name == "run" else name
            for step in (self.trial, self.data["submitted"]):
                self.rejects(step, **{field: str(uuid4())})
        self.rejects(self.data["submitted"], revision=1, state="held")
        self.rejects(self.history, total=2, items=[self.row, self.row])

    def test_g4_protection_precedes_removal_and_the_final_two_empty_scans(self):
        self.rejects(self.data, protected=stamp("00:00:06.0000001"), removed=stamp("00:00:04"))
        self.rejects(self.data, removed=stamp("00:00:07.0000001"))
        self.rejects(self.row, recoveryWarnings=[])
        self.rejects(self.row, recoveryWarnings=self.row["recoveryWarnings"]*2)
        self.rejects(self.row["recoveryWarnings"][0], at=stamp("00:00:07"), reason="invalid-input")
        self.rejects(self.trial, deadline=stamp("00:30:01"), submittedAt=stamp("00:00:00.0000001"))

    def test_g4_workload_only_or_changed_infrastructure_cannot_close_the_trial(self):
        observation = self.data["observation"]
        info = observation["infrastructure"]
        self.rejects(observation, infrastructure=None)
        for i in range(len(info["removed"])):
            missing = info["removed"][:i] + info["removed"][i+1:]
            self.rejects(info, removed=missing)
        self.rejects(info, removed=info["removed"][::-1], preserved=["Monitor"])
        self.rejects(info, removed=info["removed"]+["Evidence"], preserved=["Evidence"])
        for at in ("00:00:05.9999999", "00:00:06.8000001"):
            self.rejects(info, releasedAt=stamp(at))
        for at in ("00:00:06", "00:00:06.8"):
            info["releasedAt"] = stamp(at)
            self.assertEqual(lab.validate_closure(**self.data)["infrastructure"], info)

    def test_g4_30_seconds_inclusive_even_at_dotnet_tick_precision(self):
        self.rejects(self.data["observation"], firstEmpty=stamp("00:00:07.0000001"))
        self.assertEqual(lab.validate_closure(**self.data)["elapsedSeconds"], 37)
        self.trial["confirmedAt"] = stamp("00:00:37.0000001")
        self.row["recoveryTiming"]["elapsedSeconds"] = 38
        self.assertEqual(lab.validate_closure(**self.data)["elapsedSeconds"], 38)

    def test_g4_confirmation_must_precede_the_30_minute_deadline(self):
        self.trial["confirmedAt"] = stamp("00:29:59.9999999")
        self.row["recoveryTiming"]["elapsedSeconds"] = 1800
        self.assertEqual(lab.validate_closure(**self.data)["elapsedSeconds"], 1800)
        self.rejects(self.trial, confirmedAt=stamp("00:30:00"))
        self.rejects(self.trial, confirmedAt=stamp("00:30:00.0000001"))

    def test_g5_pending_is_neither_free_nor_settled(self):
        for data in (self.data, example(delivered=False)):
            result = lab.validate_closure(**data)
            self.assertIsNone(result["actualYen"])
            self.assertEqual((result["estimateYen"], result["pendingYen"]), (35, 95))
        self.rejects(self.trial, actualYen=0, state="settled", heldYen=35)
        self.rejects(self.history["summary"], busy=True)
        self.rejects(self.history["summary"]["balance"], pending=0, remaining=3000, reserved=95, settled=95)
        self.rejects(self.row, estimate=95)
        self.rejects(self.row["recoveryTiming"], expectedSeconds=1, upperSeconds=1799, elapsedSeconds=1)

    def test_g5_pinned_summary_cannot_upgrade_missing_media_to_live_success_or_clear_a_charge(self):
        output = Path(self.enterContext(TemporaryDirectory()))
        data = example(delivered=False)
        report = dict(lab.validate_closure(**data), binding=data["binding"],
                      submittedAt=data["submitted"]["submittedAt"], protectedAt=None, removedAt=data["removed"],
                      recording="missing", evidenceSha256=None, reestimatedYen=None,
                      liveAcceptance="unverified", simulationOnly=True)
        path = output / "rehearsal.json"

        def save(summary):
            body = lab.encode(summary)
            path.write_bytes(body)
            return sha256(body).hexdigest()

        network = report.pop("infrastructure")
        pin = save(report)
        self.assertEqual(lab.verify(output, pin), report)
        with self.assertRaises(ValueError):
            lab.verify(output, pin, independent=True)
        current = dict(report, supervision=supervision())
        self.assertEqual(lab.verify(output, save(current), independent=True), current)
        for legacy in (report, current):
            with self.assertRaisesRegex(ValueError, "Unverified network"):
                lab.verify(output, save(legacy), infrastructure=True)
        joint = dict(current, infrastructure=network)
        self.assertEqual(lab.verify(output, save(joint), infrastructure=True), joint)
        with self.assertRaisesRegex(ValueError, "Unverified network"):
            lab.verify(output, save(dict(joint, infrastructure=dict(network, preserved=[]))))
        with self.assertRaisesRegex(ValueError, "Invalid observer"):
            lab.verify(output, save(dict(report, infrastructure=network)))
        invalid = dict(current, supervision=dict(supervision(), mode="legacy"))
        with self.assertRaises(ValueError):
            lab.verify(output, save(invalid))
        save(report)
        for key, value in (("liveAcceptance", "passed"), ("recording", "replayed"), ("simulationOnly", False),
                           ("reestimatedYen", 8), ("actualYen", 0), ("protectedAt", stamp("00:00:05"))):
            other = save(dict(report, **{key: value}))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Changed rehearsal"):
                lab.verify(output, pin)
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.verify(output, other)
        save(report)
        (output / "recording").mkdir()
        with self.assertRaisesRegex(ValueError, "Inconsistent missing"):
            lab.verify(output, pin)


if __name__ == "__main__":
    unittest.main()
