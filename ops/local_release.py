"""Package a local evaluation build. Never export live volumes or the working tree."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = """LICENSE vendor/SilverHamu.LICENSE ops/backup.py ops/volume_archive.py ops/verify-local-release.ps1
runner/device.py runner/investigation.py runner/movie.py runner/stream_target.py
runner/visual_studio.py runner/windows_probe.py runner/requirements.txt
experiments/agent-poc/Fixture.slnx experiments/agent-poc/Fixture/Fixture.csproj
experiments/agent-poc/Fixture/Program.cs experiments/agent-poc/variants/fixed.cs
experiments/agent-poc/variants/recurrence.cs""".split()
ROLES = ("app", "database", "init", "backup")


def local_env():
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("COMPOSE_", "DEMIGLACE_", "DG_", "BUILDX_"))}
    env.update(COMPOSE_DISABLE_ENV_FILE="1", DEMIGLACE_PORT="0")
    return env


def docker(*args):
    return subprocess.check_output(["docker", *args], cwd=ROOT, env=local_env()).decode().strip()


def require_local():
    host = os.getenv("DOCKER_HOST") or docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not host.startswith(("npipe:////./pipe/", "unix:///")) or (
            os.getenv("DOCKER_HOST") and os.getenv("DOCKER_CONTEXT")):
        raise ValueError("Use a local Docker engine")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build_context(target):
    # COPY src also picks up ignored files in a developer's workspace.
    sources = subprocess.check_output(
        ["git", "ls-files", "--cached", "-z", "--", "src", "Dockerfile", ".dockerignore",
         "ops/usage.rs", "vendor/silverhamu.tar.gz", "vendor/SilverHamu.LICENSE"], cwd=ROOT)
    for name in sources.decode("utf8").split("\0"):
        if name:
            source = ROOT/name
            if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(ROOT):
                raise ValueError("Expected a regular build input")
            (target/name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target/name)


def check_images(archive, tag, ids):
    refs = {f"demiglace-local/{role}:{tag}" for role in ROLES}
    if not re.fullmatch(r"rc-[0-9a-f]{12}", tag) or ids.keys() != refs or len(set(ids.values())) != len(refs):
        raise ValueError("Expected one image per release role")
    # A successful load on the build machine can mask a missing image already cached there.
    with tarfile.open(archive, "r:") as tar:
        entries = json.load(tar.extractfile("manifest.json"))
        if len(entries) != len(refs):
            raise ValueError("Unexpected number of Docker images")
        for entry in entries:
            ref, = entry["RepoTags"]
            if ref not in refs:
                raise ValueError("Unexpected or duplicate image tag")
            refs.remove(ref)
            data = tar.extractfile(entry["Config"]).read()
            config = json.loads(data)
            if "sha256:" + hashlib.sha256(data).hexdigest() != ids[ref] or (
                    config["os"], config["architecture"]) != ("linux", "amd64"):
                raise ValueError("Image ID or platform mismatch")
            layers = entry["Layers"]
            if not layers or len(layers) != len(config["rootfs"]["diff_ids"]) or any(
                    not tar.getmember(name).isfile() or not tar.getmember(name).size for name in layers):
                raise ValueError("Missing image layer")


def package(folder, tag):
    require_local()
    images = {key:f"demiglace-local/{key}:{tag}" for key in ROLES}
    with tempfile.TemporaryDirectory(dir=folder.parent) as context:
        build_context(Path(context))
        for key in ("app","database"):
            docker("build","--target",key,"-t",images[key],context)
    for key, base in [("init","mcr.microsoft.com/dotnet/aspnet:10.0"),("backup","python:3.12-slim-bookworm")]:
        docker("image","tag",base,images[key])
    ids = {}
    for ref in images.values():
        info, = json.loads(docker("image","inspect",ref))
        if (info["Os"],info["Architecture"])!=("linux","amd64"):
            raise RuntimeError(ref)
        ids[ref] = info["Id"]
    docker("image","save","-o",folder/"images.tar",*images.values())
    check_images(folder/"images.tar", tag, ids)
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
    refs = docker("compose","--project-directory",folder,"-f",folder/"compose.yaml","config","--images").splitlines()
    if set(refs)!={images[k] for k in ("app","database","init")}:
        raise ValueError(refs)
    backup = folder/"ops/backup.py"
    code = backup.read_text(encoding="utf8")
    if code.count('LOCAL_IMAGE = None') != 1:
        raise ValueError("Unexpected backup image")
    backup.write_text(code.replace('LOCAL_IMAGE = None', f'LOCAL_IMAGE = "{images["backup"]}"'), encoding="utf8")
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
