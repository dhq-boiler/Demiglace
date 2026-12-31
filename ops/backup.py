"""Offline snapshot for Demiglace. See README.md for recovery and key handling."""
import argparse
import os
from pathlib import Path
import re
import subprocess as sp
import sys
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.exceptions import InvalidTag

ROOT = Path(__file__).resolve().parents[1]
VOLUMES = ("database", "attachments", "evidence", "vault")
HEADER = b"DEMI-SNAPSHOT-1\n"
CHUNK = 1024*1024
LIMIT = 60 * 1024**3
LOCAL_IMAGE = None


def run(*cmd):
    return sp.check_output(cmd, cwd=ROOT, text=True).strip()


def helper(engine, project, mode):
    cmd = [engine, "run", "--rm", "-i", "--network", "none"]
    if LOCAL_IMAGE:
        cmd.append("--pull=never")
    if 'DG_REVIEW_LABEL' in os.environ and project.startswith('dgtest'):
        cmd.extend(['--label',os.environ['DG_REVIEW_LABEL']])
    for name in VOLUMES:
        mount = f"{project}_{name}:/snapshot/{name}"
        cmd.extend(["-v", mount + (":ro" if mode == "pack" else "")])
    if mode == "pack":
        cmd.extend(["-v", f"{project}_dispatch_log:/dispatch-log:ro"])
    script = (ROOT/"ops/volume_archive.py").read_text(encoding="utf-8")
    image = LOCAL_IMAGE or ("localhost/" if engine == "podman" else "") + "python:3.12-slim-bookworm"
    return [*cmd, image, "python", "-c", script, mode]


def create(args, key):
    project = args.project
    compose = ["docker", "compose", "-p", project]
    running = run(*compose, "ps", "--services", "--status", "running").splitlines()
    if not {"web", "worker", "silverhamu"} <= set(running):
        raise ValueError("Start the source stack before backup")
    for name in VOLUMES:
        run("docker", "volume", "inspect", f"{project}_{name}")
    run("docker", "image", "inspect", LOCAL_IMAGE or "python:3.12-slim-bookworm")
    # Older Compose releases only support health waits on up. Check before stopping writers.
    resume = [*compose, "start"]
    if "--wait-timeout" not in run(*resume, "--help"):
        resume = [*compose, "up", "-d", "--no-recreate", "--no-build", "--pull", "never"]
        if "--wait-timeout" not in run(*compose, "up", "--help"):
            raise RuntimeError("Compose cannot wait for healthy services")
    nonce = os.urandom(12)
    cipher = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(HEADER)
    partial = args.archive.with_name(args.archive.name+".partial")
    if args.archive.exists():
        raise FileExistsError(args.archive)
    with partial.open("xb") as target:
        target.write(HEADER+nonce)
        try:
            run(*compose, "stop", "worker", "web")
            print(run(*compose, "run", "--rm", "--no-deps", "web", "verify-snapshot"))
            run(*compose, "stop", "silverhamu")
            if run(*compose, "ps", "--services", "--status", "running"):
                raise ValueError("Writers still running")
            with sp.Popen(helper("docker", project, "pack"), stdout=sp.PIPE, stdin=sp.DEVNULL) as proc:
                while chunk := proc.stdout.read(CHUNK):
                    if target.tell()+len(chunk) > LIMIT:
                        raise ValueError("Archive exceeds 60 GiB")
                    target.write(cipher.update(chunk))
                if proc.wait():
                    raise RuntimeError("Packing failed")
            target.write(cipher.finalize()+cipher.tag)
            target.flush()
            os.fsync(target.fileno())
        finally:
            run(*resume, "--wait", "--wait-timeout", "90")
    with partial.open("rb") as stream:
        decrypt(stream, key)
    os.link(partial, args.archive)
    partial.unlink()
    print("Encrypted snapshot verified:", args.archive)


def decrypt(stream, key, output=None):
    size = stream.seek(0, os.SEEK_END)
    if size < len(HEADER)+28 or size > LIMIT+16:
        raise ValueError("Invalid snapshot size")
    stream.seek(size-16)
    tag = stream.read(16)
    stream.seek(0)
    if stream.read(len(HEADER)) != HEADER:
        raise ValueError("Unsupported snapshot")
    cipher = Cipher(algorithms.AES(key), modes.GCM(stream.read(12), tag)).decryptor()
    cipher.authenticate_additional_data(HEADER)
    remaining = size-stream.tell()-16
    while remaining:
        data = stream.read(min(CHUNK, remaining))
        if not data:
            raise ValueError("Truncated snapshot")
        remaining -= len(data)
        plain = cipher.update(data)
        if output:
            output.write(plain)
    cipher.finalize()


def restore(args, key):
    engine, project = args.engine, args.project
    with args.archive.open("rb") as stream:
        # Authenticate the complete snapshot before creating any destination volumes.
        decrypt(stream, key)
        if LOCAL_IMAGE:
            run(engine, "image", "inspect", LOCAL_IMAGE)
        names = run(engine, "volume", "ls", "--format", "{{.Name}}").splitlines()
        if any(n.startswith(project+"_") for n in names) or run(
                engine,"ps","-aq","--filter","label=com.docker.compose.project="+project):
            raise ValueError("Choose a new project. Destination already exists")
        for name in VOLUMES:
            run(engine, "volume", "create", "--label", "com.docker.compose.project="+project,
                "--label", "com.docker.compose.volume="+name, project+"_"+name)
        with sp.Popen(helper(engine, project, "unpack"), stdin=sp.PIPE) as proc:
            decrypt(stream, key, proc.stdin)
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("Restore incomplete. Do not start this project")
    print("Restored into", project, "and left stopped. Web will verify the DB on first startup.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["keygen", "create", "verify", "restore"])
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--project")
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--engine", choices=["docker","podman"], default="docker")
    args = parser.parse_args()
    if args.command == "keygen":
        with os.fdopen(os.open(args.key, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600),"wb") as f:
            f.write(os.urandom(32))
        return
    if not args.archive:
        parser.error("--archive required")
    key = args.key.read_bytes()
    if len(key)!=32:
        raise ValueError("Expected a 32-byte key")
    if args.command == "verify":
        with args.archive.open("rb") as stream:
            decrypt(stream,key)
        print("Snapshot authenticated")
        return
    if not re.fullmatch("[a-z0-9][a-z0-9_-]*",args.project or ""):
        parser.error("--project required")
    if args.command == "create" and args.engine!="docker":
        parser.error("Creation requires Docker Compose")
    (create if args.command=="create" else restore)(args,key)


if __name__=="__main__":
    try:
        main()
    except InvalidTag:
        sys.exit("Authentication failed: incorrect key or modified snapshot")
