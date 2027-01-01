"""Assemble a local synthetic desktop test, then verify the extracted copy without elevation."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED
import subprocess
import sys

from aws_recorder import AGENT, SUBJECT, FILES, ROOT

BASE = ROOT.parent
SCRIPTS = ("aws_session_identity.ps1", "aws_session_task.ps1", "aws_session_test.ps1",
           "aws_session_guard_test.ps1", "aws_session_test.py", "aws_recorder.py", "replay_media.py")
BINARIES = (
    "Agent.deps.json", "Agent.dll", "Agent.exe", "Agent.runtimeconfig.json", "Recorder.dll",
    "FlaUI.Core.dll", "FlaUI.UIA3.dll", "Interop.UIAutomationClient.dll",
    "Microsoft.AspNetCore.TestHost.dll", "Microsoft.Windows.SDK.NET.dll",
    "SharpGen.Runtime.COM.dll", "SharpGen.Runtime.dll", "SixLabors.ImageSharp.dll",
    "System.Management.dll", "Vortice.Direct3D11.dll", "Vortice.DirectX.dll",
    "Vortice.DXGI.dll", "Vortice.Mathematics.dll", "WinRT.Runtime.dll",
    "runtimes/win/lib/netcoreapp2.0/System.Management.dll",
)


def payload():
    paths = [BASE/"ops"/name for name in SCRIPTS]
    paths.append(ROOT/"aws-recorder/DesktopProbe.cs")
    paths.extend(AGENT.parent/name for name in BINARIES)
    paths.extend(SUBJECT/name for name in FILES)
    content = {}
    for path in paths:
        if not path.resolve(strict=True).is_relative_to(BASE) or path.is_symlink():
            raise ValueError(path.name)
        content[path.relative_to(BASE).as_posix()] = path.read_bytes()
    return content


def assemble():
    content = payload()
    count = len(content)
    manifest = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name,data in sorted(content.items()))
    content["SHA256SUMS"] = manifest.encode("utf8")
    directory = BASE/"artifacts"
    directory.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=directory) as tmp:
        archive = Path(tmp)/"session.zip"
        with ZipFile(archive, "x", compression=ZIP_DEFLATED) as output:
            for name,data in content.items():
                output.writestr(name, data)
        staging = Path(tmp)/"verify"
        with ZipFile(archive) as source:
            if sorted(source.namelist()) != sorted(content):
                raise ValueError("Unexpected archive entries")
            source.extractall(staging)
        for name,data in content.items():
            if (staging/name).read_bytes() != data:
                raise ValueError(name)
        for script,args in [("aws_session_test.ps1",["-PreflightOnly"]), ("aws_session_guard_test.ps1",[])]:
            subprocess.run(["pwsh", "-NoProfile", "-File", staging/"ops"/script, *args],
                           cwd=staging, check=True, timeout=40)
        # Exercise packaged files only. This smoke test must never start a scheduled task.
        subprocess.run([sys.executable,"-B","-I","-X","utf8","-c",
            "import sys, pathlib, tempfile, uuid; sys.path.insert(0, str(pathlib.Path('ops').resolve())); "
            "from aws_recorder import record; "
            "tmp=tempfile.TemporaryDirectory(); "
            "record(pathlib.Path(tmp.name),35,attempt=uuid.uuid4(),variant='Original',agent=True); "
            "tmp.cleanup()"],cwd=staging,check=True,timeout=55)
        digest = sha256(archive.read_bytes()).hexdigest()
        target = directory/("session-test-"+digest[:12]+".zip")
        archive.replace(target)
        print("PASS extracted desktop replay and MP4, no Session 0 registration",count,"files",digest)
        print(target)


if __name__ == "__main__":
    assemble()
