"""Run the portable synthetic test on the approved Windows machine over a temporary SSH session."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re
import shlex
import subprocess
from urllib.parse import urlsplit
from uuid import UUID
from zipfile import ZipFile

from aws_pulse import SSH, control
from windows_kit_portable import DIST


# The WSL helper only stages the starter. Windows downloads, enrolls and replays independently.
RECEIVER = r'''
import hashlib, io, os, select, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

def run():
    count = int(sys.argv[1])
    start = sys.stdin.buffer.read(count)
    if len(start)!=count or hashlib.sha256(start).hexdigest()!=sys.argv[2]:
        raise ValueError("Starter transfer failed")
    code = sys.stdin.buffer.readline(80)
    ps = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    temp = subprocess.check_output([ps,"-NoProfile","-NonInteractive","-Command",
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; [IO.Path]::GetTempPath()"],
        stdin=subprocess.DEVNULL, timeout=15).decode("utf8").strip()
    base = Path(subprocess.check_output(["wslpath","-u",temp],text=True).strip()).resolve(strict=True)
    if not base.is_relative_to("/mnt/c/Users") or base.parts[-3:]!=("AppData","Local","Temp"):
        raise ValueError("Unexpected user temp")
    if shutil.disk_usage(base).free < 2*1024**3:
        raise RuntimeError("Requires 2 GiB free")
    with tempfile.TemporaryDirectory(prefix="dg-kit-remote-",dir=base) as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(start)) as package:
            package.extractall(root)
        def windows(command, data=b"", timeout=240):
            setup = r"""
            $ErrorActionPreference='Stop'
            $session=[Diagnostics.Process]::GetCurrentProcess().SessionId
            if ($session -le 0) { throw 'No interactive session' }
            $shells=@(Get-Process explorer | Where-Object SessionId -eq $session)
            if (!$shells.Count) { throw 'No desktop' }
            foreach ($shell in $shells) {
                $process=Get-CimInstance Win32_Process -Filter "ProcessId=$($shell.Id)"
                $owner=Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
                if ($owner.ReturnValue -ne 0 -or $owner.Sid -ne [Security.Principal.WindowsIdentity]::GetCurrent().User.Value) { throw 'Wrong desktop' }
            }
            $env:LOCALAPPDATA=$env:TEMP=$env:TMP=(Get-Location).Path
            $env:PATH="$env:SystemRoot\System32;$env:SystemRoot"
            """
            return subprocess.check_output([ps,"-NoProfile","-NonInteractive","-Command",
                setup+command+"; exit $LASTEXITCODE"],input=data,cwd=root,timeout=timeout)
        reply = windows(r"[Console]::ReadLine() | & .\Start-Demiglace.exe --pair-only",code)
        device = next(line for line in reply.splitlines() if line.startswith(b"Paired "))
        print(device.decode("ascii"),flush=True)
        print(windows(r"& .\Demiglace\WindowsKit\python\python.exe -B -X utf8 .\Demiglace\WindowsKit\runner\kit_start.py check").decode("ascii"),flush=True)
        print("READY",flush=True)
        if not select.select([sys.stdin],[],[],100)[0]:
            raise TimeoutError("Controller timeout")
        action = sys.stdin.buffer.readline(12)
        if action==b"RUN\n":
            replay = windows(r"& .\Demiglace\WindowsKit\Run.exe",timeout=450)
            for line in replay.splitlines():
                if line.startswith(b"PASS Windows Kit "):
                    print(line.decode("ascii"),flush=True)
        elif not action:
            print("DISCONNECTED",flush=True)
        elif action!=b"STOP\n":
            raise RuntimeError("Unexpected controller command")
    if root.exists():
        raise RuntimeError("Remote cleanup failed")
    print("REMOVED",flush=True)
run()
'''


def receipts(output):
    rows = output.decode("ascii").splitlines()
    if not rows or rows[-1]!="REMOVED":
        raise ValueError("Missing remote cleanup receipt")
    records = {}
    for line in rows[:-1]:
        match = re.fullmatch(r"PASS Windows Kit ([0-9a-f-]{36}) ([0-9a-f]{64})",line)
        if not match or str(UUID(match[1]))!=match[1] or match[1] in records:
            raise ValueError("Invalid or duplicate replay receipt")
        records[match[1]]=match[2]
    if not records:
        raise ValueError("Missing replay receipt")
    return records


@contextmanager
def remote_install(server, cert, api, project, folder, *, local=False, disconnect=False):
    if not local and not control:
        raise RuntimeError("Dedicated SSH control socket required")
    url = urlsplit(server)
    if url.scheme!="https" or url.hostname!="127.0.0.1" or not url.port:
        raise ValueError("Local trial server only")
    starter = folder/"Start-Demiglace.zip"
    data = starter.read_bytes()
    from io import BytesIO
    with ZipFile(BytesIO(data)) as archive:
        if (sorted(archive.namelist())!=["Start-Demiglace.exe","port.txt","server.pem"]
                or archive.read("Start-Demiglace.exe")!=(DIST.parent/"Start-Demiglace.exe").read_bytes()
                or archive.read("server.pem").splitlines()!=cert.read_bytes().splitlines()
                or archive.read("port.txt")!=str(url.port).encode()):
            raise ValueError("Unexpected starter")
    spec = f"127.0.0.1:{url.port}:127.0.0.1:{url.port}"
    def tunnel(action):
        subprocess.run([*SSH[:SSH.index("-T")],"-p","2222","-O",action,"-R",spec,SSH[-1]],
                       check=True,timeout=10,stdin=subprocess.DEVNULL)
    if not local:
        tunnel("forward")
    try:
        args = ["python3","-I","-c",RECEIVER,str(len(data)),sha256(data).hexdigest()]
        cmd = ["wsl","-d","Ubuntu","--exec",*args] if local else [*SSH,shlex.join(args)]
        code = api(project+"/devices/code","POST")["code"]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as process:
            launched = ready = False
            try:
                process.stdin.write(data+code.encode()+b"\n")
                process.stdin.flush()
                device = None
                while line := process.stdout.readline():
                    if line.startswith(b"Paired "):
                        device=str(UUID(line.split()[1].decode()))
                    if line.strip()==b"READY":
                        break
                    print(line.decode("ascii").strip(),flush=True)
                else:
                    raise RuntimeError("Remote enrollment failed")
                if not device:
                    raise RuntimeError("No device confirmation")
                ready = True
                def launch():
                    nonlocal launched
                    launched = True
                    output,_ = process.communicate(b"RUN\n",timeout=490)
                    print(output.decode("ascii"),flush=True)
                    if process.returncode or not output.endswith(b"REMOVED\n"):
                        raise RuntimeError("Remote replay or cleanup failed")
                    return receipts(output)
                yield dict(device=device), launch
            finally:
                if not launched and ready:
                    output,_=process.communicate(None if disconnect else b"STOP\n",timeout=120)
                    expected = b"DISCONNECTED\nREMOVED\n" if disconnect else b"REMOVED\n"
                    if process.returncode or output!=expected:
                        raise RuntimeError("Remote cleanup not confirmed")
                    print("PASS removed after", "controller EOF" if disconnect else "stop",flush=True)
    finally:
        if not local:
            tunnel("cancel")
