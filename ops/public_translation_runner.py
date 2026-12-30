"""Bound to one public project. Recovery receipts contain no source or translated text."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess as sp
import time
from uuid import UUID

from justice_env import child_env
from translation_agent import translate


HOME = Path(__file__).resolve().parent
HIDDEN = getattr(sp, "CREATE_NO_WINDOW", 0)
SLOTS = 2
POLL_SECONDS = 15


class Revoked(Exception):
    pass


class Cancelled(Exception):
    pass


def call(payload):
    try:
        p = sp.run(["pwsh.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
                    str(HOME / "public_translation_request.ps1")], input=json.dumps(payload).encode(),
                   capture_output=True, timeout=25, creationflags=HIDDEN, env=child_env())
        if p.returncode == 8:
            raise Revoked()
        if p.returncode == 9:
            raise Cancelled()
        if p.returncode:
            raise ConnectionError()
        result = json.loads(p.stdout.decode("utf-8-sig"))
        if not isinstance(result, dict):
            raise ConnectionError()
        return result
    except (sp.TimeoutExpired, ValueError, OSError) as exc:
        raise ConnectionError() from exc


def executable():
    return next((Path(os.environ["APPDATA"]) / "npm/node_modules/@openai/codex").rglob("codex.exe"))


def signed_in(exe):
    p = sp.run([str(exe), "login", "status"], capture_output=True, timeout=18,
               creationflags=HIDDEN, env=child_env())
    return not p.returncode and (p.stdout + p.stderr).strip() in (
        b"Logged in using ChatGPT", b"Logged in with ChatGPT")


def atomic(path, data):
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(data), encoding="utf-8")
    staged.replace(path)


def now():
    return datetime.now(timezone.utc)


def model(exe, request, originals, timeout):
    reply = translate(dict(requestId=request, language="en", originals=originals), exe,
                      automatic=True, timeout=timeout)
    if reply == {"reason": "uncertain"}:
        return reply
    if reply.get("language") != "en" or reply.get("requestId") != request:
        raise ValueError("Unexpected answer")
    return {"translations": reply["translations"]}


def checked_input(job):
    if set(job) != {"request", "until", "language", "originals", "available"} or job["language"] != "en":
        raise ValueError("Unexpected source")
    parts = job["originals"]
    if (not isinstance(parts, list) or len(parts) not in (1, 2) or
            not all(isinstance(s, str) and s.strip() and len(s.encode("utf-16-le")) <= limit * 2
                    for s, limit in zip(parts, (160, 8000)))):
        raise ValueError("Invalid ticket")
    return parts


def process(job, pending, post, invoke):
    """A crash can lose a result. It must never grant permission for another model run."""
    request = str(UUID(job["request"]))
    try:
        result = {"reason": "interrupted"}
        if not pending.exists():
            atomic(pending, {"request": request})
            try:
                source = checked_input(job)
                until = datetime.fromisoformat(job["until"])
                check = post(dict(action="check", request=request))
                if (check.get("request") != request or check.get("state") != "running"
                        or datetime.fromisoformat(check["until"]) != until):
                    raise Cancelled()
                seconds = (until - now()).total_seconds()
                if seconds <= 0:
                    result = {"reason": "expired"}
                else:
                    result = invoke(request, source, min(165, max(1, seconds - 8)))
                    if now() >= until:
                        result = {"reason": "expired"}
            except (ValueError, KeyError, TypeError, OSError, sp.SubprocessError):
                result = {"reason": "failed"}
        command = dict(action="answer", request=request, **result)
        for attempt in range(3):
            try:
                receipt = post(command)
                if receipt.get("request") != request or not isinstance(receipt.get("state"), str):
                    raise ConnectionError()
                break
            except ConnectionError:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
        pending.unlink()
        return receipt["state"]
    except Cancelled:
        pending.unlink(missing_ok=True)
        return "cancelled"


def run(folder, post, get_exe, verify, generate):
    status = folder / "status.json"
    slots = [folder / ("pending-%d.json" % i) for i in range(SLOTS)]
    active = {}
    last = None
    with ThreadPoolExecutor(SLOTS) as pool:
        while True:
            state = "idle"
            try:
                for future, path in list(active.items()):
                    if future.done():
                        del active[future]
                        last = dict(state=future.result(), at=time.time())
                free = [path for path in slots if path not in active.values()]
                for path in free:
                    if path.exists():
                        job = json.loads(path.read_text(encoding="utf-8"))
                        active[pool.submit(process, job, path, post, None)] = path
                free = [path for path in free if path not in active.values()]
                if free:
                    exe = get_exe()
                    if not verify(exe):
                        state = "login"
                    else:
                        for path in free:
                            job = post({"action": "claim"})
                            if job.get("available") is False:
                                break
                            if job.get("available") is not True:
                                raise ValueError("Unexpected job")
                            def invoke(request, source, timeout, executable=exe):
                                return generate(executable, request, source, timeout)
                            active[pool.submit(process, job, path, post, invoke)] = path
                if active:
                    state = "running"
            except Revoked:
                state = "revoked"
            except Exception as error:
                state = type(error).__name__
            atomic(status, dict(at=time.time(), pid=os.getpid(), state=state, last=last))
            if state == "revoked":
                return
            if active:
                wait(active, timeout=POLL_SECONDS, return_when=FIRST_COMPLETED)
            else:
                time.sleep(POLL_SECONDS)


def serve():
    import msvcrt
    config = json.loads((HOME / "agent.json").read_text(encoding="utf-8"))
    expected = Path(os.environ["LOCALAPPDATA"]) / "Demiglace" / "translation" / str(UUID(config["project"]))
    if HOME != expected.resolve() or config["language"] != "en":
        raise ValueError("Run the installed project worker")
    with (HOME / "runner.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        run(HOME, call, executable, signed_in, model)


if __name__ == "__main__":
    serve()
