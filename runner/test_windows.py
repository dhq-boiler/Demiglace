import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import windows_probe as win


class LocalChecks(unittest.TestCase):
    def test_private_key_round_trip(self):
        data=b"test\0key"
        encrypted=win.protect(data)
        self.assertNotIn(data,encrypted)
        self.assertEqual(win.protect(encrypted,True),data)

    def test_busy_session_stops_before_checks(self):
        handle=win.kernel.CreateMutexW(None,False,r"Local\Demiglace.Desktop")
        self.assertTrue(handle)
        try:
            self.assertEqual(win.inspect("kudaki"),[])
        finally:
            win.kernel.CloseHandle(handle)

    def test_unavailable_desktop_fails_closed(self):
        with patch.object(win.user,"OpenInputDesktop",return_value=0):
            self.assertFalse(win.desktop())
            self.assertIn("入力デスクトップを開けません",win.desktop_problem())

    def test_desktop_info_failure_is_distinct_from_foreground_failure(self):
        with patch.object(win.user,"OpenInputDesktop",return_value=123), \
             patch.object(win.user,"CloseDesktop") as close, \
             patch.object(win.user,"GetUserObjectInformationW",return_value=0):
            self.assertIn("デスクトップ名を取得できません",win.desktop_problem())
            close.assert_called_once_with(123)

    def test_session_and_desktop_reasons_do_not_infer_lock(self):
        def alternate(handle,kind,name,size,written):
            name.value="Other"
            return True
        with patch.object(win.user,"OpenInputDesktop",return_value=123), \
             patch.object(win.user,"CloseDesktop"), \
             patch.object(win.user,"GetUserObjectInformationW",side_effect=alternate) as info, \
             patch.object(win.kernel,"ProcessIdToSessionId",return_value=False) as session, \
             patch.object(win.user,"GetForegroundWindow") as foreground:
            self.assertIn("入力先",win.desktop_problem())
            session.assert_not_called()
            info.side_effect=self.default_desktop
            self.assertIn("セッション番号",win.desktop_problem())
            session.return_value=True
            self.assertIn("Session 0",win.desktop_problem())
            foreground.assert_not_called()

    def test_capture_does_not_require_foreground_on_isolated_desktop(self):
        with patch.object(win.user,"GetForegroundWindow",return_value=0), \
             patch.object(win.user,"OpenInputDesktop",return_value=123), \
             patch.object(win.user,"CloseDesktop"), \
             patch.object(win.user,"GetUserObjectInformationW",side_effect=self.default_desktop):
            self.assertTrue(win.input_unlocked())
            self.assertIn("前面ウィンドウ",win.desktop_problem())
            self.assertFalse(win.desktop())

    @staticmethod
    def default_desktop(handle,kind,name,size,written):
        name.value="Default"
        return True

    def test_mcp_cached_list_without_connection_is_insufficient(self):
        tools=[{"name":x} for x in ["ui_capture_window","ui_find_elements","get_status","debug_start"]]
        with patch.object(win.sp,"run") as run:
            run.return_value.stdout=json.dumps(dict(id=2,result=dict(tools=tools)))
            self.assertFalse(win.mcp())
            run.return_value.stdout+="\n"+json.dumps(dict(id=3,result=dict(content=[{"text":"ok"}])))
            self.assertTrue(win.mcp())

    def test_mismatched_fixture_and_source_not_staged(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            sample=root/"sample"
            sample.write_bytes(b"data")
            checks=[]
            with patch.object(win.sp,"check_output",return_value="a"*40):
                win.stage(root,dict(buildHash="b"*40,fixtureHash=hashlib.sha256(b"other").hexdigest()),
                          root,sample,checks)
            self.assertEqual(checks,["workspace"])
            self.assertFalse(any((root/"data").iterdir()))
            self.assertFalse(any((root/"source").iterdir()))


if __name__=="__main__":
    unittest.main()
