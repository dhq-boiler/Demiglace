"""Check the pinned synthetic WPF fixture locally. No upload or deployment."""
import hashlib
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = root/"experiments/agent-poc/Fixture"


def build(tmp):
    folder = Path(tmp)
    for name,digest in {
        "Fixture.csproj":"c9742651d337b090489a46635899738ab870e60a0602d77aa832cb93377ba9ef",
        "Program.cs":"cf0db4ff4db9d9c057f35d92754c98f4594c0ece91bad1f6f9b1a402a85b8296"
    }.items():
        data = (source/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError(name)
        (folder/name).write_bytes(data)
    subprocess.run(["dotnet","publish","-c","Release","-o","out","-p:NuGetAudit=false",
                    "-p:UseAppHost=true","-p:DebugType=portable","-p:EnableSourceLink=false",
                    "-p:EmbedAllSources=false",f"-p:PathMap={folder}=/fixture",
                    f"-p:RestoreSources={Path.home()/'.nuget/packages'}"],cwd=folder,check=True)
    output = folder/"out"
    if {p.name for p in output.iterdir()}!={"Fixture.exe","Fixture.dll","Fixture.pdb","Fixture.deps.json","Fixture.runtimeconfig.json"}:
        raise ValueError("Unexpected output")
    exe = (output/"Fixture.exe").read_bytes()
    offset = int.from_bytes(exe[60:64],"little")
    if (not exe.startswith(b"MZ") or b"Fixture.dll\0" not in exe or
            exe[offset:offset+6] != b"PE\0\0\x64\x86"):
        raise ValueError("Expected a Windows x64 host for Fixture.dll")
    for p in output.iterdir():
        data = p.read_bytes().lower()
        for path in (str(folder),str(Path.home()),str(root)):
            if any(path.lower().encode(enc) in data for enc in ("utf8","utf-16le")):
                raise ValueError("Local path found in "+p.name)
    subprocess.run(["dotnet","run","--project",root/"experiments/aws-poc","-c","Release",
                    "--no-restore","--",output],check=True)

    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in output.iterdir()}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
        one, two = build(first), build(second)
        if one != two:
            raise ValueError("Non-deterministic output: "+str([k for k in one if one[k]!=two[k]]))
        print("PASS matching five-file fixture", one["Fixture.exe"])
