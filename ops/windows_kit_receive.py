"""WSL receiver for the single approved synthetic kit. No task or machine settings."""
import base64
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

DIGEST = "e1c317586b073c0b6169fa1571dfe3920e0bfb7cf7630ba5727ddc3cdfebbd96"
SIZE = 217638488
EXPANDED = 521106791
MIB = 1 << 20
# Capture.cs keeps the raw frames and both PNG sets until decoding finishes.
CAPTURE_BYTES = 256 * (1600 * 1000 * 4 + 7 * MIB) + 257 * 7 * MIB + (128 + 16) * MIB
# The temporary archive is removed before starting the recorder.
REPLAY_BYTES = EXPANDED + max(SIZE, CAPTURE_BYTES)
POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"


def windows(command, **kwargs):
    return subprocess.check_output([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                                    "$ErrorActionPreference='Stop'; " + command],
                                   stdin=subprocess.DEVNULL, timeout=100, **kwargs).decode("utf8").strip()


def receive(stream, target, *, check=None):
    digest = hashlib.sha256()
    with target.open("xb") as output:
        while chunk := stream.read(1024*1024):
            if check:
                check()
            if output.tell() + len(chunk) > SIZE:
                raise ValueError("Oversized kit")
            digest.update(chunk)
            output.write(chunk)
        if output.tell() != SIZE or digest.hexdigest() != DIGEST:
            raise ValueError(f"Incomplete or changed kit ({output.tell()} bytes)")


def extract(archive, root, *, check=None):
    with ZipFile(archive) as package:
        names = package.namelist()
        expected = {}
        for line in package.read("SHA256SUMS").decode("ascii").splitlines():
            digest, name = line.split("  ")
            if not re.fullmatch("[0-9a-f]{64}", digest) or name in expected:
                raise ValueError("Invalid manifest")
            expected[name] = digest
        if sorted(names) != sorted([*expected, "SHA256SUMS"]):
            raise ValueError("Unexpected contents")
        for name, digest in expected.items():
            if check:
                check()
            if not re.fullmatch(r"[A-Za-z0-9_.+-]+(/[A-Za-z0-9_.+-]+)*", name) or ".." in name.split("/"):
                raise ValueError("Invalid entry")
            path = Path(package.extract(name, root))
            with path.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                    raise ValueError("File verification failed")
    print("PASS isolated files", len(expected), flush=True)


def desktop():
    temp = windows(r"""
    $session=[Diagnostics.Process]::GetCurrentProcess().SessionId
    if ($session -le 0 -or ![Environment]::Is64BitProcess) { throw 'Desktop required' }
    $me=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $shells=@(Get-Process explorer | Where-Object SessionId -eq $session)
    if (!$shells.Count) { throw 'No desktop shell' }
    foreach ($shell in $shells) {
        $process=Get-CimInstance Win32_Process -Filter "ProcessId=$($shell.Id)"
        $owner=Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
        if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne $me) { throw 'Wrong desktop' }
    }
    [Console]::OutputEncoding=[Text.Encoding]::UTF8
    [IO.Path]::GetTempPath()
    """)
    path = Path(subprocess.check_output(["wslpath", "-u", temp], text=True).strip()).resolve(strict=True)
    if not path.is_relative_to("/mnt/c/Users") or path.parts[-3:] != ("AppData", "Local", "Temp"):
        raise ValueError("Unexpected Windows temp location")
    return path


def replay(folder):
    result = windows(r"""
    $root=(Get-Location).Path
    $env:PATH="$root\python;$root\media;$root\dotnet;$env:SystemRoot\System32;$env:SystemRoot"
    $env:DOTNET_ROOT=$env:DOTNET_ROOT_X64="$root\dotnet"
    $env:DOTNET_MULTILEVEL_LOOKUP='0'
    $env:DOTNET_STARTUP_HOOKS=$null
    $env:DOTNET_ADDITIONAL_DEPS=$null
    $env:TMP=$env:TEMP=$root
    & "$root\python\python.exe" -B -X utf8 -c "from pathlib import Path; from uuid import uuid4; from aws_recorder import record; record(Path.cwd(),35,attempt=uuid4(),variant='Original',agent=True); print('PASS packaged MP4')"
    exit $LASTEXITCODE
    """, cwd=folder)
    if "PASS packaged MP4" not in result.splitlines():
        raise RuntimeError("No recording receipt")
    print(result, flush=True)
    for name, limit in (("steps.json", 65536), ("capture.mp4", 8*1024*1024)):
        path = folder/name
        if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= limit:
            raise ValueError("Invalid recording output")
        print(name, base64.b64encode(path.read_bytes()).decode("ascii"), flush=True)


def main():
    base = desktop()
    if shutil.disk_usage(base).free < REPLAY_BYTES:
        raise RuntimeError(f"Replay requires {(REPLAY_BYTES + MIB - 1) // MIB} MiB free")
    print("PASS Windows desktop owner and space", flush=True)
    try:
        with tempfile.TemporaryDirectory(prefix="dg-inject-", dir=base) as tmp:
            folder = Path(tmp)
            archive = folder/"kit.zip"
            receive(sys.stdin.buffer, archive)
            extract(archive, folder)
            archive.unlink()
            if shutil.disk_usage(folder).free < CAPTURE_BYTES:
                raise RuntimeError("Insufficient space for recording after extraction")
            replay(folder)
    finally:
        if 'folder' in locals() and not folder.exists():
            print("PASS removed trial", flush=True)


if __name__ == "__main__":
    main()
