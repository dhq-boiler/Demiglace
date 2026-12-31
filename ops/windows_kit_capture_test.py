"""No desktop, user input or capture. Real Windows child and grandchild processes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stderr
import _winapi
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import ANY, Mock, call, patch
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

    def test_busy_descendant_exits_before_the_trial_is_removed(self):
        # BUG-54: a small process can release its working directory before the race is observable.
        source = self.folder/"outside"
        source.write_bytes(b"synthetic")
        worker = f"""import os, time
from pathlib import Path
cwd = Path.cwd()
os.chdir({str(self.folder)!r})
files = [open({str(source)!r}, "rb", buffering=0) for _ in range(384)]
os.chdir(cwd)
ready = Path({str(self.marker)!r})
ready.with_suffix(".tmp").write_text(f"{{os.getppid()}} {{os.getpid()}}")
ready.with_suffix(".tmp").replace(ready)
time.sleep(12)
"""
        script = f"import subprocess,sys; subprocess.run([sys.executable,'-B','-c',{worker!r}])"
        with ThreadPoolExecutor(1) as executor, ExitStack() as stack:
            task = executor.submit(self.play, script)
            until = time.monotonic()+5
            while not self.marker.exists() and not task.done() and time.monotonic()<until:
                time.sleep(.01)
            self.assertTrue(self.marker.exists())
            handles = []
            for pid in self.marker.read_text().split():
                handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, int(pid))
                stack.callback(_winapi.CloseHandle, handle)
                handles.append(handle)
            self.assertEqual([_winapi.WaitForSingleObject(h, 0) for h in handles], [_winapi.WAIT_TIMEOUT]*2)
            self.stop.set()
            with self.assertRaises(capture.PlaybackStopped):
                task.result(timeout=6)
            self.assertEqual([_winapi.WaitForSingleObject(h, 0) for h in handles], [_winapi.WAIT_OBJECT_0]*2)
        self.assert_stopped()
        self.assertEqual(source.read_bytes(), b"synthetic")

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
        with patch.object(capture,"_accounting",side_effect=OSError()), self.assertRaises(CleanupPending):
            self.play("pass")
        self.assertTrue((trial_base()/self.attempt.hex).is_dir())
        self.assertTrue((trial_base()/(self.attempt.hex+".lease")).is_file())
        self.assertEqual(recover(), 1)
        self.assertEqual(list(trial_base().iterdir()), [])


class Shutdown(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=self.enterContext(TemporaryDirectory())))
        self.process = Mock(pid=10, _handle=110)
        self.win = self.enterContext(patch.object(capture, "_winapi", SYNCHRONIZE=_winapi.SYNCHRONIZE,
                                                  WAIT_OBJECT_0=_winapi.WAIT_OBJECT_0))
        self.win.OpenProcess.side_effect = lambda access, inherit, pid: pid+100
        self.win.WaitForSingleObject.return_value = _winapi.WAIT_OBJECT_0
        self.kernel = self.enterContext(patch.object(capture, "_kernel"))
        self.pids = [10, 11, 12]

        def snapshot(job, kind, result, size, length):
            info = result._obj
            info.assigned = self.before.active
            info.returned = len(self.pids)
            info.ids[:len(self.pids)] = self.pids
            return True

        def member(handle, job, result):
            result._obj.value = True
            return True

        self.kernel.QueryInformationJobObject.side_effect = snapshot
        self.kernel.IsProcessInJob.side_effect = member
        self.before = capture._Accounting(total=3, active=3)
        self.after = capture._Accounting(total=3, active=0)
        self.enterContext(patch.object(capture, "_accounting", side_effect=[self.before, self.after]))

    def test_all_exit_notifications_share_five_seconds_even_at_and_past_the_deadline(self):
        with patch.object(capture, "time") as clock:
            clock.monotonic.side_effect = [10, 10.25, 15, 15.25]
            capture._drain(1, self.process)
        self.assertEqual(self.win.WaitForSingleObject.call_args_list, [call(110,4750), call(111,0), call(112,0)])
        self.kernel.TerminateJobObject.assert_called_once_with(1, 1)
        self.process.kill.assert_not_called()
        self.assertEqual(self.win.CloseHandle.call_args_list, [call(112), call(111)])

    def test_unconfirmed_descendant_defers_the_entire_workspace(self):
        self.win.WaitForSingleObject.side_effect = [_winapi.WAIT_OBJECT_0, _winapi.WAIT_TIMEOUT]
        log = StringIO()
        with self.assertRaises(CleanupPending), redirect_stderr(log), workspace() as (root, _):
            (root/"keep").write_bytes(b"synthetic")
            capture._drain(1, self.process)
        self.assertIn("stage=process-exit TimeoutError", log.getvalue())
        self.assertTrue(root.with_suffix(".lease").exists())
        self.assertTrue((root/"keep").exists())
        self.assertEqual(self.win.CloseHandle.call_args_list, [call(112), call(111)])
        self.assertEqual(recover(), 1)

    def test_a_new_child_after_the_snapshot_prevents_immediate_cleanup_even_when_inactive(self):
        self.after.total += 1
        with self.assertRaises(CleanupPending):
            capture._drain(1, self.process)

    def test_an_incomplete_snapshot_cannot_confirm_cleanup(self):
        self.pids.pop()
        with self.assertRaises(CleanupPending):
            capture._drain(1, self.process)
        self.win.OpenProcess.assert_not_called()
        self.kernel.TerminateJobObject.assert_called_once_with(1, 1)
        self.win.WaitForSingleObject.assert_called_once_with(110, ANY)

    def test_a_reused_pid_is_excluded_but_our_recorder_is_still_stopped_and_reaped(self):
        self.kernel.IsProcessInJob.side_effect = None
        self.kernel.IsProcessInJob.return_value = True
        with self.assertRaises(CleanupPending):
            capture._drain(1, self.process)
        self.win.CloseHandle.assert_called_once_with(111)
        self.kernel.TerminateJobObject.assert_called_once_with(1, 1)
        self.win.WaitForSingleObject.assert_called_once_with(110, ANY)
        self.process.poll.assert_called_once_with()
        self.process.kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
