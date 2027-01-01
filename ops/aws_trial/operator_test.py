"""Synthetic owner-gate, evidence and cleanup checks. No initialization, sign-in, or cloud call."""
import base64
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import socket
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, MagicMock
from zipfile import ZipFile

from PIL import Image

import operator_trial as op
from guest_stages import DIAGNOSTICS, EXIT_PHASES, STAGES, diagnostic_text, valid_diagnostic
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


def observation(**changes):
    return dict(dict(running=False, recent=True, firstReady="early", process="unseen",
                     session="same", reason="unavailable"), **changes)


def runtime(**changes):
    return dict(dict(limitSeconds=120, history="restored", moduleRead="ok", modules={"fxr":120,"clr":145},
                     maxPollGapMs=2000, firstReadyMs=2000, lastAliveMs=150, exitSeenMs=2000,
                     durationMs=1550, cleanupStop=False), **changes)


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
        for phase in STAGES:
            with self.subTest(phase=phase):
                failure=dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=False,phase=phase)
                if phase=="task-conflict":
                    failure["diagnostic"]=dict(taskObserved=True,checkpoint="receipt",exitCode="00000000",
                                               observation=observation(process="seen",processExit="FFFFFFFF"))
                if phase=="task-history-restore":
                    failure["diagnostic"]=dict(taskObserved=True,checkpoint="receipt",exitCode="00000000",
                                               observation=observation(process="seen"),runtime=runtime(history="failed"))
                if phase in ("task-progress","app-progress-write"):
                    failure["diagnostic"]=dict(taskObserved=True,checkpoint="invalid",
                                               exitCode="00000000" if phase=="task-progress" else "0044500E")
                with self.assertRaises(op.GuestFailure) as outcome:
                    op.check_output(json.dumps(failure).encode(),PLAN,VM)
                self.assertEqual(outcome.exception.phase,phase)
                for changes in (dict(phase="unknown"),dict(phase=["task-start"]),dict(instance="other"),
                                dict(kit="other"),dict(attempt="other"),dict(log="detail"),dict(frames=[]),
                                dict(exitCode=1),dict(path="local"),dict(ok=True),dict(phase="app-save\n")):
                    with self.assertRaises(op.Halt) as invalid:
                        op.check_output(json.dumps(dict(failure,**changes)).encode(),PLAN,VM)
                    self.assertNotIsInstance(invalid.exception,op.GuestFailure)

    def test_bug_50_time_only_and_running_are_distinct_for_the_same_scheduler_termination(self):
        plan=dict(PLAN,progressRequired=True,observationRequired=True)
        failure=dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=False,phase="task-exit")
        base=dict(taskObserved=True,checkpoint="unknown",exitCode="00041306")
        texts=set()
        for running,recent,bucket in ((False,True,"early"),(True,True,"middle"),
                                      (True,True,"near"),(True,False,"late")):
            detail=dict(base,observation=observation(running=running,recent=recent,firstReady=bucket))
            with self.assertRaises(op.GuestFailure) as report:
                op.check_output(json.dumps(dict(failure,diagnostic=detail)).encode(),plan,VM)
            self.assertEqual(report.exception.diagnostic,detail)
            text=diagnostic_text("task-exit",detail)
            self.assertIn("実行中を観測" if running else "実行時刻のみ",text)
            self.assertNotIn("タスク起動は確認済み",text)
            self.assertIn("0x00041306",text)
            self.assertIn("未観測",text)
            texts.add(text)
        self.assertEqual(len(texts),4)
        self.assertEqual(diagnostic_text("task-exit",base),
            "タスク起動は確認済み。終了値は0x00041306（参考情報・タスクの強制終了）。合成アプリの最終到達点は記録なし（起動の有無は不明）。")

    def test_g3_separate_process_result_cannot_turn_a_conflict_into_success(self):
        plan=dict(PLAN,progressRequired=True,observationRequired=True)
        detail=dict(taskObserved=True,checkpoint="receipt",exitCode="00000000")
        good=example()
        for process in (observation(process="seen",processExit="00000000"),observation(),
                        observation(process="seen"),observation(process="unavailable")):
            diag=dict(detail,observation=process)
            self.assertEqual(op.check_output(json.dumps(dict(good,diagnostic=diag)).encode(),plan,VM)[3],diag)
        for process in (observation(process="seen",processExit="8000809A"),observation(process="ambiguous"),
                        observation(reason="limit"),observation(reason="terminated")):
            diag=dict(detail,observation=process)
            self.assertFalse(valid_diagnostic("done",diag))
            self.assertTrue(valid_diagnostic("task-conflict",diag))
        for wrong in (None,False,1,"yes"):
            with self.assertRaises(op.Halt):
                op.check_output(json.dumps(dict(good,diagnostic=detail)).encode(),dict(plan,observationRequired=wrong),VM)
        with self.assertRaises(op.Halt):
            op.check_output(json.dumps(dict(good,diagnostic=detail)).encode(),plan,VM)
        self.assertEqual(op.check_output(json.dumps(dict(good,diagnostic=detail)).encode(),
                                         dict(PLAN,progressRequired=True),VM)[3],detail)
        self.assertFalse(valid_diagnostic("task-conflict",detail))
        self.assertFalse(valid_diagnostic("task-conflict",dict(detail,observation=observation())))

    def test_g1_history_restore_and_cleanup_can_block_success(self):
        base=dict(taskObserved=True,checkpoint="receipt",exitCode="00000000",
                  observation=observation(process="seen",reason="none"))
        for history in ("kept","restored"):
            self.assertTrue(valid_diagnostic("done",dict(base,runtime=runtime(history=history))))
        failed=dict(base,runtime=runtime(history="failed"))
        self.assertFalse(valid_diagnostic("done",failed))
        self.assertTrue(valid_diagnostic("task-history-restore",failed))
        self.assertTrue(valid_diagnostic("cleanup",failed))
        self.assertFalse(valid_diagnostic("task-history-restore",dict(base,runtime=runtime())))
        self.assertFalse(valid_diagnostic("done",dict(base,runtime=runtime(cleanupStop=True))))
        for reason,label in (("limit","実行時間超過"),("request","停止要求"),("disabled","履歴が無効"),
                             ("unavailable","履歴を取得できず"),("terminated","理由不明")):
            data=dict(base,exitCode="00041306",checkpoint="unknown",runtime=runtime(),
                      observation=observation(process="seen",processExit="0000042B",reason=reason))
            text=diagnostic_text("task-exit",data)
            self.assertIn(label,text)
            self.assertEqual("実行時間超過" in text,reason=="limit")

    def test_g2_times_are_bounded_and_agree_with_the_ready_bucket(self):
        def accepted(ms,bucket,**changes):
            return valid_diagnostic("task-exit",dict(
                taskObserved=True,checkpoint="unknown",exitCode="00041306",
                observation=observation(process="seen",firstReady=bucket),
                runtime=runtime(firstReadyMs=ms,**changes)))
        for ms,bucket in ((0,"early"),(4999,"early"),(5000,"early"),(5001,"middle"),(54999,"middle"),
                          (55000,"near"),(55001,"near"),(65999,"near"),(66000,"late"),(66001,"late"),
                          (1799999,"late"),(1800000,"late")):
            self.assertTrue(accepted(ms,bucket))
            self.assertFalse(accepted(ms,"none"))
        for ms in (-1,1800001,False,0.5,"0",None,[]):
            self.assertFalse(accepted(ms,"early" if ms==-1 else "late"))
            self.assertFalse(accepted(1000,"early",maxPollGapMs=ms))
            self.assertFalse(accepted(1000,"early",modules={"clr":ms}))
        for seconds in (119,121,120.0):
            self.assertFalse(accepted(1000,"early",limitSeconds=seconds))

    def test_g2_only_receipts_confirmed_within_the_observation_window_can_succeed(self):
        base=dict(taskObserved=True,checkpoint="receipt",exitCode="00000000",
                  observation=observation(process="seen",firstReady="late"))
        rt=runtime(firstReadyMs=130000,exitSeenMs=130000,maxPollGapMs=130000)
        self.assertTrue(valid_diagnostic("done",dict(base,runtime=rt)))
        for key in ("firstReadyMs","exitSeenMs","maxPollGapMs"):
            self.assertFalse(valid_diagnostic("done",dict(base,runtime={**rt,key:130001})))
        del rt["exitSeenMs"],rt["durationMs"]
        self.assertFalse(valid_diagnostic("done",dict(base,runtime=rt)))

    def test_g5_failed_restore_before_dispatch_preserves_the_stage_without_inventing_a_run(self):
        plan=dict(PLAN,progressRequired=True,observationRequired=True,runtimeRequired=True)
        failure=dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=False,phase="task-history-rollback")
        with self.assertRaises(op.GuestFailure) as failed:
            op.check_output(json.dumps(failure).encode(),plan,VM)
        self.assertEqual(failed.exception.phase,"task-history-rollback")
        self.assertIsNone(failed.exception.diagnostic)
        with self.assertRaisesRegex(op.Halt,"missing task diagnostic"):
            op.check_output(json.dumps(dict(failure,phase="task-history-restore")).encode(),plan,VM)

    def test_g3_only_a_pinned_process_may_have_modules_or_times(self):
        def accepted(rt,process="seen"):
            return valid_diagnostic("task-exit",dict(taskObserved=True,checkpoint="unknown",exitCode="00041306",
                                                     runtime=rt,observation=observation(process=process)))
        missing=runtime(moduleRead="none",modules={})
        for k in ("lastAliveMs","exitSeenMs","durationMs"):
            del missing[k]
        for process in ("unseen","unavailable","ambiguous"):
            self.assertTrue(accepted(missing,process))
            self.assertFalse(accepted(runtime(),process))
        self.assertTrue(accepted(runtime(moduleRead="partial")))
        self.assertTrue(accepted(runtime(moduleRead="unavailable",modules={})))
        for k in (*missing,"exitSeenMs","lastAliveMs"):
            incomplete=runtime()
            del incomplete[k]
            self.assertFalse(accepted(incomplete))
        for bad in (None,[],runtime(argv="private"),runtime(pid=1),runtime(history=[]),runtime(moduleRead={}),
                    runtime(modules={"private.dll":1}),runtime(modules=["clr"]),runtime(modules={"jit":2001}),
                    runtime(moduleRead="none"),runtime(moduleRead="unavailable"),runtime(lastAliveMs=2001),
                    runtime(cleanupStop=0),runtime(durationMs=-1),runtime(durationMs=False)):
            self.assertFalse(accepted(bad))

    def test_g4_new_runtime_is_required_without_changing_legacy_results(self):
        old=dict(PLAN,progressRequired=True,observationRequired=True)
        new=dict(old,runtimeRequired=True)
        base=dict(taskObserved=True,checkpoint="receipt",exitCode="00000000",
                  observation=observation(process="seen",processExit="00000000",reason="none"))
        data=example()
        def encode(d):
            return json.dumps(dict(data,diagnostic=d)).encode()
        self.assertEqual(op.check_output(encode(base),old,VM)[3],base)
        with self.assertRaisesRegex(op.Halt,"missing runtime"):
            op.check_output(encode(base),new,VM)
        good=dict(base,runtime=runtime())
        self.assertEqual(op.check_output(encode(good),new,VM)[3],good)
        for plan in (dict(PLAN,runtimeRequired=True),*(dict(old,runtimeRequired=x) for x in (0,1,False,None,[]))):
            with self.assertRaisesRegex(op.Halt,"protocol"):
                op.check_output(encode(good),plan,VM)

    def test_g5_observation_rejects_free_text_and_impossible_or_incomplete_results(self):
        detail=dict(taskObserved=True,checkpoint="unknown",exitCode="00041306")
        for key in observation():
            partial=observation()
            del partial[key]
            for invalid in (partial,observation(**{key:[]}),observation(**{key:"private"})):
                self.assertFalse(valid_diagnostic("task-exit",dict(detail,observation=invalid)))
        for invalid in (None,[],observation(running=1),observation(recent=0),observation(pid=123),
                        observation(reason="111"),observation(path="private"),observation(recent=False),
                        observation(processExit="00000000"),observation(process="ambiguous",processExit="FFFFFFFF"),
                        *(observation(process="seen",processExit=v) for v in
                          (1,None,"0","00041306\n","ffffffff","0x00000000","E04343520"))):
            self.assertFalse(valid_diagnostic("task-exit",dict(detail,observation=invalid)))
        self.assertFalse(valid_diagnostic("task-exit",dict(detail,taskObserved=False,observation=observation(recent=False))))
        code=dict(detail,observation=observation(process="seen",processExit="E0434352",session="different",reason="limit"))
        text=diagnostic_text("task-exit",code)
        for needle in ("0xE0434352","0x00041306","別セッション","時間超過",".NET の例外","Main 到達は不明"):
            self.assertIn(needle,text)
        self.assertNotIn("起動の有無は不明",text)
        both=dict(detail,observation=observation(process="seen",processExit="00041306"))
        self.assertEqual(diagnostic_text("task-exit",both).count("タスクの強制終了"),1)

    def test_g2_same_task_exit_preserves_five_distinct_windows_results(self):
        failure=dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=False,phase="task-exit")
        for code in ("00000001","00041306","8007010B","C0000135","E0434352"):
            for milestone in ("unknown","entry","rendered","save-requested","exception","receipt"):
                with self.subTest(code=code,checkpoint=milestone):
                    detail=dict(taskObserved=True,checkpoint=milestone,exitCode=code)
                    with self.assertRaises(op.GuestFailure) as report:
                        op.check_output(json.dumps(dict(failure,diagnostic=detail)).encode(),PLAN,VM)
                    self.assertEqual(report.exception.phase,"task-exit")
                    self.assertEqual(report.exception.diagnostic,detail)

    def test_g2_only_a_final_result_can_carry_a_code_and_only_zero_can_succeed(self):
        failure=dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=False)
        cases=[*EXIT_PHASES.items(),("FFFFFFFF","task-exit"),(None,"task-observe"),(None,"task-timeout"),
               ("00000000","task-receipt"),("00000000","task-progress"),("00000000","result-steps"),
               ("00000000","result-frames"),("C0000135","cleanup"),(None,"cleanup")]
        for code,stage in cases:
            detail=dict(taskObserved=False,checkpoint="unknown")
            if code is not None:
                detail["exitCode"]=code
            with self.subTest(stage=stage,code=code),self.assertRaises(op.GuestFailure) as report:
                op.check_output(json.dumps(dict(failure,phase=stage,diagnostic=detail)).encode(),PLAN,VM)
            self.assertEqual(report.exception.diagnostic,detail)
        good=example()
        detail=dict(taskObserved=True,checkpoint="receipt",exitCode="00000000")
        self.assertEqual(op.check_output(json.dumps(dict(good,diagnostic=detail)).encode(),PLAN,VM)[3],detail)
        for override in (dict(exitCode="00000001"),dict(checkpoint="invalid"),dict(checkpoint="exception"),
                         dict(checkpoint="unknown"),dict(exitCode="00041301")):
            with self.assertRaises(op.Halt):
                op.check_output(json.dumps(dict(good,diagnostic=dict(detail,**override))).encode(),PLAN,VM)

    def test_g3_new_trial_cannot_downgrade_to_a_legacy_receipt(self):
        plan=dict(PLAN,progressRequired=True)
        good=example()
        self.assertIsNone(op.check_output(json.dumps(good).encode(),PLAN,VM)[3])
        for protocol in (True,False,None,1):
            with self.assertRaises(op.Halt):
                op.check_output(json.dumps(good).encode(),dict(PLAN,progressRequired=protocol),VM)
        failure=dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=False)
        for phase in ("task-exit","task-progress","app-start","result-frames","task-timeout"):
            with self.subTest(phase=phase),self.assertRaisesRegex(op.Halt,"missing task diagnostic") as report:
                op.check_output(json.dumps(dict(failure,phase=phase)).encode(),plan,VM)
            self.assertNotIsInstance(report.exception,op.GuestFailure)
        for phase in ("task-register","task-start","cleanup"):
            with self.subTest(phase=phase),self.assertRaises(op.GuestFailure) as report:
                op.check_output(json.dumps(dict(failure,phase=phase)).encode(),plan,VM)
            self.assertIsNone(report.exception.diagnostic)
        with self.assertRaises(op.Halt) as report:
            op.check_output(json.dumps(dict(good,ok=False,phase="cleanup")).encode(),plan,VM)
        self.assertNotIsInstance(report.exception,op.GuestFailure)

    def test_g3_no_foreign_malformed_or_conflicting_progress_becomes_a_receipt(self):
        detail=dict(taskObserved=True,checkpoint="rendered",exitCode="C0000135")
        failure=dict(attempt=PLAN["token"],instance=VM,kit=PLAN["kit"],ok=False,phase="task-exit",diagnostic=detail)
        invalid=[None,[],{},dict(detail,taskObserved=1),dict(detail,checkpoint=[]),
                 dict(detail,checkpoint="rendered\n"),dict(detail,checkpoint="ERSVF"),
                 dict(detail,stderr="private"),dict(taskObserved=False,checkpoint="entry")]
        invalid.extend(dict(detail,exitCode=code) for code in (
            0,False,None,[],"","0000001","100000000","00000000","80070002","00445001",
            "C0000135\n","c0000135","０0000001","+0000001","0x000001","8007000Z"))
        for patch_ in ([dict(diagnostic=d) for d in invalid]+[
            dict(instance="other"),dict(attempt="other"),dict(kit="other"),dict(phase="task-register"),
            dict(phase="task-timeout"),dict(phase="app-start"),dict(phase="result"),dict(phase="done"),
            dict(phase="cleanup",session=1,steps={},frames=[]) ]):
            with self.subTest(patch=patch_),self.assertRaises(op.Halt) as report:
                op.check_output(json.dumps(dict(failure,**patch_)).encode(),PLAN,VM)
            self.assertNotIsInstance(report.exception,op.GuestFailure)
        duplicate=json.dumps(failure).replace('"exitCode":', '"exitCode": "00000001", "exitCode":')
        with self.assertRaises(op.Halt) as report:
            op.check_output(duplicate.encode(),PLAN,VM)
        self.assertNotIsInstance(report.exception,op.GuestFailure)

    def test_g4_single_use_receipt_preserves_the_result_without_a_second_write(self):
        t=self.trial
        t.row=MagicMock(return_value=dict(v=dict(S=json.dumps(dict(vm=VM)))))
        detail=dict(taskObserved=True,checkpoint="save-requested",exitCode="E0434352")
        failure=dict(attempt=t.t,instance=VM,kit=t.p["kit"],ok=False,phase="task-exit",diagnostic=detail)
        def receive(payload):
            raw=json.dumps(payload).encode()
            t.objects=MagicMock(return_value={"result.json":len(raw)})
            t.s3.get_object.return_value={"Body":BytesIO(raw)}
            return t.retrieve()
        for _ in range(2):
            with self.assertRaisesRegex(op.GuestFailure,"0xE0434352"):
                receive(failure)
        original=(t.f/"failure.json").read_bytes()
        self.assertEqual(json.loads(original)["diagnostic"],detail)
        with self.assertRaisesRegex(op.Halt,"receipt changed"):
            receive(dict(failure,diagnostic=dict(detail,checkpoint="entry")))
        self.assertEqual((t.f/"failure.json").read_bytes(),original)
        self.assertFalse((t.f/"evidence").exists())

    def test_guest_exit_codes_are_unique_and_have_matching_publication_names(self):
        folder=Path(__file__).resolve().parent
        source=(folder.parents[1]/"experiments/aws-guest/Guest.cs").read_text(encoding="utf8")
        script=(folder/"guest.ps1").read_text(encoding="ascii")
        codes=re.findall(r"\b(\w+) = (0x4450[0-9A-F]{2})\b",source)
        mapping=re.findall(r"(0x4450[0-9A-F]{2})\s+\{ '(app-[a-z-]+)' \}",script)
        self.assertEqual(len(codes),14)
        self.assertEqual(len(dict(mapping)),len(codes))
        self.assertEqual(len(mapping),len(codes))
        for name,code in codes:
            self.assertEqual(dict(mapping)[code],"app-"+re.sub(r"(?<!^)(?=[A-Z])","-",name).lower())
        phases=re.findall(r"(0x[0-9A-F]+)L?\s+\{ '((?:task|app)-[a-z-]+)' \}",script)
        self.assertEqual({f"{int(code,16):08X}":phase for code,phase in phases},EXIT_PHASES)
        names=set(re.findall(r"\$stage = '([a-z-]+)'",script)) | set(re.findall(r"\{ '((?:task|app)-[a-z-]+)' \}",script))
        self.assertEqual(names-{"done"},STAGES-{"exercise"})
        self.assertTrue(set(DIAGNOSTICS) <= names)

    def test_legacy_cleanup_may_contain_only_a_complete_checked_observation(self):
        legacy=dict(example(),ok=False,phase="cleanup")
        with self.assertRaises(op.GuestFailure):
            op.check_output(json.dumps(legacy).encode(),PLAN,VM)
        for change in (dict(frames=[]),dict(phase="app-save"),dict(path="not allowed")):
            with self.assertRaises(op.Halt) as invalid:
                op.check_output(json.dumps(dict(legacy,**change)).encode(),PLAN,VM)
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


