"""Read the synthetic Session 0 ZIP for exactly one leased replay, on the controller."""
from hashlib import sha256
from io import BytesIO
from time import monotonic, sleep
from zipfile import ZipFile

from aws_recorder import QUEUE_MOVIE_BYTES
from aws_session_test import verify_entries
from aws_transfer import collect, validate


def read_evidence(path, expected, attempt, hashes):
    # Verify and dispatch from one snapshot even if a file transfer replaces the ZIP.
    with path.open("rb") as source:
        raw=source.read(3*1024**2+1)
    return verify_snapshot(raw,expected,attempt,hashes)


def verify_snapshot(raw,expected,attempt,hashes):
    if len(raw)>3*1024**2 or sha256(raw).hexdigest()!=expected:
        raise ValueError("Archive size or digest mismatch")
    with ZipFile(BytesIO(raw)) as bundle:
        if bundle.getinfo("capture.mp4").file_size>QUEUE_MOVIE_BYTES:
            raise ValueError("Video exceeds vault limit")
    info=verify_entries(BytesIO(raw),attempt)
    with ZipFile(BytesIO(raw)) as bundle:
        clip=bundle.read("capture.mp4")
    validate(info,clip,attempt,"Original",hashes)
    return info,clip


def wait_for_archive(folder, attempt, send, timeout=540):
    archive=folder/(attempt.hex+".zip")
    checksum=archive.with_suffix(".sha256")
    print("QueueAttempt",str(attempt),"copy ZIP then publish SHA-256 in",checksum,flush=True)
    until=monotonic()+timeout
    pulse=0
    while monotonic()<until:
        if monotonic()>=pulse:
            if send("heartbeat",1)["state"]!="active":
                raise RuntimeError("Replay lease no longer active")
            pulse=monotonic()+8
        if archive.with_suffix(".cancelled").is_file():
            raise RuntimeError("Session trial cancelled before evidence delivery")
        if checksum.is_file():
            with checksum.open("rb") as source:
                raw=source.read(81)
            expected=raw.decode("ascii").strip().lower()
            if len(raw)>80 or len(expected)!=64 or any(c not in "0123456789abcdef" for c in expected):
                raise ValueError("Invalid session evidence checksum")
            return archive,expected
        sleep(.5)
    raise TimeoutError("No matching session evidence")


def transfer(path, expected, attempt, hashes, environment, send, verify):
    if environment["buildHash"]!=hashes["Fixture.dll"] or not environment["recording"]:
        raise ValueError("Wrong fixture or recording disabled")
    info,clip=read_evidence(path,expected,attempt,hashes)
    if not environment.get("dpi") or info.get("desktopDpi")!=environment["dpi"]:
        raise ValueError("Desktop DPI mismatch")
    if send("heartbeat",1)["state"]!="active":
        raise RuntimeError("Replay lease no longer active")
    send("restored",1)
    release=collect(send,info,clip,attempt,"Original",hashes,environment,verify)
    return send("released",release),info,clip
