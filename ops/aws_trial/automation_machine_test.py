"""Windows / Linux client and owner boundary. Neither credential helper nor PowerShell may run here."""

import base64
import gzip
import json
import os
import socket
import sys
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import machine
import owner
from authority import Refused, canonical
from automation_aws_test import ACCOUNT, ANCHOR, REGION, SPEC
from automation_test import APPROVAL, JOB, NEXT, NOW, PIN, TERMS
from botocore.exceptions import ClientError
from guest_stages import DIAGNOSTICS
from operator_test import example, observation, runtime

INFO = {
    "Request": f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:DG50-Control-Request",
    "Machine": f"arn:aws:iam::{ACCOUNT}:role/DG50-Control-Machine",
    "Profile": ANCHOR.replace("trust-anchor/", "profile/"),
    "Anchor": ANCHOR,
    "Release": PIN,
}
REQUEST = {"job": JOB, "grant": APPROVAL, "release": PIN}
DONE = dict(
    REQUEST,
    phase="closed",
    charge=100,
    monthTotal=3000,
    mode="wpf",
    sent=NOW + 100,
    operation="observed",
    verdict="observed",
    receipt=PIN,
    zeros=[NOW + 200, NOW + 230],
    deleted=NOW + 330,
)


def recorded_result(row, steps, clip):
    return dict(row, issue=54, start=NOW, deadline=NOW+1800, protectedAt=row["sent"], movie=dict(
        sha256=sha256(clip).hexdigest(), durationMs=steps["end"], frames=8, stepMs=steps["invoked"],
    ))


