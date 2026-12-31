"""Windows Kit trial storage. Only reclaim our own inactive, unchanged workspaces."""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import msvcrt
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from uuid import uuid4

_create = c.WinDLL("kernel32", use_last_error=True).CreateFileW
_create.argtypes = [w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE]
_create.restype = w.HANDLE
_free = c.WinDLL("kernel32", use_last_error=True).GetDiskFreeSpaceExW
_free.argtypes = [w.LPCWSTR, c.POINTER(c.c_ulonglong), c.POINTER(c.c_ulonglong), c.POINTER(c.c_ulonglong)]
_free.restype = w.BOOL


def available_bytes(path):
    # Total free space can exceed the caller's quota.
    available = c.c_ulonglong()
    if not _free(str(path), c.byref(available), None, None):
        raise c.WinError(c.get_last_error())
    return available.value


def _plain(path, directory):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Unsafe Windows Kit workspace")
    return info


def trial_base():
    profile = Path(os.environ["LOCALAPPDATA"]).resolve(strict=True)
    base = profile
    for part in ("Demiglace", "Trials"):
        base = base/part
        base.mkdir(exist_ok=True)
        _plain(base, True)
    if base.resolve(strict=True) != profile/"Demiglace/Trials":
        raise ValueError("Unexpected Windows Kit location")
    return base


def _exclusive(path, new):
    # PID reuse cannot prove that a recording process has exited.
    handle = _create(str(path), 0xC0000000, 0, None, 1 if new else 3, 0x00200000, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except BaseException:
        c.windll.kernel32.CloseHandle(w.HANDLE(handle))
        raise
    return os.fdopen(fd, "r+b")


def _identity(root):
    info = _plain(root, True)
    if not info.st_ino or root.resolve(strict=True) != root:
        raise ValueError("Unexpected Windows Kit directory")
    return f"Demiglace/trial/v1 {root.name} {info.st_dev} {info.st_ino} {info.st_ctime_ns}\n".encode()


def _remove(root, lock):
    lock.seek(0)
    identity = _identity(root)
    if lock.read(257) != identity:
        raise ValueError("Windows Kit directory changed")
    def failed(error):
        raise error
    for folder, dirs, files in os.walk(root, onerror=failed):
        for name in dirs:
            _plain(Path(folder)/name, True)
        for name in files:
            _plain(Path(folder)/name, False)
    if _identity(root) != identity:
        raise ValueError("Windows Kit directory replaced")
    shutil.rmtree(root)


def recover():
    base = trial_base()
    recovered = 0
    for marker in base.glob("*.lease"):
        if not re.fullmatch(r"[0-9a-f]{32}\.lease",marker.name):
            continue
        try:
            _plain(marker, False)
            with _exclusive(marker, False) as lock:
                root = base/marker.stem
                try:
                    root.lstat()
                except FileNotFoundError:
                    # A crash between removal of the directory and its lease leaves only the marker.
                    if not re.fullmatch(rb"Demiglace/trial/v1 " + marker.stem.encode() + rb" \d+ \d+ \d+\n",
                                        lock.read(257)):
                        continue
                else:
                    _remove(root, lock)
            marker.unlink(missing_ok=True)
            recovered += 1
        except (OSError, ValueError) as error:
            if getattr(error, "winerror", None) not in (2, 3, 32):
                print("Windows Kit: 回収保留",marker.stem,type(error).__name__,flush=True)
    if recovered:
        print("Windows Kit: 残置回収", recovered,flush=True)
    return recovered


class CleanupPending(RuntimeError):
    pass


def report_failure(trial, stage, error):
    # Exception messages can include paths, endpoints or server responses.
    code = getattr(error, "winerror", None)
    suffix = f" winerror={code}" if type(code) is int else ""
    if sys.stderr is not None:
        try:
            print(f"Windows Kit: trial={trial} stage={stage} {type(error).__name__}{suffix}",
                  file=sys.stderr, flush=True)
        except (OSError, ValueError):
            pass


@contextmanager
def workspace(attempt=None):
    base = trial_base()
    root = base/(attempt or uuid4()).hex
    marker = root.with_suffix(".lease")
    created = _exclusive(marker, True)
    pending = False
    try:
        with created as lock:
            root.mkdir()
            lock.write(_identity(root))
            lock.flush()
            os.fsync(lock.fileno())
            try:
                yield root, lock
            except CleanupPending as error:
                # A process may still be writing. Leave recovery to the next locked startup.
                pending = True
                report_failure(root.name, "process-exit", error.__cause__ or error)
                raise
            finally:
                if not pending:
                    try:
                        _remove(root, lock)
                    except (OSError, ValueError) as error:
                        report_failure(root.name, "remove", error)
                        raise
    finally:
        if not pending and not root.exists():
            try:
                marker.unlink(missing_ok=True)
            except OSError as error:
                report_failure(root.name, "marker", error)
                raise


def locked_process(lock, args, **options):
    # A child may outlive the runner. Keep the exclusive lease until its last handle closes.
    handle = msvcrt.get_osfhandle(lock.fileno())
    startup = subprocess.STARTUPINFO(lpAttributeList={"handle_list":[handle]})
    os.set_handle_inheritable(handle, True)
    try:
        return subprocess.Popen(args, startupinfo=startup, close_fds=True, **options)
    finally:
        os.set_handle_inheritable(handle, False)


def run_child(lock, args, *, timeout, input=None, **options):
    if input is not None:
        options["stdin"] = subprocess.PIPE
    with locked_process(lock, args, **options) as process:
        try:
            stdout, _ = process.communicate(input=input, timeout=timeout)
        except BaseException:
            process.kill()
            process.wait()
            raise
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode,args)
        return stdout
