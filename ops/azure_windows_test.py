"""Offline checks of the Windows preparation, sign-in and receipt boundaries for #52."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

import azure_rehearsal as lab
from azure_rehearsal_test import example, stamp, supervision
import azure_windows as windows
from azure_wpf import encode


class StartupTest(unittest.TestCase):
    def setUp(self):
        self.vm = Path(self.enterContext(TemporaryDirectory()))
        (self.vm / "out").mkdir()
        (self.vm / "out/Guest.exe").touch()
        self.binding = example()["binding"]
        self.steps = windows.startup(self.binding, session=7)
        windows.reserve(self.vm, self.binding, self.steps[:4])
        self.protect = self.enterContext(patch.object(windows.wpf, "protect", return_value="b"*64))

    def attempt(self, steps):
        return windows.prepare(self.vm, self.binding, steps)

    def rejects(self, index, **changes):
        for key, values in changes.items():
            for value in values:
                steps = deepcopy(self.steps)
                steps[index][key] = value
                with self.subTest(stage=index, key=key, value=value), self.assertRaises(ValueError):
                    windows.check_start(self.binding, steps)

    def test_g3_gate_timeout_or_abort_keeps_staged_guest_from_sending_anything(self):
        prefix = dict(events=self.steps[:4], startAt=stamp("00:00:00"), revokedAt=stamp("00:00:01"))
        for released, cancelled in ((False, False), (True, True)):
            abort, channel, staged, resume = [MagicMock() for _ in range(4)]
            resume.wait.return_value = released
            abort.is_set.side_effect = [False, False, cancelled]
            with self.subTest(cancelled=cancelled), patch.object(windows, "receive_json", return_value=prefix), \
                    patch.object(windows, "prepare"), patch.object(windows.blob, "upload") as upload, \
                    self.assertRaisesRegex(ValueError, "Standby did not release"):
                windows.guest(MagicMock(), self.vm, self.binding, False, abort, channel, gate=(staged, resume))
            staged.set.assert_called_once()
            channel.send_bytes.assert_not_called()
            upload.assert_not_called()

    def test_g1_pinned_standard_image_and_isolated_agent(self):
        self.rejects(0, image=["latest", "server-core", "azure-edition", "2022"],
                     size=["Standard_D2s_v7"], region=["japanwest"], trial=["0"*64],
                     publicIp=[True], defaultOutbound=[True], privateKitOnly=[False],
                     agent=["pending"], handler=["unavailable"])
        for field in ("attempt", "project", "run", "quote", "refresh", "provider"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                windows.check_start(dict(self.binding, **{field: str(uuid4())}), self.steps)
        for field in ("Artifact", "Recipe", "Symbols"):
            kit = dict(self.binding["kit"], **{field: "0"*64})
            with self.subTest(field=field), self.assertRaises(ValueError):
                windows.check_start(dict(self.binding, kit=kit), self.steps)

    def test_g1_limited_preparer_and_verified_revocation(self):
        rights = list(windows.RIGHTS)
        self.rejects(1, actor=["launcher", "collector"], scope=["subscription", "other-vm"],
                     actions=[[], rights[:1], rights+["*"], rights+rights], launcherCanWriteExtensions=[True],
                     otherGrants=[["read"]])
        self.rejects(2, actor=["launcher"], scope=["wrong"], publisher=["other"], handler=["RunCommand"],
                     state=["Failed", "Transitioning"], calls=[0, 2, True], rebootInside=[True],
                     automaticUpgrade=[True], package=["a"*64], task=["HKLM-RunOnce"], armed=[False])
        self.rejects(3, actor=["launcher"], scope=["another-vm"], effectiveActions=[rights, None],
                     verified=[None, False, 1])

    def test_g1_any_missing_repeated_or_reordered_stage_blocks_start(self):
        for i in range(len(self.steps)):
            for replacement in ([], [self.steps[i]]*2, [{}]):
                with self.subTest(index=i), self.assertRaises(ValueError):
                    windows.check_start(self.binding, self.steps[:i]+replacement+self.steps[i+1:])
            if i:
                steps = deepcopy(self.steps)
                steps[i], steps[i-1] = steps[i-1], steps[i]
                with self.subTest(reversed=i), self.assertRaises(ValueError):
                    windows.check_start(self.binding, steps)

    def test_g1_only_the_first_preparer_can_apply_even_if_it_crashed(self):
        with self.assertRaises(FileExistsError):
            windows.reserve(self.vm, self.binding, self.steps[:4])
        other = self.vm / "other"
        other.mkdir()
        with self.assertRaises(ValueError):
            windows.reserve(other, self.binding, self.steps[:3])
        self.assertFalse((other / "revoked.json").exists())
        with self.assertRaises(FileExistsError):
            windows.reserve(other, self.binding, self.steps[:4])

    def test_g1_local_and_transferred_preparer_release_must_match_before_guest(self):
        (self.vm / "revoked.json").write_bytes(encode(windows.startup(example()["binding"])[:4]))
        with self.assertRaises(ValueError):
            self.attempt(self.steps)
        self.protect.assert_not_called()

    def test_g2_only_one_unlocked_standard_interactive_session(self):
        self.rejects(4, count=[0, 2, 1.0], cause=["extension"])
        self.rejects(5, user=["other"], token=["administrator"], interactive=[False],
                     session=[0, True, 7.0, -1, 2**32-1, 4])
        self.rejects(6, repeatLogon=[True], credentialPresent=[True], taskArmed=[True])
        self.rejects(7, session=[8], profile=["new"], shell=["missing"], locked=[True],
                     interactiveLogons=[0, 2, True], user=["other"], token=["administrator"])
        self.assertEqual(self.attempt(self.steps), "b"*64)
        self.protect.assert_called_once_with(self.vm/"out", self.vm/"work", self.vm/"staged", self.binding)

    def test_g2_ambiguous_stop_consumes_the_one_shot_gate(self):
        self.steps[3]["verified"] = False
        with self.assertRaises(ValueError):
            self.attempt(self.steps)
        with self.assertRaises(FileExistsError):
            self.attempt(windows.startup(self.binding))
        self.protect.assert_not_called()

    def test_g2_zero_or_repeated_sign_in_never_calls_the_app(self):
        for count in (0, 2):
            vm = self.vm / str(count)
            (vm / "out").mkdir(parents=True)
            (vm / "out/Guest.exe").touch()
            steps = self.steps[:5] + [self.steps[5]] * count + self.steps[6:]
            windows.reserve(vm, self.binding, steps[:4])
            with self.subTest(count=count), self.assertRaises(ValueError):
                windows.prepare(vm, self.binding, steps)
            self.protect.assert_not_called()

    def test_g2_concurrent_or_repeated_trigger_starts_only_one_guest(self):
        def attempt(_):
            try:
                self.attempt(self.steps)
                return True
            except FileExistsError:
                return False

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(attempt, range(8))), 1)
        self.assertFalse(attempt(None))
        self.protect.assert_called_once()

    def test_g3_no_retry_after_an_unknown_process_result(self):
        self.protect.side_effect = RuntimeError("guest exit")
        with self.assertRaises(RuntimeError):
            self.attempt(self.steps)
        with self.assertRaises(FileExistsError):
            self.attempt(self.steps)
        self.protect.assert_called_once()

    def test_g3_shared_guest_or_pre_commit_abort_cannot_run(self):
        (self.vm / "out/Guest.exe").unlink()
        with self.assertRaises(ValueError):
            self.attempt(self.steps)
        channel = MagicMock()
        for committed in (False, True):
            event = MagicMock()
            event.wait.return_value = committed
            abort = MagicMock()
            abort.is_set.return_value = True
            windows.preparer(event, self.vm, self.binding, abort, channel)
            windows.guest(MagicMock(), self.vm, self.binding, False, abort, channel)
        self.protect.assert_not_called()
        channel.send_bytes.assert_not_called()


class WindowsReceiptTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        case = example(delivered=False)
        self.binding = case["binding"]
        self.summary = dict(lab.validate_closure(**case), binding=self.binding, supervision=supervision(),
                            submittedAt=case["submitted"]["submittedAt"], protectedAt=None, removedAt=case["removed"],
                            recording="missing", evidenceSha256=None, reestimatedYen=None,
                            liveAcceptance="unverified", simulationOnly=True)
        capture = dict(events=windows.startup(self.binding), startAt=stamp("00:00:03"),
                       revokedAt=stamp("00:00:03.1"), desktopAt=stamp("00:00:03.2"),
                       capturedAt=stamp("00:00:04"))
        self.proof = dict(simulationOnly=True, liveAcceptance="unverified", capture=capture,
                          evidenceSha256=None, responses=[], checkedAt=stamp("00:00:05"))

    def save(self, name, value):
        raw = encode(value)
        (self.folder / name).write_bytes(raw)
        return sha256(raw).hexdigest()

    def verify(self, proof):
        pin = self.save("windows.json", proof)
        report = dict(self.summary, windowsSha256=pin)
        return lab.verify(self.folder, self.save("rehearsal.json", report), windows=True)

    def test_g3_staged_failover_is_between_recording_and_the_first_permitted_transfer(self):
        early = dict(method="before-delivery", armedAt=stamp("00:00:00"), blockedWhileActive=True,
                     blockedAt=stamp("00:00:04.1"), primaryStoppedAt=stamp("00:00:04.2"),
                     claimedAt=stamp("00:00:04.3"), deadline=stamp("00:30:00"))
        self.summary["supervision"].update(mode="primary-to-standby", takeover=early)
        proof = deepcopy(self.proof)
        proof["capture"]["transferAt"] = stamp("00:00:04.4")
        result = self.verify(proof)
        pin = self.save("rehearsal.json", result)
        self.assertEqual(lab.verify(self.folder, pin, before_delivery=True), result)
        with self.assertRaises(ValueError):
            lab.verify(self.folder, pin, direct=True)
        with self.assertRaises(ValueError):
            self.verify(self.proof)
        for time in ("00:00:03.9", "00:00:04.2999999", "00:00:05.0000001"):
            with self.subTest(transfer=time), self.assertRaises(ValueError):
                self.verify(dict(proof, capture=dict(proof["capture"], transferAt=stamp(time))))
        for changes in (dict(blockedWhileActive=1), dict(method="other"), dict(blockedAt=stamp("00:00:03.9999999")),
                        dict(armedAt=stamp("00:00:00.0000001")), dict(primaryStoppedAt=stamp("00:00:04.0999999")),
                        dict(primaryStoppedAt=stamp("00:00:04.3000001")), dict(claimedAt=stamp("00:00:05.1")),
                        dict(deadline=stamp("00:30:00.0000001")), dict(vmReleasedAt=stamp("00:00:04"))):
            self.summary["supervision"]["takeover"] = dict(early, **changes)
            with self.subTest(change=changes), self.assertRaises(ValueError):
                self.verify(proof)

    def test_g5_prior_windows_proof_cannot_certify_a_pre_delivery_handoff(self):
        result = self.verify(self.proof)
        with self.assertRaises(ValueError):
            lab.verify(self.folder, self.save("rehearsal.json", result), before_delivery=True)
        self.proof["capture"]["transferAt"] = stamp("00:00:04.4")
        with self.assertRaises(ValueError):
            self.verify(self.proof)

    def test_g5_pre_delivery_requires_both_a_standby_and_a_transfer_without_allocating_web(self):
        for failover, use_windows in ((False, False), (True, False), (False, True)):
            destination = self.folder / "unused"
            with self.subTest(failover=failover, windows=use_windows), self.assertRaises(ValueError):
                lab.rehearse(destination, windows=use_windows, failover=failover, before_delivery=True)
            self.assertFalse(destination.exists())

    def test_g4_collector_notice_binds_the_exact_trial_and_normalized_hashes(self):
        event = dict(trial=windows.identity(self.binding), recording="a"*64, windowsSha256="b"*64)
        pipe = MagicMock()
        pipe.poll.return_value = True
        pipe.recv_bytes.return_value = encode(event)
        result = windows.notice(pipe, self.binding)
        self.assertEqual((result[0], result[2], result[3]), ("a"*64, "stored", "b"*64))
        pipe.recv_bytes.return_value = encode(dict(event, recording=None))
        self.assertEqual(windows.notice(pipe, self.binding), (None, None, "withheld", "b"*64))
        for key, value in (("trial", "0"*64), ("recording", 1), ("windowsSha256", "bad"), ("data", "secret"),
                           ("windowsSha256", "0"*64), ("recording", "0"*64), ("recording", "E"*64)):
            pipe.recv_bytes.return_value = encode(dict(event, **{key: value}))
            with self.subTest(field=key, value=value):
                self.assertEqual(windows.notice(pipe, self.binding), (None, None, "failed", None))
        pipe.poll.return_value = False
        self.assertEqual(windows.notice(pipe, self.binding), (None, None, "failed", None))

    def test_g3_capture_must_have_time_for_the_entire_movie(self):
        capture = self.proof["capture"]
        windows.check_duration(capture, 800)
        for duration in (799.1, True, 801, 0, -1):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                windows.check_duration(capture, duration)
        with self.assertRaises(ValueError):
            windows.check_duration(dict(capture, desktopAt=stamp("00:00:03.2000001")), 800)

    def test_g4_only_the_collector_can_confirm_a_lost_response(self):
        for responses in windows.ACKNOWLEDGMENTS.values():
            windows.check_transfer("d"*64, responses)
            with self.assertRaises(ValueError):
                windows.check_transfer(None, responses)
            with self.assertRaises(ValueError):
                windows.check_transfer("0"*64, responses)
        for invalid in (["created"], ["created"]*3, ["unknown"]*2, [], ["created", "skipped"]):
            with self.assertRaises(ValueError):
                windows.check_transfer("a"*64, invalid)
        with self.assertRaises(ValueError):
            self.verify(dict(self.proof, evidenceSha256="c"*64, responses=["created"]*2))

    def test_g4_receipt_omission_cannot_claim_a_successful_recording(self):
        summary = self.verify(self.proof)
        self.assertEqual(summary["recording"], "missing")
        self.assertEqual(summary["recovery"]["evidence"], "Failed")
        self.assertIsNone(summary["actualYen"])
        self.assertIsNone(summary["reestimatedYen"])
        self.assertEqual(summary["liveAcceptance"], "unverified")
        for key, value in (("responses", ["created", "unknown"]), ("liveAcceptance", "passed"),
                           ("simulationOnly", 1), ("user", "private")):
            with self.subTest(field=key), self.assertRaises(ValueError):
                self.verify(dict(self.proof, **{key: value}))

    def test_g5_deletion_and_lookup_bound_the_entire_capture_and_transfer(self):
        for field, clock in (("startAt", "00:00:01.9999999"), ("startAt", "00:00:04"),
                             ("revokedAt", "00:00:02.9999999"), ("desktopAt", "00:00:03.0999999"),
                             ("capturedAt", "00:00:05.0000001"), ("checkedAt", "00:00:06.0000001")):
            mutated = deepcopy(self.proof)
            (mutated if field == "checkedAt" else mutated["capture"])[field] = stamp(clock)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.verify(mutated)

    def test_g5_unpinned_stale_duplicate_and_foreign_results_are_never_accepted(self):
        legacy = self.save("rehearsal.json", self.summary)
        self.assertEqual(lab.verify(self.folder, legacy), self.summary)
        with self.assertRaises(ValueError):
            lab.verify(self.folder, legacy, windows=True)
        self.save("windows.json", self.proof)
        with self.assertRaises(ValueError):
            lab.verify(self.folder, legacy)
        result = self.verify(self.proof)
        (self.folder/"windows.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            lab.verify(self.folder, self.save("rehearsal.json", result))
        other = deepcopy(self.proof)
        other["capture"]["events"] = windows.startup(example()["binding"])
        with self.assertRaises(ValueError):
            self.verify(other)
        pipe = MagicMock()
        pipe.poll.return_value = True
        pipe.recv_bytes.return_value = b'{"a":1,"a":2}'
        with self.assertRaises(ValueError):
            windows.receive_json(pipe, 1)

    def test_g5_invalid_ack_mode_never_allocates_a_disposable_stack(self):
        for windows_mode, withhold, ack in ((False, False, "movie"), (True, True, "receipt"), (True, False, "other")):
            destination = self.folder / "unused"
            with self.assertRaises(ValueError):
                lab.rehearse(destination, windows=windows_mode, withhold=withhold, lose_ack=ack)
            self.assertFalse(destination.exists())

    def test_g5_only_local_folders_are_accepted_and_output_is_never_reused(self):
        self.assertEqual(lab.output_path(self.folder, verify=True), self.folder)
        self.assertEqual(lab.output_path(self.folder/"new", verify=False), self.folder/"new")
        with self.assertRaises(ValueError):
            lab.output_path(self.folder, verify=False)
        with patch.object(Path, "lstat", side_effect=AssertionError("Network inspection")):
            for verify in (True, False):
                with self.subTest(verify=verify), self.assertRaises(ValueError):
                    lab.output_path(Path("//synthetic.invalid/share/record"), verify=verify)

    def test_g5_reparse_parent_is_rejected_before_looking_inside(self):
        with patch.object(Path, "lstat") as inspect:
            inspect.return_value.st_mode = 0o40700
            inspect.return_value.st_file_attributes = 0x400
            with self.assertRaises(ValueError):
                lab.output_path(self.folder / "private", verify=True)
            inspect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
