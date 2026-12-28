"""Run a local work order and return its UTF-8 file additions and edits."""

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from uuid import UUID, uuid4


IMAGE = "python:3.12-slim-bookworm"
WORK_SECONDS = 30
MAX_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 512
NAME = re.compile(r"[A-Za-z0-9._-]{1,128}")
DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?")
SENSITIVE = re.compile(
    r"(?:\.(?:git|github|ssh|aws|azure|kube|gnupg|docker|env|envrc|netrc|npmrc|pypirc)"
    r"|id_(?:rsa|dsa|ecdsa|ed25519)|credentials?|secrets?|tokens?|private[-_]key)(?:[._-].*)?"
    r"|.*\.(?:pem|key|p12|pfx|ppk|jks|kdbx)"
)


class WorkRejected(RuntimeError):
    """The work order failed validation or execution."""


_STAGE = r"""
import json, os, sys
sources, command = json.load(sys.stdin)
for path, content in sources.items():
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="") as file:
        file.write(content)
with open("/dev/null", "rb") as null:
    os.dup2(null.fileno(), 0)
os.execvp(command[0], command)
"""

_SUPERVISOR = r"""
import json, os, signal, stat, subprocess, sys

def expire(*_):
    os._exit(124)

signal.signal(signal.SIGALRM, expire)
signal.alarm(int(sys.argv[2]))

def snapshot():
    folders, files = [], {}
    pending = [""]
    remaining = int(sys.argv[3])
    entries = int(sys.argv[4])
    while pending:
        directory = pending.pop()
        with os.scandir(directory or ".") as children:
            for entry in children:
                entries -= 1
                if entries < 0:
                    raise ValueError("too many entries")
                info = entry.stat(follow_symlinks=False)
                path = os.path.join(directory, entry.name)
                if stat.S_ISDIR(info.st_mode):
                    folders.append(path)
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    if info.st_size > remaining or info.st_mode & 0o7111:
                        raise ValueError("unsupported file size or mode")
                    with open(path, "rb") as file:
                        data = file.read(info.st_size + 1)
                    if len(data) != info.st_size:
                        raise ValueError("file size changed")
                    remaining -= len(data)
                    files[path] = data.decode("utf-8")
                else:
                    raise ValueError("unsupported filesystem entry")
    return folders, files

try:
    result = subprocess.run(
        [sys.executable, "-IB", "-c", sys.argv[1]],
        input=sys.stdin.buffer.read(), timeout=float(sys.argv[2]),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        user=65534, group=65534, extra_groups=[],
    )
    try:
        os.kill(-1, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        while True:
            os.waitpid(-1, 0)
    except ChildProcessError:
        pass
    response = {"tree": snapshot()} if result.returncode == 0 else {"error": "command failed"}
except subprocess.TimeoutExpired:
    response = {"error": "work timed out"}
except (OSError, ValueError, RecursionError):
    response = {"error": "invalid work tree"}
print(json.dumps(response))
"""


def _path(value):
    if not isinstance(value, str) or len(value) > 240:
        raise WorkRejected("invalid relative path")
    parts = tuple(value.split("/"))
    if any(not NAME.fullmatch(part) or part.endswith(".") or
           DEVICE.fullmatch(part.lower()) or SENSITIVE.fullmatch(part.lower()) for part in parts):
        raise WorkRejected("invalid or sensitive path")
    return parts


def _rules(values):
    if not isinstance(values, list) or len(values) > MAX_ENTRIES:
        raise WorkRejected("invalid path rules")
    rules = []
    for value in values:
        if not isinstance(value, str):
            raise WorkRejected("invalid path rule")
        rules.append((_path(value.removesuffix("/")), value.endswith("/")))
    return rules


def _validate_tree(folders, files, allowed, denied):
    if len(folders) + len(files) > MAX_ENTRIES:
        raise WorkRejected("too many work tree entries")
    spellings = {}
    paths = [(value, True) for value in folders] + [(value, False) for value in files]
    for value, directory in paths:
        parts = _path(value)
        folded = tuple(part.lower() for part in parts)
        if any(folded[:len(rule)] == rule for rule in denied):
            raise WorkRejected("denied work path")
        if not any(
            (not directory and parts == rule and not recursive)
            or (recursive and len(parts) > len(rule) and parts[:len(rule)] == rule)
            or (directory and parts == rule[:len(parts)] and (recursive or parts != rule))
            for rule, recursive in allowed
        ):
            raise WorkRejected("work path outside allowed scope")
        for depth in range(1, len(parts) + 1):
            name = parts[:depth]
            is_directory = directory or depth < len(parts)
            key = folded[:depth]
            if spellings.setdefault(key, (name, is_directory)) != (name, is_directory):
                raise WorkRejected("conflicting work paths")
    if len(spellings) > MAX_ENTRIES:
        raise WorkRejected("too many work tree entries")
    if any(not isinstance(content, str) or "\0" in content for content in files.values()):
        raise WorkRejected("invalid work content")
    try:
        size = sum(len(content.encode("utf-8")) for content in files.values())
    except UnicodeError as exc:
        raise WorkRejected("invalid UTF-8 work content") from exc
    if size > MAX_BYTES:
        raise WorkRejected("oversized work content")


def _docker_call(args, guard, payload=None):
    guard()
    with subprocess.Popen(
        args, stdin=subprocess.PIPE if payload is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as process:
        try:
            while True:
                try:
                    stdout, stderr = process.communicate(payload, timeout=0.1)
                    guard()
                    return process.returncode, stdout, stderr
                except subprocess.TimeoutExpired:
                    payload = None
                    guard()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def _local_engine(guard):
    host = None if os.environ.get("DOCKER_CONTEXT") else os.environ.get("DOCKER_HOST")
    if not host:
        status, output, _ = _docker_call(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], guard,
        )
        if status:
            raise WorkRejected("could not resolve Docker context")
        host = output.decode("utf-8").strip()
    if not host.startswith(("unix:///", "npipe:////./pipe/")):
        raise WorkRejected("local Docker socket required")
    # An environment-selected context otherwise overrides the pinned endpoint.
    return ["docker", "--host", host]


