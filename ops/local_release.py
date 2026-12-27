"""Package a local evaluation build. Never export live volumes or the working tree."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = """vendor/SilverHamu.LICENSE ops/backup.py ops/volume_archive.py
runner/device.py runner/investigation.py runner/movie.py runner/stream_target.py
runner/visual_studio.py runner/windows_probe.py runner/requirements.txt
experiments/agent-poc/Fixture.slnx experiments/agent-poc/Fixture/Fixture.csproj
experiments/agent-poc/Fixture/Program.cs experiments/agent-poc/variants/fixed.cs
experiments/agent-poc/variants/recurrence.cs""".split()


def docker(*args):
    return subprocess.check_output(["docker", *args], cwd=ROOT).decode().strip()


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def package(folder, tag):
    images = {key:f"demiglace-local/{key}:{tag}" for key in ("app","database","init","backup")}
    for key in ("app","database"):
        docker("build","--target",key,"-t",images[key],".")
    for key, base in [("init","mcr.microsoft.com/dotnet/aspnet:10.0"),("backup","python:3.12-slim-bookworm")]:
        docker("image","tag",base,images[key])
    ids = {}
    for ref in images.values():
        info, = json.loads(docker("image","inspect",ref))
        if (info["Os"],info["Architecture"])!=("linux","amd64"):
            raise RuntimeError(ref)
        ids[ref] = info["Id"]
    docker("image","save","-o",folder/"images.tar",*images.values())
    for name in FILES:
        target = folder/name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,target)
    config = (ROOT/"compose.yaml").read_text(encoding="utf8")
    for name in ("app","database"):
        line = "build: {context: ., target: "+name+"}"
        if config.count(line)!=1:
            raise ValueError(line)
        config = config.replace(line,"image: "+images[name])
    config = config.replace("mcr.microsoft.com/dotnet/aspnet:10.0",images["init"])
    (folder/"compose.yaml").write_text("name: demiglace-eval\n"+config,encoding="utf8")
    refs = docker("compose","-f",folder/"compose.yaml","config","--images").splitlines()
    if set(refs)!={images[k] for k in ("app","database","init")}:
        raise ValueError(refs)
    backup = folder/"ops/backup.py"
    code = backup.read_text(encoding="utf8")
    if code.count("python:3.12-slim-bookworm")!=2:
        raise ValueError("Unexpected backup image")
    backup.write_text(code.replace("python:3.12-slim-bookworm",images["backup"]),encoding="utf8")
    shutil.copyfile(ROOT/"docs/local-release.md",folder/"README.md")
    (folder/"images.json").write_text(json.dumps(ids,indent=2),encoding="utf8")
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    checks = [digest(p)+"  "+p.relative_to(folder).as_posix() for p in files]
    (folder/"SHA256SUMS").write_text("\n".join(checks)+"\n",encoding="ascii")


def main():
    tag = "rc-"+uuid.uuid4().hex[:12]
    dest = ROOT/"artifacts"/"release"
    dest.mkdir(exist_ok=True,parents=True)
    output = dest/f"demiglace-local-{tag}.zip"
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        folder = Path(tmp)/"package"
        folder.mkdir()
        package(folder,tag)
        partial = Path(tmp)/output.name
        with zipfile.ZipFile(partial,"x",zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
            for p in sorted(folder.rglob("*")):
                if p.is_file():
                    archive.write(p,p.relative_to(folder).as_posix())
        partial.rename(output)
    output.with_suffix(".zip.sha256").write_text(digest(output)+"  "+output.name+"\n",encoding="ascii")
    print(output)


if __name__=="__main__":
    main()