class Bridge(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.files = {}
        for key in ("helper", "certificate", "privateKey"):
            path = self.root / key
            path.write_bytes(b"fixture")
            path.chmod(0o600)
            self.files[key] = str(path)
        self.files["sha256"] = sha256(b"fixture").hexdigest()
        self.mocked = {}
        for key, change in (
            ("clock", patch("time.time", return_value=NOW)),
            ("socket", patch.object(socket.socket, "connect", side_effect=AssertionError("offline"))),
            ("run", patch("subprocess.run")),
            ("boto", patch("machine.boto3.Session")),
            ("owner", patch("owner.client")),
        ):
            self.mocked[key] = change.start()
            self.addCleanup(change.stop)
        self.aws = self.mocked["boto"].return_value.client.return_value
        self.aws.get_caller_identity.return_value = {
            "Account": ACCOUNT,
            "Arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/DG50-Control-Machine/client",
        }
        self.creds = {
            "AccessKeyId": "synthetic",
            "SecretAccessKey": "secret",
            "SessionToken": "ephemeral",
            "Version": 1,
            "Expiration": datetime.fromtimestamp(NOW + 900, UTC).isoformat(),
        }
        self.proc = SimpleNamespace(returncode=0, stdout=canonical(self.creds).encode())
        self.mocked["run"].return_value = self.proc

    def test_g1_machine_is_bound_to_temporary_session_and_clean_environment(self):
        with patch.dict(os.environ, AWS_ACCESS_KEY_ID="must-never-use", AWS_PROFILE="owner"):
            machine.authenticate(INFO, self.files)
        cmd = self.mocked["run"].call_args
        self.assertFalse(any(k.upper().startswith("AWS_") for k in cmd.kwargs["env"]))
        self.assertEqual(cmd.args[0][1], "credential-process")
        self.assertIn("900", cmd.args[0])
        self.assertNotIn("secret", str(cmd))
        self.assertEqual(self.mocked["boto"].call_args.kwargs["aws_session_token"], "ephemeral")
        self.assertTrue(self.aws.get_caller_identity.called)

    def test_g1_changed_target_signer_and_foreign_identity_cannot_submit(self):
        for key, value in (
            ("Profile", "other"),
            ("Request", INFO["Request"].replace("Request", "Owner")),
            ("Anchor", ANCHOR.replace(ACCOUNT, "0" * 12)),
        ):
            with self.assertRaises(Refused):
                machine.authenticate(dict(INFO, **{key: value}), self.files)
        with self.assertRaises(Refused):
            machine.authenticate(INFO, dict(self.files, sha256=PIN))
        self.mocked["run"].assert_not_called()
        self.aws.get_caller_identity.return_value["Arn"] = (
            f"arn:aws:sts::{ACCOUNT}:assumed-role/OwnerAdministrator/me"
        )
        with self.assertRaisesRegex(Refused, "identity"):
            machine.Agent(INFO, self.files).invoke(dict(REQUEST, action="submit"))
        self.aws.invoke.assert_not_called()

    def test_g1_no_static_expired_or_excessively_long_credentials(self):
        for value in (
            {"SessionToken": ""},
            {"Expiration": datetime.fromtimestamp(NOW, UTC).isoformat()},
            {"Expiration": datetime.fromtimestamp(NOW + 3600, UTC).isoformat()},
        ):
            self.proc.stdout = canonical(dict(self.creds, **value)).encode()
            with self.assertRaises(Refused):
                machine.authenticate(INFO, self.files)
        self.mocked["boto"].assert_not_called()

    def test_g1_bootstrap_detects_tampering_before_contacting_owner_account(self):
        with patch.object(owner, "HERE", self.root):
            checks = {}
            for filename in owner.FILES:
                data = canonical(SPEC).encode() if filename == "spec.json" else b"reviewed"
                (self.root / filename).write_bytes(data)
                checks[filename] = sha256(data).hexdigest()
            body = canonical(checks).encode()
            (self.root / "checksums.json").write_bytes(body)
            pin = sha256(body).hexdigest()
            (self.root / "control.zip").write_bytes(b"replaced")
            with self.assertRaisesRegex(ValueError, "checksum"):
                owner.authorize(pin)
            self.mocked["owner"].assert_not_called()
            (self.root / "control.zip").write_bytes(b"reviewed")
            sts = self.mocked["owner"].return_value
            sts.get_caller_identity.return_value = {"Account": ACCOUNT, "Arn": INFO["Machine"]}
            with self.assertRaisesRegex(ValueError, "owner"):
                owner.authorize(pin)
            sts.get_caller_identity.return_value["Arn"] = (
                f"arn:aws:sts::{ACCOUNT}:assumed-role/OwnerAdministrator/me"
            )
            self.assertEqual(owner.authorize(pin), ACCOUNT)

    def test_g5_only_matching_result_can_be_delivered(self):
        agent = machine.Agent(INFO, self.files)
        for field in ("job", "grant", "release"):
            self.aws.invoke.return_value = {
                "StatusCode": 200,
                "Payload": BytesIO(canonical(dict(DONE, **{field: NEXT})).encode()),
            }
            with self.assertRaisesRegex(Refused, "mismatched"):
                agent.invoke(dict(REQUEST, action="sync"))

    def test_g1_recovery_window_is_exclusive_and_carries_only_the_bound_job(self):
        agent = machine.Agent(INFO, self.files)
        event = dict(action="window", release=PIN)
        window = dict(grant=APPROVAL, release=PIN, mode="wpf", drillJob=JOB)

        def reply(row):
            self.aws.invoke.return_value = {"StatusCode": 200, "Payload": BytesIO(canonical(row).encode())}

        reply(window)
        self.assertEqual(agent.invoke(event), window)
        reply(window)
        with self.assertRaisesRegex(Refused, "drill-scope"):
            machine.prepare(agent, self.root, JOB)
        self.assertFalse((self.root / (JOB + ".json")).exists())
        for change in (dict(drillJob="other"), dict(mode="rehearsal"), dict(identifiers=["private"])):
            reply(dict(window, **change))
            with self.subTest(change=change), self.assertRaises(Refused):
                agent.invoke(event)

    def test_g5_journal_is_durable_before_send_and_cannot_be_rebound(self):
        path = machine.journal(self.root, JOB, APPROVAL, PIN)
        self.assertEqual(machine.load(path), REQUEST)
        self.assertEqual(path, machine.journal(self.root, JOB, APPROVAL, PIN))
        with self.assertRaises(Refused):
            machine.journal(self.root, JOB, NEXT, PIN)
        self.assertEqual(machine.load(path), REQUEST)

    def test_g2_new_job_discovers_grant_only_once_while_resume_keeps_its_original_authorization(self):
        agent = MagicMock(info=INFO)
        agent.invoke.return_value = {"grant": APPROVAL, "release": PIN, "mode": "wpf"}
        path = machine.prepare(agent, self.root, JOB)
        agent.invoke.return_value = {"grant": NEXT, "release": PIN, "mode": "wpf"}
        self.assertEqual(machine.prepare(agent, self.root, JOB), path)
        agent.invoke.assert_called_once_with({"action": "window", "release": PIN})
        self.assertEqual(machine.load(path), REQUEST)

    def test_g5_submit_disconnect_only_resumes_status_and_records_a_single_private_note(self):
        agent = MagicMock()
        agent.invoke.side_effect = [
            TimeoutError(),
            Refused("check-status"),
            dict(DONE, phase="watching"),
            DONE,
        ]

        def deliver(text):
            machine.deliver(self.root, JOB, text)

        with redirect_stdout(StringIO()):
            row = machine.follow(agent, REQUEST, "submit", report=deliver, wait=lambda _: None)
        self.assertEqual(
            [c.args[0]["action"] for c in agent.invoke.call_args_list], ["submit", "sync", "sync", "sync"]
        )
        deliver(machine.note(row))
        self.mocked["run"].assert_called_once()
        args = self.mocked["run"].call_args.args[0]
        self.assertEqual(args[-4:-1], ["Note", "50", "-Text"])
        self.assertEqual(args[-1], machine.note(DONE))
        self.assertNotIn("arn:", args[-1])
        self.assertNotIn("secret", args[-1])
        self.assertNotIn("公開", args[-1])
        self.assertIn("30秒", args[-1])

    def test_g5_images_return_to_one_job_only_and_local_conflicts_are_preserved(self):
        from operator_test import example

        sample = example()
        agent = MagicMock()
        agent.invoke.return_value = dict(DONE, images={k: sample[k] for k in ("steps", "frames")})
        machine.collect_images(agent, REQUEST, DONE, self.root)
        self.assertEqual(len(list((self.root / JOB).glob("*.png"))), 4)
        marker = machine.load(self.root / JOB / "proof.json")
        self.assertEqual(marker["receipt"], PIN)
        machine.collect_images(agent, REQUEST, DONE, self.root)
        old = self.root / JOB / "1.png"
        old.write_bytes(b"older evidence")
        with self.assertRaisesRegex(Refused, "local-conflict"):
            machine.collect_images(agent, REQUEST, DONE, self.root)
        self.assertEqual(old.read_bytes(), b"older evidence")

    def test_g3_and_g4_recording_is_preserved_with_the_matching_steps_and_played_after_cleanup(self):
        sample = example()
        clip = b"synthetic MP4 fixture"
        row = recorded_result(DONE, sample["steps"], clip)
        video = base64.b64encode(gzip.compress(clip)).decode("ascii")
        images = dict(steps=sample["steps"], frames=sample["frames"], video=video)
        agent = MagicMock()
        agent.invoke.return_value = dict(row, images=images)
        unpack = MagicMock(return_value=(clip, row["movie"]))
        with patch.dict(sys.modules, wpf_movie=SimpleNamespace(unpack_video=unpack)), patch.object(
            machine, "playback"
        ) as playback:
            machine.collect_images(agent, REQUEST, row, self.root)
            unpack.assert_called_once()
            self.assertEqual(unpack.call_args.args[:2], (video, sample["steps"]))
            frames = unpack.call_args.args[2]
            self.assertEqual([(360, 216)] * 4, [frame.size for frame in frames])
            playback.assert_called_once_with(clip, sample["steps"]["end"], frames=8)
            directory = self.root / JOB
            self.assertEqual((directory / "capture.mp4").read_bytes(), clip)
            proof = machine.load(directory / "proof.json")
            self.assertEqual({k: proof[k] for k in ("issue", "protectedAt", "movie")},
                             {k: row[k] for k in ("issue", "protectedAt", "movie")})
            self.assertEqual(proof["steps"], sample["steps"])
            self.assertEqual(proof["frameSha256"], [
                sha256((directory / f"{i}.png").read_bytes()).hexdigest() for i in range(1, 5)
            ])
            machine.collect_images(agent, REQUEST, row, self.root)
            (directory / "capture.mp4").write_bytes(b"previous recording")
            with self.assertRaisesRegex(Refused, "local-conflict"):
                machine.collect_images(agent, REQUEST, row, self.root)
            self.assertEqual((directory / "capture.mp4").read_bytes(), b"previous recording")

    def test_g3_modified_unprotected_or_unplayable_recordings_leave_no_local_proof(self):
        sample = example()
        clip = b"synthetic MP4 fixture"
        row = recorded_result(DONE, sample["steps"], clip)
        images = dict(steps=sample["steps"], frames=sample["frames"], video="fixture")
        message = dict(row, images=images)
        agent = MagicMock()
        unpack = MagicMock(return_value=(clip, row["movie"]))
        with patch.dict(sys.modules, wpf_movie=SimpleNamespace(unpack_video=unpack)), patch.object(
            machine, "playback"
        ) as playback:
            for missing in ("issue", "movie", "protectedAt", "start", "deadline"):
                agent.invoke.return_value = {k: v for k, v in message.items() if k != missing}
                with self.subTest(missing=missing), self.assertRaises(Refused):
                    machine.collect_images(agent, REQUEST, row, self.root)
            for invalid in (dict(issue=54.0), dict(protectedAt=row["sent"] - 1),
                            dict(protectedAt=row["zeros"][0] + 1), dict(job=NEXT),
                            dict(start=NOW+1, deadline=NOW+1801),
                            dict(movie=dict(row["movie"], frames=7)),
                            dict(images=dict(images, name="desktop.mp4"))):
                agent.invoke.return_value = dict(message, **invalid)
                with self.subTest(invalid=invalid.keys()), self.assertRaises(Refused):
                    machine.collect_images(agent, REQUEST, row, self.root)
            playback.assert_not_called()

            agent.invoke.return_value = message
            unpack.side_effect = ValueError("untrusted clip")
            with self.assertRaisesRegex(Refused, "movie-content"):
                machine.collect_images(agent, REQUEST, row, self.root)
            unpack.side_effect = None
            unpack.return_value = (b"modified clip", row["movie"])
            with self.assertRaisesRegex(Refused, "movie-proof"):
                machine.collect_images(agent, REQUEST, row, self.root)
            unpack.return_value = (clip, row["movie"])
            playback.side_effect = ValueError("unplayable clip")
            with self.assertRaisesRegex(Refused, "movie-playback"):
                machine.collect_images(agent, REQUEST, row, self.root)
            self.assertFalse((self.root / JOB).exists())

    def test_g3_archive_limit_covers_four_frames_and_a_bounded_video(self):
        agent = machine.Agent(INFO, self.files)
        request = dict(REQUEST, action="images")
        steps = example()["steps"]
        row = recorded_result(DONE, steps, b"clip")
        images = dict(steps=steps, frames=["A" * 87384] * 4, video="A" * 213336)
        archive = dict(row, images=images)
        raw = canonical(archive).encode()
        self.assertGreater(len(raw), 400000)
        self.aws.invoke.return_value = {"StatusCode": 200, "Payload": BytesIO(raw)}
        self.assertEqual(agent.invoke(request), archive)
        self.aws.invoke.return_value["Payload"] = BytesIO(raw + b" " * 600000)
        with self.assertRaisesRegex(Refused, "response-size"):
            agent.invoke(request)

    def test_g4_recording_note_routes_to_54_and_marks_missing_protection(self):
        row = recorded_result(DONE, example()["steps"], b"clip")
        self.assertIn("録画 SHA-256 " + row["movie"]["sha256"], machine.note(row))
        machine.deliver(self.root, JOB, machine.note(row))
        self.assertEqual(self.mocked["run"].call_args.args[0][-4:-1], ["Note", "54", "-Text"])
        del row["protectedAt"]
        with self.assertRaisesRegex(Refused, "movie-protection"):
            machine.note(row)
        row["verdict"] = "unconfirmed"
        text = machine.note(row)
        self.assertIn("#54", text)
        self.assertIn("VM終了前の証跡保全は未確認", text)

    def test_g3_movie_recovery_rejects_conflicting_protection_before_reporting(self):
        row = recorded_result(DONE, example()["steps"], b"clip")
        for invalid in (dict(row, verdict="unconfirmed"),
                        dict(DONE, issue=54, start=NOW, deadline=NOW+1800, verdict="unconfirmed", operation="unconfirmed",
                             protectedAt=DONE["sent"])):
            with self.subTest(operation=invalid["operation"]), self.assertRaisesRegex(Refused, "movie-protection"):
                machine.note(invalid)

    def test_g4_movie_recovery_sync_reports_once_and_never_requests_unverified_media(self):
        row = recorded_result(DONE, example()["steps"], b"clip")
        row["verdict"] = "unconfirmed"
        del row["protectedAt"]
        (self.root / "machine.json").write_text(canonical(INFO))
        (self.root / "identity.json").write_text(canonical(self.files))
        jobs = self.root / "jobs"
        machine.journal(jobs, JOB, APPROVAL, PIN)
        with (
            patch.object(sys, "argv", ["machine", "sync", JOB, "--folder", str(self.root)]),
            redirect_stdout(StringIO()), patch.object(machine, "Agent") as agent,
        ):
            agent.return_value.invoke.return_value = row
            for _ in range(2):
                with self.assertRaises(SystemExit) as exit_code:
                    machine.main()
                self.assertEqual(2, exit_code.exception.code)
            self.assertEqual([dict(REQUEST, action="sync")] * 2,
                             [call.args[0] for call in agent.return_value.invoke.call_args_list])
            self.mocked["run"].assert_called_once()
            self.assertIn("VM終了前の証跡保全は未確認", self.mocked["run"].call_args.args[0][-1])
            self.assertFalse((jobs / JOB).exists())

    def test_g4_sync_requires_playback_before_reporting_the_recorded_observation(self):
        row = recorded_result(DONE, example()["steps"], b"clip")
        (self.root / "machine.json").write_text(canonical(INFO))
        (self.root / "identity.json").write_text(canonical(self.files))
        jobs = self.root / "jobs"
        machine.journal(jobs, JOB, APPROVAL, PIN)
        argv = ["machine", "sync", JOB, "--folder", str(self.root)]
        with (
            patch.object(sys, "argv", argv), redirect_stdout(StringIO()),
            patch.object(machine, "Agent") as agent,
            patch.object(machine, "collect_images", side_effect=Refused("movie-playback")) as collect,
        ):
            agent.return_value.invoke.return_value = row
            with self.assertRaisesRegex(Refused, "movie-playback"):
                machine.main()
            self.mocked["run"].assert_not_called()
            self.assertFalse((jobs / (JOB + ".reported")).exists())

            collect.side_effect = None
            machine.main()
            self.mocked["run"].assert_called_once()
            self.assertEqual(self.mocked["run"].call_args.args[0][-4:-1], ["Note", "54", "-Text"])

    def test_g5_failed_ticket_write_is_resumable_without_resubmission(self):
        text = machine.note(DONE)
        self.proc.returncode = 1
        with self.assertRaisesRegex(Refused, "report-pending"):
            machine.deliver(self.root, JOB, text)
        self.proc.returncode = 0
        machine.deliver(self.root, JOB, text)
        self.assertEqual(self.mocked["run"].call_count, 2)
        self.assertEqual(len((self.root / (JOB + ".reported")).read_text().strip()), 64)

    def test_g5_no_implicit_publication_or_unverified_completion(self):
        for patch_ in (
            {"receipt": None},
            {"stage": "input\ncomplete"},
            {"zeros": [0, 29]},
            {"sent": None},
            {"deleted": None},
            {"phase": "creating"},
        ):
            with self.assertRaises(Refused):
                machine.note(dict(DONE, **patch_))
        text = machine.note(dict(DONE, operation="unconfirmed", verdict="unconfirmed"))
        self.assertIn("操作未判定", text)
        self.assertNotIn("合格", text)
        recovered = machine.note(dict(DONE, verdict="unconfirmed"))
        self.assertIn("VM終了前の証跡保全は未確認", recovered)
        self.assertNotIn("VM終了前の証跡保全は未確認", machine.note(DONE))
        text = machine.note(dict(DONE, operation="guest-failed", verdict="guest-failed", stage="task-exit"))
        self.assertIn("失敗", text)
        self.assertIn("task-exit", text)
        text = machine.note(dict(DONE, phase="deleting", hold="delete-failed", deleted=None))
        self.assertIn("管理者", text)
        self.assertNotIn("削除履歴を確認", text)

    def test_g5_only_the_known_failure_stage_and_its_explanation_reach_the_issue(self):
        row = dict(
            DONE, operation="guest-failed", verdict="guest-failed", error="private log", exitCode=999999
        )
        for stage, label in DIAGNOSTICS.items():
            with self.subTest(stage=stage):
                details = {}
                if stage == "task-conflict":
                    details["diagnostic"] = dict(
                        taskObserved=True, checkpoint="receipt", exitCode="00000000",
                        observation=observation(process="seen", processExit="00000001"),
                    )
                if stage == "task-history-restore":
                    with self.assertRaisesRegex(Refused, "invalid-diagnostic"):
                        machine.note(dict(row, stage=stage))
                    details["diagnostic"] = dict(
                        taskObserved=True, checkpoint="receipt", exitCode="00000000",
                        observation=observation(process="seen", processExit="00000000"),
                        runtime=runtime(history="failed"),
                    )
                if stage in ("task-progress", "app-progress-write"):
                    details["diagnostic"] = dict(
                        taskObserved=True, checkpoint="invalid",
                        exitCode="00000000" if stage == "task-progress" else "0044500E",
                    )
                text = machine.note(dict(row, stage=stage, **details))
                self.assertIn(f"合成WPFの失敗記録を確認（{stage}） {label}", text)
                self.assertNotIn("private log", text)
                self.assertNotIn("999999", text)
                self.assertNotIn("合格", text)
        for stage in (None, "done", "", [], "app-save\nprivate", "app-unknown"):
            with self.assertRaisesRegex(Refused, "stage"):
                machine.note(dict(row, stage=stage))
        with self.assertRaisesRegex(Refused, "stage"):
            machine.note(dict(DONE, stage="app-guard"))

    def test_g5_known_results_have_hints_and_unknown_values_keep_all_eight_digits(self):
        row = dict(DONE, operation="guest-failed", verdict="guest-failed", stage="task-exit")
        for code, hint in (
            ("00000001", None), ("00041306", "強制終了"), ("8007010B", "ディレクトリ名が無効"),
            ("C0000135", "DLL"), ("E0434352", ".NET"), ("FFFFFFFF", None),
        ):
            detail = dict(taskObserved=True, exitCode=code, checkpoint="save-requested")
            text = machine.note(dict(row, diagnostic=detail))
            self.assertIn("0x" + code, text)
            self.assertIn("保存ボタンの呼び出し完了", text)
            if hint:
                self.assertIn(hint, text)
                self.assertIn("参考情報", text)
            else:
                self.assertNotIn("参考情報", text)
            self.assertNotIn("合格", text)
        missing = dict(taskObserved=False, checkpoint="unknown")
        text = machine.note(dict(row, stage="task-observe", diagnostic=missing))
        self.assertIn("未確認", text)
        self.assertIn("未取得", text)
        self.assertNotIn("0x", text)
        self.assertIn("起動の有無は不明", text)

    def test_g5_issue_distinguishes_scheduler_result_from_process_and_missing_checkpoint(self):
        detail = dict(taskObserved=True, checkpoint="unknown", exitCode="00041306",
                      observation=observation(process="seen", processExit="C0000135",
                                              session="different", reason="terminated"))
        row = dict(DONE, operation="guest-failed", verdict="guest-failed", stage="task-exit", diagnostic=detail)
        text = machine.note(row)
        for expected in ("実行時刻のみ一致", "0x00041306", "0xC0000135", "必要な DLL", "別セッション",
                         "強制終了（理由不明）", "Main 到達は不明"):
            self.assertIn(expected, text)
        for incorrect in ("起動の有無は不明", "実行時間超過", "合格"):
            self.assertNotIn(incorrect, text)

    def test_g5_raw_or_inconsistent_diagnostics_are_never_displayed_or_published(self):
        agent = machine.Agent(INFO, self.files)
        detail = dict(taskObserved=True, checkpoint="receipt", exitCode="00000000")
        for change in (dict(log="private"), dict(checkpoint="private"), dict(exitCode="0000000g"),
                       dict(observation=observation(reason="private")), dict(observation=observation(pid=1)),
                       dict(observation=observation(process="seen",processExit="00041306")),
                       dict(exitCode="00041306"), dict(checkpoint="entry"), dict(taskObserved=1)):
            row = dict(DONE, diagnostic=dict(detail, **change))
            self.aws.invoke.return_value = {"StatusCode": 200, "Payload": BytesIO(canonical(row).encode())}
            with self.assertRaisesRegex(Refused, "invalid-diagnostic"):
                agent.invoke(dict(REQUEST, action="status"))
            with self.assertRaisesRegex(Refused, "invalid-diagnostic"):
                machine.note(row)
        for change in (dict(mode="rehearsal"), dict(operation="unconfirmed")):
            with self.assertRaisesRegex(Refused, "invalid-diagnostic"):
                machine.note(dict(DONE, diagnostic=detail, **change))

    def test_g5_issue_separates_process_lifetime_from_late_poll_without_rewriting_previous_notes(self):
        detail = dict(taskObserved=True, checkpoint="unknown", exitCode="00041306",
                      observation=observation(running=True, recent=False, firstReady="late", process="seen",
                                              processExit="0000042B", reason="unavailable"))
        row = dict(DONE, operation="guest-failed", verdict="guest-failed", stage="task-exit", diagnostic=detail)
        old = machine.note(row)
        self.assertNotIn("タスク制限", old)
        detail["runtime"] = runtime(firstReadyMs=68000, lastAliveMs=60000, exitSeenMs=66000, durationMs=61017,
                                    modules={"clr":105,"fxr":94}, moduleRead="partial", maxPollGapMs=6000)
        text = machine.note(row)
        for label in ("復元済み","初回終了候補68000ms","最大照会間隔6000ms","プロセス実行時間61017ms",
                      "一部照会不能","hostfxr 94ms、CoreCLR 105ms","Main 到達は不明"):
            self.assertIn(label,text)
        self.assertNotIn("実行時間超過", text)
        detail["runtime"]["modules"]["private"] = 50
        with self.assertRaisesRegex(Refused, "invalid-diagnostic"):
            machine.note(row)
        del detail["runtime"]
        self.assertEqual(machine.note(row),old)

    def test_g5_image_proof_cannot_switch_diagnostics(self):
        from operator_test import example

        detail = dict(taskObserved=True, checkpoint="receipt", exitCode="00000000")
        row = dict(DONE, diagnostic=detail)
        agent = MagicMock()
        sample = example()
        agent.invoke.return_value = dict(row, images={k: sample[k] for k in ("steps", "frames")})
        machine.collect_images(agent, REQUEST, row, self.root)
        proof = machine.load(self.root / JOB / "proof.json")
        self.assertEqual(proof["diagnostic"], detail)
        agent.invoke.return_value["diagnostic"] = dict(detail, taskObserved=False)
        with self.assertRaisesRegex(Refused, "invalid-diagnostic"):
            machine.collect_images(agent, REQUEST, row, self.root)

    def test_g5_legacy_failure_is_not_posted_again_on_sync(self):
        text = machine.note(dict(DONE, operation="guest-failed", verdict="guest-failed", stage="task-exit"))
        expected = machine.note(DONE).replace(
            "合成WPFの操作証跡を確認", "合成WPFの失敗記録を確認（task-exit）"
        )
        marker = self.root / (JOB + ".reported")
        marker.write_bytes(sha256(expected.encode()).hexdigest().encode() + b"\n")
        machine.deliver(self.root, JOB, text)
        self.mocked["run"].assert_not_called()

    def test_g5_denied_assume_role_and_zero_checks_are_reported_without_raw_errors(self):
        row = dict(
            DONE,
            mode="rehearsal",
            sent=None,
            operation="unconfirmed",
            fault="recovery-assume-denied",
            verdict="recovery-assume-denied",
        )
        text = machine.note(row)
        self.assertIn("回収役", text)
        self.assertIn("AssumeRole", text)
        self.assertIn("30秒間隔", text)
        self.assertIn("起動要求なし", text)
        self.assertNotIn("予行を確認", text)
        self.assertNotIn("合格", text)
        bad = machine.note(dict(row, fault="secret: arn:aws:evil", verdict="secret", lastCheck="secret"))
        self.assertNotIn("secret", bad)
        self.assertNotIn("arn:", bad)


class Installation(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.clients = {key: MagicMock() for key in ("sts", "lambda", "s3", "cloudformation")}
        for change in (
            patch.object(socket.socket, "connect", side_effect=AssertionError("offline")),
            patch.object(owner, "HERE", self.folder),
            patch.object(owner, "client", side_effect=self.clients.__getitem__),
        ):
            change.start()
            self.addCleanup(change.stop)
        source = {
            "spec.json": SPEC,
            "seed.json": {"Resources": {}},
            "control.json": {"Outputs": {"Release": {"Value": PIN}}},
        }
        files = {}
        for name in owner.FILES:
            body = canonical(source.get(name, name)).encode()
            (self.folder / name).write_bytes(body)
            files[name] = sha256(body).hexdigest()
        manifest = canonical(files).encode()
        (self.folder / "checksums.json").write_bytes(manifest)
        self.digest = sha256(manifest).hexdigest()
        self.clients["sts"].get_caller_identity.return_value = {
            "Arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/OwnerAdministrator/human",
            "Account": ACCOUNT,
        }
        self.api = self.clients["lambda"]
        self.api.get_function_configuration.return_value = {
            "FunctionArn": f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:DG50-Control-Owner",
            "CodeSha256": base64.b64encode(bytes.fromhex(files["control.zip"])).decode(),
            "Environment": {"Variables": {"RELEASE": PIN}},
        }
        self.cf = self.clients["cloudformation"]
        self.s3 = self.clients["s3"]
        self.stacks = {}
        self.objects = {}

        def describe(StackName):
            for info in self.stacks.values():
                if StackName in (info["StackName"], info["StackId"]):
                    return {"Stacks": [info]}
            raise ClientError(
                {"Error": {"Code": "ValidationError", "Message": "Stack does not exist"}}, "DescribeStacks"
            )

        def create(**args):
            name = args["StackName"]
            self.assertNotIn(name, self.stacks)
            arn = (
                f"arn:aws:cloudformation:{REGION}:{ACCOUNT}:stack/{name}/12345678-1234-1234-1234-0123456789ab"
            )
            self.stacks[name] = {
                "StackId": arn,
                "StackName": name,
                "StackStatus": "CREATE_COMPLETE",
                "Parameters": args["Parameters"],
                "Outputs": [{"OutputKey": k, "OutputValue": v} for k, v in INFO.items()],
                "body": args["TemplateBody"],
            }
            return {"StackId": arn}

        def put(**args):
            self.assertEqual(args["ExpectedBucketOwner"], ACCOUNT)
            self.assertEqual(args["IfNoneMatch"], "*")
            key = args["Key"]
            if key in self.objects:
                raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
            self.objects[key] = {
                "ContentLength": len(args["Body"]),
                "VersionId": key + "-1",
                "ChecksumSHA256": args["ChecksumSHA256"],
            }

        self.cf.describe_stacks.side_effect = describe
        self.cf.create_stack.side_effect = create
        self.cf.get_template.side_effect = lambda StackName, TemplateStage: {
            "TemplateBody": describe(StackName)["Stacks"][0]["body"]
        }
        self.s3.put_object.side_effect = put
        self.s3.head_object.side_effect = lambda **args: self.objects[args["Key"]]

    def invoke(self, *args):
        with (
            patch.object(sys, "argv", ["owner.py", "--sha256", self.digest, *args]),
            redirect_stdout(StringIO()),
        ):
            owner.main()

    def test_g1_install_reconnects_after_interruption_without_replacing_or_granting(self):
        wait = self.cf.get_waiter.return_value.wait
        wait.side_effect = [None, TimeoutError(), None, None, None, None]
        with self.assertRaises(TimeoutError):
            self.invoke("install")
        self.assertFalse((self.folder / "machine.json").exists())
        self.invoke("install")
        self.invoke("install")
        self.assertEqual(owner.read("machine.json"), INFO)
        self.assertEqual(self.cf.create_stack.call_count, 2)
        self.assertEqual(set(self.stacks), {"DG50-Control-Files", "DG50-Control"})
        self.assertEqual(set(self.objects), {"control.zip", "fixture.zip"})
        self.assertEqual(
            {i["ParameterValue"] for i in self.stacks[owner.STACK]["Parameters"]},
            {"control.zip-1", "fixture.zip-1"},
        )
        self.api.invoke.assert_not_called()
        self.cf.delete_stack.assert_not_called()
        self.cf.update_stack.assert_not_called()

    def test_g1_existing_incompatible_stack_or_modified_archive_stops_bootstrap(self):
        self.invoke("install")
        self.objects["fixture.zip"]["VersionId"] = "null"
        with self.assertRaisesRegex(ValueError, "artifact"):
            self.invoke("install")
        self.objects["fixture.zip"]["VersionId"] = "other"
        with self.assertRaisesRegex(ValueError, "stack"):
            self.invoke("install")
        self.stacks[owner.STACK + "-Files"]["body"] = '{"Resources":{"unexpected":{}}}'
        with self.assertRaisesRegex(ValueError, "different-stack"):
            self.invoke("install")
        self.cf.update_stack.assert_not_called()
        self.cf.delete_stack.assert_not_called()
        self.s3.delete_object.assert_not_called()

    def test_g1_different_owner_code_or_machine_target_aborts_before_authorization(self):
        self.invoke("install")
        values = self.stacks[owner.STACK]["Outputs"]
        next(i for i in values if i["OutputKey"] == "Request")["OutputValue"] = INFO["Request"].replace(
            "Request", "Owner"
        )
        with self.assertRaisesRegex(ValueError, "machine$"):
            self.invoke("install")
        self.assertEqual(owner.read("machine.json"), INFO)
        self.api.get_function_configuration.return_value["CodeSha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "release"):
            self.invoke("ledger")
        self.api.invoke.assert_not_called()

    def test_g2_owner_terms_roundtrip_with_explicit_zone_and_rejection_of_duplicate_mode(self):
        self.invoke("install")
        window = self.folder / "window.json"
        window.write_text('{"mode":"rehearsal","mode":"wpf"}', encoding="utf8")
        with self.assertRaisesRegex(ValueError, "duplicate-field"):
            self.invoke("grant", str(window))
        terms = {k: v for k, v in TERMS.items() if k != "action"}
        for key in ("start", "end", "asOf", "through"):
            terms[key] = datetime.fromtimestamp(TERMS[key], UTC).isoformat()
        window.write_text(canonical(dict(terms, end="2027-01-10T13:00:00")), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "timestamp"):
            self.invoke("grant", str(window))
        self.api.invoke.assert_not_called()
        window.write_text(canonical(terms), encoding="utf8")
        self.api.invoke.return_value = {
            "StatusCode": 200,
            "Payload": BytesIO(canonical({"grant": APPROVAL}).encode()),
        }
        self.invoke("grant", str(window))
        self.assertEqual(json.loads(self.api.invoke.call_args.kwargs["Payload"]), TERMS)


if __name__ == "__main__":
    unittest.main()