def local_guest(kit, p, check_failures=False):
    with TemporaryDirectory() as folder, ZipFile(kit) as z:
        root=Path(folder)
        z.extractall(root)
        work=root/"images"
        work.mkdir()
        def run(cwd, code, progress):
            result=subprocess.run([str(root/"Guest.exe"),p["token"]],cwd=cwd,timeout=65,capture_output=True,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode!=code or result.stdout or result.stderr:
                raise AssertionError(f"unexpected guest result for {cwd.name}: {result.returncode}")
            if progress and (cwd/"progress.bin").read_bytes()!=(p["token"]+progress).encode("ascii"):
                raise AssertionError(f"incorrect checkpoint for {cwd.name}")
        run(work, 0, "ERSVF")
        payload=dict(example(),kit=p["kit"],attempt=p["token"],
            diagnostic=dict(taskObserved=True,checkpoint="receipt",exitCode="00000000"),
            steps=json.loads((work/"steps.json").read_text()),
            frames=[base64.b64encode((work/f"{i}.png").read_bytes()).decode() for i in range(4)])
        frames,steps,_,detail=op.check_output(json.dumps(payload).encode(),p,VM)
        print("Local WPF envelope validated",len(frames),"images",steps,detail)
        from wpf_movie import unpack_video
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from replay_media import playback
        video=base64.b64encode((work/"capture.mp4.gz").read_bytes()).decode("ascii")
        clip,movie=unpack_video(video,steps,frames)
        if playback(clip,steps["end"],frames=8)!=8 or movie["stepMs"]!=steps["invoked"]:
            raise AssertionError("Recorded application does not match the Save event")
        print("PASS G1/G3 isolated WPF video, verified all samples and timing")
        if check_failures:
            for leaf,progress in (("progress.bin",None),("0.png","ER"),("capture.mp4.gz","ERSV"),("steps.json","ERSV")):
                existing=root/("existing-"+leaf)
                existing.mkdir()
                (existing/leaf).write_bytes(b"previous trial")
                run(existing, 0x44500B, progress)
                if (existing/leaf).read_bytes()!=b"previous trial":
                    raise AssertionError("existing evidence changed")
                print("PASS collision",leaf,"unchanged, no raw output")
            blocked=root/"blocked"
            blocked.mkdir()
            (blocked/"0.png").mkdir()
            run(blocked, 0x44500C, "ER")
            if (blocked/"steps.json").exists():
                raise AssertionError("receipt without frames")
            print("PASS output denied, no raw output or receipt")


def build_local_guest():
    from package_guest import package
    with TemporaryDirectory() as folder:
        kit=Path(folder)/"fixture.zip"
        package(kit)
        local_guest(kit,dict(PLAN,kit=sha256(kit.read_bytes()).hexdigest()),check_failures=True)
    # Each WPF application requires its own STA and cannot be restarted after shutdown.
    probe=Path(__file__).resolve().with_name("guest_faults.ps1")
    faults={"start":0x445001,"target":0x445002,"bounds":0x445003,"overlay":0x445004,"isolation":0x445005,
            "missing":0x445007,"wrong":0x445007,"type":0x445007,"origin":0x445007,"duplicate":0x445007,
            "guard":0x445008,"abrupt":1}
    for fault,code in faults.items():
        with TemporaryDirectory() as folder:
            result=subprocess.run(["pwsh","-NoProfile","-NonInteractive","-STA","-File",str(probe),fault],
                                  cwd=folder,timeout=30,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode!=code or result.stdout or result.stderr or (Path(folder)/"steps.json").exists():
                raise AssertionError(f"unexpected WPF result for {fault}: {result.returncode}")
            checkpoint={0x445004:"ER",0x445005:"ER",0x445007:"ERS",0x445008:"ERSV",1:"ERS"}.get(code,"E")
            if (Path(folder)/"progress.bin").read_bytes()!=(PLAN["token"]+checkpoint).encode("ascii"):
                raise AssertionError(f"unexpected checkpoint for {fault}")
            print("PASS",fault,checkpoint,"without a success receipt or raw log")


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--fixture"]:
        p,_=op.local()
        local_guest(op.FOLDER/"fixture.zip",p)
    elif sys.argv[1:]==["--build-fixture"]:
        build_local_guest()
    else:
        unittest.main()
