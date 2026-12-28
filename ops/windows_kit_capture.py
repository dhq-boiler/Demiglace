"""Lifetime of one Windows Kit recording, including the fixture and encoder."""
import ctypes as c
from ctypes import wintypes as w
import subprocess
import time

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
_kernel.CloseHandle.argtypes = [w.HANDLE]


def _checked(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


def _active(job):
    info = _Accounting()
    _checked(_kernel.QueryInformationJobObject(job, 1, c.byref(info), c.sizeof(info), None))
    return info.active


def _drain(job):
    # Waiting on the Python process alone says nothing about the lifetime of its children.
    try:
        if not _active(job):
            return
        _checked(_kernel.TerminateJobObject(job, 1))
        deadline = time.monotonic()+5
        while _active(job):
            if time.monotonic() >= deadline:
                raise TimeoutError()
            time.sleep(.02)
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
        with locked_process(lock, args, env=env, cwd=cwd, stdin=subprocess.PIPE) as process:
            try:
                _checked(_kernel.AssignProcessToJobObject(job, int(process._handle)))
                check_playback(stop)
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired("Windows Kit", timeout)
                process.stdin.write(b"1")
                process.stdin.close()
                while process.poll() is None:
                    remaining = deadline-time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired("Windows Kit", timeout)
                    if stop.wait(min(.1, remaining)):
                        raise PlaybackStopped()
                check_playback(stop)
                if process.returncode:
                    raise subprocess.CalledProcessError(process.returncode, "Windows Kit")
                if _active(job):
                    raise RuntimeError("録画処理の終了後に子プロセスが残っています。")
            finally:
                try:
                    _drain(job)
                finally:
                    # Assignment can fail before the gate is opened.
                    if process.poll() is None:
                        process.kill()
    finally:
        _kernel.CloseHandle(job)
