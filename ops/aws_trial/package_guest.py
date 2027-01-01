"""Publish and compare the two reviewed inputs in a pair of clean directories. No AWS access."""
from hashlib import sha256
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import sys

ROOT = Path(__file__).resolve().parents[2]
INPUTS = {
    'agent-poc/Fixture/Program.cs': 'cf0db4ff4db9d9c057f35d92754c98f4594c0ece91bad1f6f9b1a402a85b8296',
    'aws-guest/Guest.cs': '6434cd1b1402c4308733d652d711fe8c6f36cfb20a567d3d5e060f231027fc82',
    'aws-guest/Guest.csproj': 'd51ee44a91fd04244892a0e486005ad972c9435529bdbfa5cc31b88b2c58556a',
}


def check(ok):
    if not ok:
        raise ValueError("Unreviewed guest input or output")


def publish(folder):
    for name, digest in INPUTS.items():
        data = (ROOT / "experiments" / name).read_bytes()
        check(sha256(data).hexdigest() == digest)
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    out = folder / "out"
    run(["dotnet", "publish", "aws-guest/Guest.csproj", "-c", "Release", "-r", "win-x64",
         "--self-contained", "true", "--source", str(Path.home() / ".nuget/packages"),
         "-o", str(out), "-p:NuGetAudit=false", "-p:DebugType=None", "-p:DebugSymbols=false",
         "-p:EnableSourceLink=false", "-p:EmbedAllSources=false", "-p:UseSharedCompilation=false",
         "-p:SatelliteResourceLanguages=en", f"-p:PathMap={folder}=/synthetic"],
        cwd=folder, check=True, timeout=180)
    files = {}
    markers = [s.lower().encode(enc) for s in (str(folder), str(Path.home()), str(ROOT), "C:\\Users\\",
               "BEGIN PRIVATE KEY", "aws_secret_access_key=") for enc in ("utf-8", "utf-16le")]
    for path in sorted(out.rglob("*")):
        check(not path.is_symlink())
        if path.is_dir():
            continue
        name = path.relative_to(out).as_posix()
        check(path.suffix.lower() == ".dll" or name in
              ("Guest.exe", "Guest.deps.json", "Guest.runtimeconfig.json", "createdump.exe"))
        if name == "createdump.exe":
            continue
        data = path.read_bytes()
        if path.suffix.lower() in {".dll", ".exe"}:
            check(data[:2] == b"MZ")
        low = data.lower()
        if any(m in low for m in markers):
            raise ValueError("Path or secret pattern in " + name)
        files[name] = sha256(data).hexdigest()
    check({"Guest.exe", "Guest.dll", "PresentationFramework.dll", "coreclr.dll"} <= files.keys())
    return files


def package(destination):
    with TemporaryDirectory(prefix="dg50build-") as a, TemporaryDirectory(prefix="dg50build-") as b:
        first = publish(Path(a))
        check(first == publish(Path(b)))
        with ZipFile(destination, "x", compression=ZIP_DEFLATED) as archive:
            for name in first:
                data = (Path(a) / "out" / name).read_bytes()
                check(sha256(data).hexdigest() == first[name])
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED, compresslevel=6)
        check(0 < destination.stat().st_size < 120 * 1024 * 1024)
        print("matched", len(first), "files", destination.stat().st_size, sha256(destination.read_bytes()).hexdigest())


if __name__ == "__main__":
    package(Path(sys.argv[1]))
