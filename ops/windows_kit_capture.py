"""Lifetime of one Windows Kit recording, including the fixture and encoder."""
from contextlib import ExitStack
import ctypes as c
from ctypes import wintypes as w
from math import ceil
import subprocess
import time
import _winapi

from windows_kit_workspace import CleanupPending, locked_process


class PlaybackStopped(RuntimeError):
    def __init__(self):
        super().__init__("取消または実行権の確認失敗で再生を停止しました。試行履歴で回収状況を確認してください。")


def check_playback(stop):
    if stop.is_set():
        raise PlaybackStopped()


class _Limits(c.Structure):
    _fields_ = [
        ("process_time", c.c_longlong), ("job_time", c.c_longlong), ("flags", w.DWORD),
        ("minimum", c.c_size_t), ("maximum", c.c_size_t), ("active_limit", w.DWORD),
        ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD),
        ("io", c.c_ulonglong * 6), ("memory", c.c_size_t * 4),
    ]


class _Accounting(c.Structure):
    _fields_ = [
        ("times", c.c_longlong * 4), ("faults", w.DWORD), ("total", w.DWORD),
        ("active", w.DWORD), ("terminated", w.DWORD),
    ]


_kernel = c.WinDLL("kernel32", use_last_error=True)
_create = _kernel.CreateJobObjectW
_create.argtypes = [w.LPVOID, w.LPCWSTR]
_create.restype = w.HANDLE
_kernel.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD]
_kernel.QueryInformationJobObject.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPDWORD]
_kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
_kernel.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
_kernel.IsProcessInJob.argtypes = [w.HANDLE, w.HANDLE, w.LPBOOL]
_kernel.CloseHandle.argtypes = [w.HANDLE]
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_EXIT_TIMEOUT = 5


def _checked(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


def _accounting(job):
    info = _Accounting()
    _checked(_kernel.QueryInformationJobObject(job, 1, c.byref(info), c.sizeof(info), None))
    return info


def _members(job, count):
    class ProcessList(c.Structure):
        _fields_ = [("assigned", w.DWORD), ("returned", w.DWORD), ("ids", c.c_size_t * count)]

    info = ProcessList()
    _checked(_kernel.QueryInformationJobObject(job, 3, c.byref(info), c.sizeof(info), None))
    if info.assigned != count or info.returned != count:
        raise OSError("Incomplete recording process list")
    return info.ids


def _open_member(job, pid, refs):
    handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    refs.callback(_winapi.CloseHandle, handle)
    # A PID from the snapshot can already belong to an unrelated process.
    member = w.BOOL()
    _checked(_kernel.IsProcessInJob(handle, job, c.byref(member)))
    if not member.value:
        raise OSError("Recording process no longer belongs to this job")
    return handle


def _wait_exit(handle, deadline):
    remaining = max(0, ceil((deadline-time.monotonic())*1000))
    if _winapi.WaitForSingleObject(handle, remaining) != _winapi.WAIT_OBJECT_0:
        raise TimeoutError("Recording process still exiting")


def _drain(job, process):
    deadline = time.monotonic()+_EXIT_TIMEOUT
    try:
        with ExitStack() as refs:
            before = None
            children = []
            try:
                if job is not None:
                    before = _accounting(job)
                    if before.active:
                        children = [_open_member(job, pid, refs) for pid in _members(job, before.active)
                                    if pid != process.pid]
            finally:
                # Even an incomplete snapshot must stop our job and reap the recorder.
                if job is None:
                    if process.poll() is None:
                        process.kill()
                elif before is None or before.active:
                    _checked(_kernel.TerminateJobObject(job, 1))
                # A second kill can cache an exit code in Popen before the handle is signaled.
                _wait_exit(int(process._handle), deadline)
                process.poll()

            # Job accounting can reach zero before Windows releases the working directories.
            for handle in children:
                _wait_exit(handle, deadline)
            if before is not None:
                after = _accounting(job)
                if after.active or after.total != before.total:
                    raise OSError("Recording process set changed during shutdown")
    except OSError as error:
        raise CleanupPending("録画プロセスの終了を確認できません。作業領域の回収を保留しました。") from error


# The bundled interpreter must not import the recorder or spawn a child before assignment.
_GATE = "import sys\nif sys.stdin.buffer.read(1) != b'1': raise SystemExit(1)\n"


def run_capture(lock, python, code, attempt, *, cwd, env, stop, timeout):
    check_playback(stop)
    deadline = time.monotonic()+timeout
    job = _checked(_create(None, None))
    try:
        limits = _Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        _checked(_kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)))
        args = [python, "-B", "-X", "utf8", "-c", _GATE+code, str(attempt)]
        # Popen.__exit__ waits without a deadline even when shutdown cannot be confirmed.
        process = locked_process(lock, args, env=env, cwd=cwd, stdin=subprocess.PIPE)
        assigned = False
        try:
            with process.stdin:
                _checked(_kernel.AssignProcessToJobObject(job, int(process._handle)))
                assigned = True
                check_playback(stop)
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired("Windows Kit", timeout)
                process.stdin.write(b"1")
            while process.poll() is None:
                remaining = deadline-time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired("Windows Kit", timeout)
                if stop.wait(min(.1, remaining)):
                    raise PlaybackStopped()
            check_playback(stop)
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, "Windows Kit")
            if _accounting(job).active:
                raise RuntimeError("録画処理の終了後に子プロセスが残っています。")
        finally:
            _drain(job if assigned else None, process)
    finally:
        _kernel.CloseHandle(job)
