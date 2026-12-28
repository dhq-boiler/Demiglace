"""Offline controller build of the synthetic Windows guest payload. Never uploads."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo

import guest_fixture as guest

ROOT = Path(__file__).resolve().parents[1]
SDK = "mcr.microsoft.com/dotnet/sdk:10.0"
PACK_VERSION = "10.0.16"
SOURCES = {
    "replay-guest/Fixture.csproj": "551439f26e774b7a7948529f6f5b925ddf46af3bdfd5fe5556ee765decd6b037",
    "replay-guest/SaveObservation.cs": "43645a70d9f89fe9e6b6cd2eac76a25e9ceff6215eb4be887f6e55c17c5d6ef3",
    "replay-guest/LayoutCheck.cs": "afd4e34f398ea896c95b025eefe10b56cc83580b5cf4b1d7d6bb8ff3c2c18f08",
    "replay-poc/Fixture/Program.cs": "b4985c7278128541df593faa22e7fa434e3de55137a9477f6379eabda3b89391",
    "replay-poc/Fixed/Draft.cs": "eab127f8ab2d94bd1fa50f2d98a4224bb64ebbec142cc722f1bdba15a7c6d976",
    "replay-poc/Original/Draft.cs": "6d6174a84cc15d67a5e57b02cf0028be673e666ac6ae30e32e17b1aa6fcd0710",
    "replay-poc/Regression/Draft.cs": "c61ee11b126692658496af0f06475a926e2184aeccfbcf879cdd203609609b7b",
}


def publish(output):
    packs = Path(os.environ["ProgramFiles"])/"dotnet/packs"
    with TemporaryDirectory() as source:
        for name, expected in SOURCES.items():
            content = (ROOT/"experiments"/name).read_bytes()
            if sha256(content).hexdigest()!=expected:
                raise ValueError("Unreviewed source: "+name)
            file = Path(source)/name
            file.parent.mkdir(parents=True,exist_ok=True)
            file.write_bytes(content)
        output.mkdir()
        args = ["docker","run","--rm","--network","none","--pull","never",
                "--mount",f"type=bind,src={source},dst=/sources,readonly",
                "--mount",f"type=bind,src={output.resolve()},dst=/published",
                "-e","DOTNET_CLI_TELEMETRY_OPTOUT=1","-e","DOTNET_NOLOGO=1"]
        for pack in ("Microsoft.WindowsDesktop.App.Ref","Microsoft.NETCore.App.Host.win-x64",
                     "Microsoft.NETCore.App.Ref","Microsoft.AspNetCore.App.Ref"):
            path = (packs/pack/PACK_VERSION).resolve(strict=True)
            args += ["--mount",f"type=bind,src={path},dst=/usr/share/dotnet/packs/{pack}/{PACK_VERSION},readonly"]
        subprocess.run([*args, SDK, "sh", "-ec",
            'work=$(mktemp -d) && cp -r /sources/. "$work/" && cd "$work/replay-guest" && '
            'dotnet publish --configuration Release --output /published --nologo '
            '-p:NuGetAudit=false -p:RestoreSources=/sources -p:WindowsPackVersion='+PACK_VERSION], check=True)


def inspect(folder):
    result = subprocess.check_output(["pwsh","-NoProfile","-NonInteractive","-File",
        ROOT/"ops/Test-GuestSymbols.ps1","-Directory",folder],stderr=subprocess.PIPE,timeout=30)
    docs = json.loads(result)
    generated = "/fixture/replay-guest/obj/Release/net10.0-windows/win-x64/"
    for name in (".NETCoreApp,Version=v10.0.AssemblyAttributes.cs","Fixture.AssemblyInfo.cs"):
        if not docs.pop(generated+name,None):
            raise ValueError("Missing generated document")
    if docs!={"/fixture/"+name:h for name,h in SOURCES.items() if name.endswith(".cs")}:
        raise ValueError("Unexpected source document or digest")
    guest.verify(folder)
    binary = (folder/"Fixture.exe").read_bytes()
    offset = int.from_bytes(binary[60:64],"little")
    if not binary.startswith(b"MZ") or binary[offset:offset+6]!=b"PE\0\0\x64\x86" or b"Fixture.dll\0" not in binary:
        raise ValueError("Unexpected app host")
    for path in folder.iterdir():
        data = path.read_bytes().lower()
        for private in (str(ROOT),str(Path.home()),str(folder),"/tmp/"):
            if any(private.lower().encode(enc) in data for enc in ("utf-8","utf-16le")):
                raise ValueError("Local path in guest binary")


def prepare(folder):
    inspect(folder)
    stream = BytesIO()
    with ZipFile(stream,"w",ZIP_STORED) as package:
        for name in sorted(guest.FILES):
            if name=="Fixture.pdb":
                continue
            entry = ZipInfo(name)
            entry.create_system, entry.external_attr = 0,32
            package.writestr(entry,(folder/name).read_bytes())
    return stream.getvalue(),(folder/"Fixture.pdb").read_bytes()


def build(output):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        publish(work/"first")
        first = prepare(work/"first")
        publish(work/"second")
        if prepare(work/"second")!=first:
            raise ValueError("Non-deterministic output")
        guest.stage(work/"received",*first)
        inspect(work/"received")
        output.mkdir()
        for name,data in zip(("Fixture.zip","Fixture.pdb"),first,strict=True):
            with (output/name).open("xb") as f:
                f.write(data)
        if guest.load(output)!=first:
            raise ValueError("Transfer package changed")
        print("PASS reproducible mapped guest, x64, no source, matched Portable PDB")
        print("ArtifactDigest",guest.ARTIFACT)
        print("SymbolDigest",guest.SYMBOLS)


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    build(parser.parse_args().output)
