"""Send only the approved synthetic archive over a pinned SSH connection."""
import base64
from hashlib import file_digest, sha256
import json
from tempfile import TemporaryDirectory
from uuid import UUID
from pathlib import Path
import shlex
import subprocess
import sys

from aws_pulse import SSH
from windows_kit_receive import DIGEST


def save_evidence(folder, lines):
    def read(name):
        line, = [s for s in lines if s.startswith(name+" ")]
        return base64.b64decode(line.split(" ", 1)[1], validate=True)
    video = read("capture.mp4")
    steps = read("steps.json")
    report = json.loads(steps)
    attempt = UUID(report["attempt"])
    if (sha256(video).hexdigest() != report["sha256"] or report["agent"]["attempt"] != str(attempt)
            or report["agent"]["actions"] != ["ResetFixture", "SaveFixture"] or report["variant"] != "Original"):
        raise ValueError("Evidence mismatch")
    with TemporaryDirectory(dir=folder) as tmp:
        target = Path(tmp)/"result"
        target.mkdir()
        (target/"capture.mp4").write_bytes(video)
        (target/"steps.json").write_bytes(steps)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", target/"capture.mp4",
                        "-f", "null", "-"], check=True, timeout=30)
        final = folder/f"kit-evidence-{attempt.hex}"
        target.rename(final)
        print("PASS recovered and decoded", final, report["durationMs"], "ms", report["sha256"])


def send(interrupt=False):
    ops = Path(__file__).resolve().parent
    package = ops.parent/"artifacts"/f"windows-kit-{DIGEST[:12]}.zip"
    receiver = (ops/"windows_kit_receive.py").read_text(encoding="utf8")
    command = [*SSH[:-1], "-o", "UserKnownHostsFile=artifacts/a01phys_hosts", SSH[-1],
               shlex.join(["python3", "-I", "-c", receiver])]
    with package.open("rb") as source:
        if file_digest(source, "sha256").hexdigest() != DIGEST:
            raise ValueError("Local kit mismatch")
        source.seek(0)
        options = dict(input=source.read(65536)) if interrupt else dict(stdin=source)
        result = subprocess.run(command, cwd=ops.parent, timeout=360, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **options)
    output = result.stdout.decode("utf8", errors="replace")
    for line in output.splitlines():
        if not line.startswith(("steps.json ", "capture.mp4 ")):
            print(line[:350])
    if "PASS removed trial" not in output.splitlines():
        raise RuntimeError("Remote cleanup unconfirmed")
    if interrupt:
        if result.returncode != 1 or "Incomplete or changed kit" not in output or "PASS packaged MP4" in output:
            raise RuntimeError("Truncated transfer not rejected")
    else:
        if result.returncode:
            raise RuntimeError(f"Remote trial failed ({result.returncode})")
        if "PASS packaged MP4" not in output.splitlines():
            raise RuntimeError("Missing smoke receipt")
        save_evidence(package.parent, output.splitlines())


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--test-interruption"]):
        raise SystemExit("Only --test-interruption is supported")
    send(bool(sys.argv[1:]))