def _local_image(docker, guard):
    # Retry only read-only inspection. Never replay a command that may already have run.
    for delay in (0, 0.4, 1.2):
        if delay:
            time.sleep(delay)
        status, output, error = _docker_call(
            [*docker, "image", "inspect", "--format", "{{json .}}", IMAGE], guard,
        )
        if not status:
            break
    else:
        category = "missing" if b"no such image" in error.lower() else "inspect"
        raise WorkRejected(f"local image {category} failed (exit {status})")
    image = json.loads(output)
    if image["Os"] != "linux" or image["Config"].get("Volumes"):
        raise WorkRejected("work image must be Linux without declared volumes")
    return image["Id"]


def _remove(docker, name):
    try:
        result = subprocess.run(
            [*docker, "rm", "-f", name], capture_output=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorkRejected(f"could not clean up work container {name}") from exc
    if result.returncode and b"No such container" not in result.stderr:
        raise WorkRejected(f"could not clean up work container {name}")


def run_work(order, sources, command, cancelled, *, expected_image=None):
    """Run argv in a disposable container. Rejected runs raise WorkRejected."""
    try:
        if not isinstance(order["id"], str):
            raise ValueError
        order_id = UUID(order["id"])
        deadline = datetime.fromisoformat(order["deadline"].replace("Z", "+00:00"))
        if deadline.utcoffset() != timezone.utc.utcoffset(None) or order["state"] != "active":
            raise ValueError
        allowed = _rules(order["allowed"])
        denied = [tuple(part.lower() for part in path) for path, _ in _rules(order["denied"])]
        if not allowed:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise WorkRejected("invalid or inactive work order") from exc

    expiry = time.monotonic() + WORK_SECONDS

    def guard():
        if cancelled():
            raise WorkRejected("work cancelled")
        if time.monotonic() >= expiry or datetime.now(timezone.utc) >= deadline:
            raise WorkRejected("work timed out")

    guard()
    if not isinstance(sources, dict) or len(sources) > MAX_ENTRIES:
        raise WorkRejected("invalid source files")
    sources = sources.copy()
    _validate_tree([], sources, allowed, denied)
    if (not isinstance(command, (list, tuple)) or not command or not command[0]
            or len(command) > 256
            or any(not isinstance(arg, str) or "\0" in arg or len(arg) > 32768 for arg in command)):
        raise WorkRejected("invalid command argv")
    payload = json.dumps([sources, command]).encode("ascii")
    if len(payload) > 16 * 1024 * 1024:
        raise WorkRejected("oversized work payload")

    name = f"demiglace-work-{order_id.hex}-{uuid4().hex}"
    labels = ["--label", os.environ["DG_REVIEW_LABEL"]] if "DG_REVIEW_LABEL" in os.environ else []
    try:
        docker = _local_engine(guard)
        image = _local_image(docker, guard)
        if expected_image is not None and image != expected_image:
            raise WorkRejected("image revision mismatch")
        try:
            guard()
            # Cancelling the client during creation can race cleanup by name.
            created = subprocess.run([
                *docker, "create", "--name", name, *labels, "--pull=never", "--rm", "-i",
                "--network=none", "--ipc=none", "--read-only", "--log-driver=none", "--init=false",
                "--user=0:0", "--cap-drop=ALL", "--cap-add=SETUID", "--cap-add=SETGID",
                "--cap-add=KILL", "--security-opt=no-new-privileges",
                "--cpus=1", "--memory=128m", "--memory-swap=128m", "--pids-limit=32",
                "--ulimit=core=0:0", "--ulimit=nofile=128:128",
                f"--ulimit=fsize={MAX_BYTES}:{MAX_BYTES}",
                "--tmpfs=/work:rw,nosuid,nodev,size=32m,nr_inodes=1024,mode=1777",
                "--workdir=/work", "--env=PYTHONDONTWRITEBYTECODE=1",
                "--env=HOME=/work", "--env=TMPDIR=/work",
                "--entrypoint=python", image, "-IB", "-c", _SUPERVISOR,
                _STAGE, str(WORK_SECONDS), str(MAX_BYTES), str(MAX_ENTRIES),
            ], capture_output=True, timeout=5)
            if created.returncode:
                raise WorkRejected("could not create work container from local image")
            status, output, error = _docker_call([*docker, "start", "-ai", name], guard, payload)
            if status == 124:
                raise WorkRejected("work timed out")
            if status:
                phase = "daemon" if b"daemon" in error.lower() else "start/attach"
                raise WorkRejected(f"work container {phase} failed (exit {status})")
        finally:
            _remove(docker, name)
    except OSError as exc:
        raise WorkRejected("local Docker is unavailable") from exc
    except subprocess.TimeoutExpired as exc:
        raise WorkRejected("work container creation timed out") from exc

    guard()
    try:
        response = json.loads(output)
    except (ValueError, UnicodeError) as exc:
        raise WorkRejected("invalid work container response") from exc
    if "error" in response:
        raise WorkRejected(response["error"])
    folders, files = response["tree"]
    _validate_tree(folders, files, allowed, denied)
    if sources.keys() - files.keys():
        raise WorkRejected("source deletion is not permitted")
    changes = [{"path": path, "content": files[path]}
               for path in sorted(files) if files[path] != sources.get(path)]
    guard()
    return changes
