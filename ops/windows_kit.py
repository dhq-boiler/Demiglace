"""Build an offline, local x64 replay kit from the test controller's runtimes."""
from hashlib import file_digest, sha256
from importlib.metadata import distribution
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile
import os
import subprocess
import sys

from aws_session_bundle import BASE, payload


def runtime_files():
    py = Path(sys.base_prefix)
    if sys.version_info[:2] != (3, 11) or sys.maxsize <= 2**32:
        raise RuntimeError("Requires 64-bit CPython 3.11")
    for name in ("python.exe", "python3.dll", "python311.dll", "LICENSE.txt",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        yield "python/"+name, py/name
    for path in (py/"DLLs").iterdir():
        if path.suffix in (".dll", ".pyd") and not path.name.startswith(("_test", "_tk", "tk", "tcl")):
            yield "python/DLLs/"+path.name, path
    for path in (py/"Lib").rglob("*.py"):
        rel = path.relative_to(py/"Lib")
        if rel.parts[0] in {"site-packages", "test", "idlelib", "tkinter", "venv", "ensurepip",
                             "sitecustomize.py", "usercustomize.py"}:
            continue
        yield "python/Lib/"+rel.as_posix(), path
    pillow = distribution("Pillow")
    for item in pillow.files:
        if item.parts[0] == "PIL" and item.suffix in (".py", ".pyd", ".dll"):
            yield "python/"+item.as_posix(), Path(pillow.locate_file(item))
        elif item.name == "LICENSE":
            yield "python/PIL/LICENSE", Path(pillow.locate_file(item))

    media = Path(which("ffmpeg.exe")).resolve().parent
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        yield "media/"+name, media/name
    yield "media/LICENSE.txt", media.parent/"LICENSE.txt"

    net = Path(which("dotnet.exe")).resolve().parent
    for name in ("dotnet.exe", "LICENSE.txt", "ThirdPartyNotices.txt"):
        yield "dotnet/"+name, net/name
    for name in ("host/fxr", "shared/Microsoft.WindowsDesktop.App", "shared/Microsoft.NETCore.App",
                 "shared/Microsoft.AspNetCore.App"):
        root = net/name/("11.0.1" if name == "host/fxr" else "10.0.16")
        if not root.is_dir():
            raise FileNotFoundError(root)
        for path in root.rglob("*"):
            if path.is_file() and path.suffix in (".dll", ".json", ".exe", ".dat"):
                yield "dotnet/"+path.relative_to(net).as_posix(), path


def build(target, *, session_lab=False):
    files = payload()
    if session_lab:
        files["ops/aws_session_portable.ps1"] = Path(__file__).parent/"session-kit"/"portable.ps1"
    else:
        for name in ("aws_session_test.py", "replay_media.py", "aws_session_task.ps1", "aws_session_guard_test.ps1"):
            del files["ops/"+name]
    files["python/python311._pth"] = b".\nDLLs\nLib\n..\\ops\n"
    files["ops/smoke.py"] = Path(__file__).with_name("windows_kit_smoke.py").read_bytes()
    manifest = []
    with ZipFile(target, "x", ZIP_DEFLATED, compresslevel=1) as out:
        for name, path in runtime_files():
            if path.is_symlink() or name in files:
                raise ValueError(name)
            files[name] = path
        for name, source in sorted(files.items()):
            data = source if isinstance(source, bytes) else source.read_bytes()
            manifest.append(f"{sha256(data).hexdigest()}  {name}\n")
            out.writestr(name, data)
        out.writestr("SHA256SUMS", "".join(manifest))
    with target.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def verify(archive, digest):
    system = Path(os.environ["SystemRoot"])/"System32"
    shell = system/"WindowsPowerShell/v1.0/powershell.exe"
    with TemporaryDirectory(dir=archive.parent, prefix="empty desktop ") as temp:
        env = dict(os.environ, PATH=os.pathsep.join(map(str, (system, system.parent, shell.parent))),
                   TEMP=temp, TMP=temp)
        env["PSModulePath"] = str(shell.parent/"Modules")

        def run(package, expected):
            return subprocess.run([shell, "-NoProfile", "-NonInteractive", "-File",
                Path(__file__).with_suffix(".ps1"), package, expected, "-Smoke"],
                cwd=temp, env=env, timeout=150, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        def refused(package, expected, reason):
            result = run(package, expected)
            if not result.returncode or reason not in result.stdout or list(Path(temp).glob("dg-kit-*")):
                raise RuntimeError(result.stdout)
            print("PASS refused and removed:", reason.decode(), flush=True)

        refused(archive, "0"*64, b"Archive digest mismatch")
        for name, reason in (("missing", b"Incomplete package"), ("changed", b"Unexpected or corrupt file")):
            damaged = Path(temp)/(name+".zip")
            with ZipFile(damaged, "x") as out:
                out.writestr("SHA256SUMS", "0"*64+"  media/ffprobe.exe\n")
                if name == "changed":
                    out.writestr("media/ffprobe.exe", b"invalid")
            refused(damaged, sha256(damaged.read_bytes()).hexdigest(), reason)

        result = run(archive, digest)
        print(result.stdout.decode("mbcs", errors="replace"))
        result.check_returncode()
        if b"PASS packaged MP4" not in result.stdout or list(Path(temp).glob("dg-kit-*")):
            raise RuntimeError("Smoke or cleanup failed")


if __name__ == "__main__":
    folder = BASE/"artifacts"
    folder.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        archive = Path(temp)/"tools.zip"
        digest = build(archive)
        print("Built", archive.stat().st_size, digest, flush=True)
        verify(archive, digest)
        target = folder/f"windows-kit-{digest[:12]}.zip"
        archive.replace(target)
        print(target)
