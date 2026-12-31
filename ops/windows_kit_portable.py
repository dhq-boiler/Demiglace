"""Build a local synthetic Windows distribution, without machine state or registration secrets."""
import subprocess
import os
import re
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import guest_fixture_build
import guest_runtime
from windows_kit_receive import DIGEST, EXPANDED, MIB, REPLAY_BYTES, SIZE

BASE = Path(__file__).resolve().parents[1]
DIST = Path(os.environ.get("DG_KIT_DISTRIBUTION", BASE/"artifacts/distribution")).resolve()/"windows-kit.zip"


def inventory(archive):
    names = set()
    lines = []
    for item in archive.infolist():
        name = item.filename
        if (name != item.orig_filename
                or not re.fullmatch(r"(?:python|ops|runner|artifacts)(?:/[\w.+-]+)+", name, re.ASCII)
                or any(part.endswith(".") for part in name.split("/")) or name.lower() in names):
            raise ValueError("Unexpected path in Windows Kit")
        names.add(name.lower())
        with archive.open(item) as stream:
            digest = file_digest(stream,"sha256").hexdigest()
        lines.append(f"{digest} {item.file_size} {name}\n")
    if not lines:
        raise ValueError("Empty Windows Kit")
    return "".join(sorted(lines))


def build():
    source = BASE/"artifacts"/f"windows-kit-{DIGEST[:12]}.zip"
    site = BASE/"artifacts/kit-runner-env/Lib/site-packages"
    DIST.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=DIST.parent) as temp:
        diagnostic = Path(temp)/"kit-diagnostics"
        guest_fixture_build.build(diagnostic)
        binary = Path(temp)/"layout"
        guest_runtime.build(binary, diagnostic)
        staged = Path(temp)/DIST.name
        with source.open("rb") as data, ZipFile(staged,"x",ZIP_DEFLATED,compresslevel=1) as out:
            if source.stat().st_size!=SIZE or file_digest(data,"sha256").hexdigest()!=DIGEST:
                raise ValueError("Kit digest mismatch")
            data.seek(0)
            with ZipFile(data) as kit:
                if sum(i.file_size for i in kit.infolist() if i.filename!="SHA256SUMS")!=EXPANDED:
                    raise ValueError("Kit expansion size mismatch")
                for name in kit.namelist():
                    if name.startswith("python/") and not name.endswith("._pth"):
                        out.writestr(name,kit.read(name))
            out.writestr("python/python311._pth", ".\nDLLs\nLib\n..\\runner\n..\\ops\n")
            for module,version in (("cryptography","46.0.3"),("psutil","7.2.2"),("cffi","2.1.1")):
                package = site/module
                metadata = site/f"{module}-{version}.dist-info"
                if not (metadata/"METADATA").is_file() or not (package/"__init__.py").is_file():
                    raise ValueError(f"Install runner dependencies first: {module}")
                for path in sorted(package.rglob("*")):
                    if path.suffix in (".py",".pyd",".dll"):
                        out.write(path,"python/"+path.relative_to(site).as_posix())
                for path in sorted(metadata.rglob("*")):
                    if path.is_file() and path.name.upper().startswith(("LICENSE","NOTICE")):
                        out.write(path,"python/"+path.relative_to(site).as_posix())
            backend = "_cffi_backend.cp311-win_amd64.pyd"
            out.write(site/backend,"python/"+backend)
            for name in ("runner/device.py","runner/visual_studio.py","runner/windows_probe.py",
                         "ops/windows_kit_workspace.py","ops/windows_kit_receive.py","ops/windows_kit_runner.py",
                         "ops/windows_kit_capture.py","ops/aws_transfer.py","ops/aws_recorder.py","ops/guest_fixture.py",
                         "ops/guest_render.py","ops/guest_runtime.py","ops/guest_vault.py","runner/kit_start.py"):
                out.write(BASE/name,name)
            for name in ("Fixture.zip","Fixture.pdb"):
                out.write(diagnostic/name,"artifacts/kit-diagnostics/"+name)
            out.write(binary/guest_runtime.EXE, "artifacts/"+guest_runtime.EXE)
            out.write(source,"artifacts/"+source.name,compress_type=ZIP_STORED)
        staged.replace(DIST)
    with DIST.open("rb") as stream, TemporaryDirectory(dir=DIST.parent) as temp:
        manifest = Path(temp)/"kit.files"
        with ZipFile(stream) as archive:
            expanded = sum(item.file_size for item in archive.infolist())
            manifest.write_text(inventory(archive), encoding="ascii", newline="\n")
        stream.seek(0)
        digest = file_digest(stream,"sha256").hexdigest()
        output = BASE/"artifacts/kit-starter-build"
        settings = dict(os.environ,CARGO_TARGET_DIR=str(output),KIT_MANIFEST=str(manifest),
                        KIT_DIGEST=digest,KIT_SIZE=str(os.fstat(stream.fileno()).st_size),
                        KIT_EXPANDED=str(expanded),KIT_REPLAY=str(REPLAY_BYTES+MIB))
        for action in ("test","build"):
            subprocess.run(["cargo",action,"--release","--locked","--manifest-path",BASE/"ops/kit-starter/Cargo.toml"],
                           check=True,env=settings)
        starter = (output/"release/Start-Demiglace.exe").read_bytes()
        (DIST.parent/"Start-Demiglace.exe").write_bytes(starter)
    print("Starter SHA256",sha256(starter).hexdigest())
    print("Archive SHA256",digest)
    print("Built unsigned",DIST.stat().st_size,flush=True)


if __name__=="__main__":
    build()
