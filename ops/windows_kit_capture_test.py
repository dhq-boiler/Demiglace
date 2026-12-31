"""No desktop, user input or capture. Real Windows child and grandchild processes."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import windows_kit_capture as capture
from windows_kit_workspace import CleanupPending, recover, trial_base, workspace


class Playback(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.folder)))
        self.stop = threading.Event()
        self.attempt = uuid4()
        self.marker = self.folder/"started"

    def play(self, script, timeout=8):
        with workspace(self.attempt) as (root, lock):
            capture.run_capture(lock, sys.executable, script, self.attempt, cwd=root,
                                env=dict(os.environ), stop=self.stop, timeout=timeout)

    def tree(self, wait=True):
        grandchild = f"""import time
with open("busy", "xb"), open({str(self.marker)!r}, "xb"):
    time.sleep(12)
"""
        return f"""import pathlib, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", {grandchild!r}])
while not pathlib.Path({str(self.marker)!r}).exists():
    time.sleep(.01)
if {wait!r}:
    child.wait()
"""

    def assert_stopped(self):
        self.marker.unlink()
        self.assertEqual(list(trial_base().iterdir()), [])

    def test_only_this_attempt_is_stopped_and_workspace_is_reusable(self):
        with ThreadPoolExecutor(1) as executor:
            task = executor.submit(self.play, self.tree())
            deadline = time.monotonic()+5
            while not self.marker.exists() and not task.done() and time.monotonic() < deadline:
                time.sleep(.02)
            self.stop.set()
            with self.assertRaises(capture.PlaybackStopped):
                task.result(timeout=3)
        self.assert_stopped()
        self.stop.clear()
        self.play(f"import sys; open({str(self.marker)!r}, 'x').write(sys.argv[1])")
        self.assertEqual(self.marker.read_text(), str(self.attempt))
        self.assert_stopped()

    def test_timeout_includes_descendants(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.play(self.tree(), timeout=2)
        self.assert_stopped()

    def test_successful_parent_cannot_abandon_a_child(self):
        with self.assertRaisesRegex(RuntimeError, "子プロセス"):
            self.play(self.tree(wait=False))
        self.assert_stopped()

    def test_runner_exit_closes_job_and_next_startup_recovers_only_after_exit(self):
        program = f"""import os, sys, threading
from windows_kit_capture import run_capture
from windows_kit_workspace import workspace
with workspace() as (root, lock):
    run_capture(lock, sys.executable, {self.tree()!r}, root.name,
                cwd=root, env=dict(os.environ), stop=threading.Event(), timeout=10)
"""
        with subprocess.Popen([sys.executable,"-B","-c",program],cwd=Path(__file__).parent) as parent:
            try:
                deadline = time.monotonic()+5
                while not self.marker.exists() and time.monotonic() < deadline:
                    self.assertIsNone(parent.poll())
                    time.sleep(.02)
                self.assertTrue(self.marker.exists())
                self.assertEqual(recover(), 0)
            finally:
                parent.kill()
                parent.wait(timeout=5)
        deadline = time.monotonic()+3
        while not recover():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.05)
        self.assert_stopped()

    def test_assignment_failure_never_opens_the_recording_gate(self):
        with patch.object(capture._kernel, "AssignProcessToJobObject", return_value=False):
            with self.assertRaises(OSError):
                self.play(f"open({str(self.marker)!r},'x')")
        self.assertFalse(self.marker.exists())
        self.assertEqual(list(trial_base().iterdir()), [])

    def test_cancel_before_launch_or_after_assignment_never_runs_script(self):
        self.stop.set()
        with patch.object(capture, "locked_process") as launch, self.assertRaises(capture.PlaybackStopped):
            self.play("pass")
        launch.assert_not_called()
        self.stop.clear()
        assign = capture._kernel.AssignProcessToJobObject
        def cancel(*args):
            self.stop.set()
            return assign(*args)
        with (patch.object(capture._kernel, "AssignProcessToJobObject", side_effect=cancel),
              self.assertRaises(capture.PlaybackStopped)):
            self.play(f"open({str(self.marker)!r},'x')")
        self.assertFalse(self.marker.exists())
        self.assertEqual(list(trial_base().iterdir()), [])

    def test_uncertain_cleanup_keeps_workspace_for_locked_recovery(self):
        with patch.object(capture,"_active",side_effect=OSError()), self.assertRaises(CleanupPending):
            self.play("pass")
        self.assertTrue((trial_base()/self.attempt.hex).is_dir())
        self.assertTrue((trial_base()/(self.attempt.hex+".lease")).is_file())
        self.assertEqual(recover(), 1)
        self.assertEqual(list(trial_base().iterdir()), [])


if __name__ == "__main__":
    unittest.main()
