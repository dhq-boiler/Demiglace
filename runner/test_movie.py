import base64
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import zlib

import movie
from visual_studio import Lease


class MovieTests(unittest.TestCase):
    def test_locked_session_skips_window_access(self):
        with patch("movie.win.input_unlocked",return_value=False),patch("win32gui.GetWindowRect") as bounds:
            movie.capture(None,0,0)
            bounds.assert_not_called()

    def test_title_is_removed_before_staging(self):
        frame=bytearray(b"X"*(360*180*4))
        self.assertTrue(movie.mask(frame))
        self.assertFalse(any(frame[:360*32*4]))
        self.assertEqual(frame[360*32*4],88)
        self.assertFalse(movie.mask(bytearray(360*180*4)))

    def record(self,completed,end):
        with tempfile.TemporaryDirectory() as folder:
            r=movie.Recorder.__new__(movie.Recorder)
            r.folder=Path(folder)
            r.process=None
            r.step=1250
            pixels=bytearray(b"X"*(360*180*4))
            movie.mask(pixels)
            for stamp in range(1000,2000,125):
                (r.folder/f"{stamp}.frame").write_bytes(movie.win.protect(zlib.compress(pixels)))
            with patch.object(movie,"now",return_value=end):
                return r.finish(completed)

    def test_complete_capture_and_relative_step_time(self):
        result=self.record(True,2000)
        self.assertIsNone(result["reason"])
        self.assertEqual(result["durationMs"],1000)
        self.assertEqual(result["stepMs"],250)
        self.assertIn(b"ftyp",base64.b64decode(result["data"]))

    def test_stall_or_cancellation_preserves_video(self):
        for completed,reason in [(True,"gap"),(False,"interrupted")]:
            result=self.record(completed,5000)
            self.assertEqual(result["reason"],reason)
            self.assertTrue(result["data"])

    def test_encoder_error_is_separate_from_debug_result(self):
        with patch.object(movie,"encode",side_effect=OSError()):
            self.assertEqual(self.record(True,2000),dict(reason="encode"))

    def test_lost_upload_response_does_not_resend_video(self):
        lease=Lease(None,None)
        with patch.object(lease,"send",side_effect=[OSError(),{"run":{"events":[
                {"action":"claim"},{"action":"recording"}]}}]) as send:
            lease.upload({"data":"video"})
            self.assertEqual([c.args[0] for c in send.call_args_list],["recording","status"])
            self.assertEqual(lease.sequence,1)


if __name__=="__main__":
    unittest.main()
