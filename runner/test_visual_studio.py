from pathlib import Path
import unittest
import tempfile
import hashlib
import time
from investigation import investigate
from unittest.mock import Mock,patch
from visual_studio import Lease,Studio,trace,SAVE,stage,ORIGINAL,FIXED,RECURRENCE


class SafetyTests(unittest.TestCase):
    def test_heartbeat_cancels_investigation_before_cleanup_without_report(self):
        actions=[]
        client=Mock()
        client.sign.side_effect=lambda *args,command:command
        def respond(route,command):
            action=command["action"]
            actions.append(action)
            if action=="heartbeat":
                return dict(state="stopping" if "investigating" in actions else "active")
            if action=="status":
                return dict(state="stopping",run=dict(phase="investigating",events=[{},{}]))
            return dict(state="cancelled" if action=="released" else "active")
        client.send.side_effect=respond
        lease=Lease(client,{})
        def pending(agent,trace,timeout,*,stop,until):
            self.assertTrue(stop.wait(12))
            return dict(status="reported")
        lease.thread.start()
        try:
            with patch("investigation.analyze",side_effect=pending) as model, \
                 self.assertRaisesRegex(RuntimeError,"取消"):
                investigate(lease,{}, {},time.time()+40)
            model.assert_called_once()
        finally:
            result=lease.finish(True)
        self.assertEqual(result["state"],"cancelled")
        self.assertEqual(actions,["heartbeat","investigating","heartbeat","status","stopped","released"])

    def setUp(self):
        self.studio=Studio(Path("Fixture.slnx"))
        self.studio.process=Mock()
        self.studio.targets=lambda:[self.studio.process]
        self.studio.info={"DesktopName":"test"}
        self.studio.window=123
        self.studio.check=Mock()
        self.element=dict(automationId="SaveFixture",name="保存",isEnabled=True,controlType="ControlType.Button")
        self.result=dict(count=1,timedOut=False,elements=[self.element])
        self.studio.call=Mock(side_effect=[True,self.result])

    def test_staged_program_is_the_requested_build_only(self):
        for build in [ORIGINAL,FIXED,RECURRENCE]:
            with tempfile.TemporaryDirectory() as folder:
                staged=stage(Path(folder),build)
                program=staged.parent/"Fixture/Program.cs"
                self.assertEqual(hashlib.sha256(program.read_bytes()).hexdigest(),build)
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):
                stage(Path(folder),"0"*64)
            self.assertFalse(list(Path(folder).iterdir()))

    def test_normal_save_requires_a_unique_success_control(self):
        with self.assertRaises(RuntimeError):
            Studio.validate(self.result,"保存済み")
        self.element["name"]="保存済み"
        Studio.validate(self.result,"保存済み")
        with self.assertRaises(RuntimeError):
            Studio.validate(dict(self.result,count=2),"保存済み")

    def test_debugger_stop_without_unhandled_exit_is_inconclusive(self):
        self.studio.process.pid=123
        self.studio.call=Mock(side_effect=[None,{"mode":"Design"}])
        self.studio.wait=Mock()
        with patch("visual_studio.win.desktop_problem",return_value=None), \
             patch("win32api.OpenProcess",return_value=Mock()) as opened, \
             patch("win32process.GetExitCodeProcess",return_value=0),patch("visual_studio.time.sleep"):
            with self.assertRaisesRegex(RuntimeError,"終了コード"):
                self.studio.continue_unhandled(Mock())
            opened.return_value.Close.assert_called_once()

    def test_never_continue_an_unrelated_second_break(self):
        self.studio.process.pid=123
        self.studio.call=Mock(side_effect=[None,{"mode":"Break"},{"frames":[{"functionName":"Unrelated"}]}])
        with patch("visual_studio.win.desktop_problem",return_value=None), \
             patch("win32api.OpenProcess",return_value=Mock()),patch("visual_studio.time.sleep"), \
             self.assertRaisesRegex(RuntimeError,"別の停止位置"):
            self.studio.continue_unhandled(Mock())
        self.assertEqual([c.args[0] for c in self.studio.call.call_args_list],
                         ["debug_continue","debug_get_mode","debug_get_callstack"])

    def test_lost_desktop_blocks_debug_continue_and_releases_handle(self):
        self.studio.process.pid=123
        with patch("visual_studio.win.desktop_problem",return_value="入力先が変わりました"), \
             patch("win32api.OpenProcess",return_value=Mock()) as opened, \
             self.assertRaisesRegex(RuntimeError,"入力先"):
            self.studio.continue_unhandled(Mock())
        self.studio.call.assert_not_called()
        opened.return_value.Close.assert_called_once()

    def test_ambiguous_or_disabled_button(self):
        for event in (dict(self.result,count=2),dict(self.result,timedOut=True),
                      dict(self.result,elements=[dict(self.element,isEnabled=False)])):
            with self.assertRaises(RuntimeError):
                Studio.validate(event)

    def test_exclusive_file_lock_prevents_build_without_modifying_output(self):
        import win32file
        import win32con
        with tempfile.TemporaryDirectory() as root, patch("visual_studio.win.desktop_problem",return_value=None):
            studio=Studio(Path(root)/"Fixture.slnx")
            studio.call=Mock()
            path=Path(root)/"Fixture/bin/Debug/net10.0-windows/Fixture.dll"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"preserved")
            handle=win32file.CreateFile(str(path),win32con.GENERIC_READ,0,None,win32con.OPEN_EXISTING,0,None)
            try:
                with self.assertRaisesRegex(RuntimeError,"ファイルロック.*Fixture.dll.*再実行"):
                    studio.launch(Mock())
            finally:
                handle.Close()
            studio.call.assert_not_called()
            self.assertFalse(studio.started)
            self.assertEqual(path.read_bytes(),b"preserved")

    def test_build_failure_does_not_print_raw_build_log_or_retry(self):
        with tempfile.TemporaryDirectory() as root, patch("visual_studio.win.desktop_problem",return_value=None):
            studio=Studio(Path(root)/"Fixture.slnx")
            studio.call=Mock(return_value={"success":False,"message":"synthetic-secret"})
            with patch("builtins.print") as output,self.assertRaisesRegex(RuntimeError,"自動再試行なし") as failure:
                studio.launch(Mock())
            output.assert_not_called()
            self.assertNotIn("synthetic-secret",str(failure.exception))
            studio.call.assert_called_once_with("build_solution")

    def test_lock_during_build_stops_before_debug_start(self):
        self.studio.call=Mock(return_value={"success":True})
        with patch("visual_studio.win.desktop_problem",side_effect=[None,"入力先が変わりました"]),self.assertRaisesRegex(RuntimeError,"入力先"):
            self.studio.launch(Mock())
        self.studio.call.assert_called_once_with("build_solution")

    def test_lock_after_capture_stops_before_input_and_marker(self):
        recorder=Mock()
        with patch("visual_studio.win.desktop_problem",side_effect=[None,"入力先が変わりました"]),self.assertRaisesRegex(RuntimeError,"入力先"):
            self.studio.invoke(Mock(),recorder)
        recorder.mark.assert_not_called()
        self.assertEqual([c.args[0] for c in self.studio.call.call_args_list],["ui_capture_window","ui_find_elements"])

    def test_cancellation_before_input(self):
        guard=Mock(side_effect=RuntimeError("cancelled"))
        with patch("visual_studio.win.desktop_problem",return_value=None),self.assertRaisesRegex(RuntimeError,"cancelled"):
            self.studio.invoke(guard)
        guard.assert_called_once_with()
        self.assertEqual([c.args[0] for c in self.studio.call.call_args_list],["ui_capture_window","ui_find_elements"])

    def test_lock_or_window_change_stops_before_input(self):
        for unlocked in (True,False):
            self.studio.call=Mock(side_effect=[True,self.result])
            with patch("visual_studio.win.desktop_problem",return_value=None if unlocked else "入力先が変わりました"), \
                 patch("visual_studio.target_window",return_value=999),self.assertRaises(RuntimeError):
                self.studio.invoke(lambda:None)
            self.assertEqual(self.studio.call.call_count,2 if unlocked else 0)

    def test_only_fixture_frames_and_empty_flag_leave_debugger(self):
        stack={"frames":[dict(functionName=SAVE),dict(functionName="private.namespace")]}
        frame=dict(frame=dict(functionName=SAVE),locals=[
            dict(name="key",value="secret"),dict(name="title",value='""'),
            dict(name="$exception",type="System.InvalidOperationException",
                 members=[dict(name="StackTrace",value=r"C:\private\Program.cs):行 28")])])
        report=trace(stack,frame)
        self.assertEqual(report,dict(line=28,frames=[SAVE],emptyTitle=True))
        frame["locals"][1]["value"]="secret"
        with self.assertRaises(RuntimeError):
            trace(stack,frame)

    def test_foreign_process_is_never_stopped(self):
        self.studio.started=True
        self.studio.targets=lambda:[Mock()]
        self.studio.call=Mock(return_value={"mode":"Running"})
        with self.assertRaises(RuntimeError):
            self.studio.close()
        self.studio.call.assert_called_once_with("debug_get_mode")


if __name__=="__main__":
    unittest.main()
