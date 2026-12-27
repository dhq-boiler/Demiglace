"""Runs inside an isolated helper with only the four snapshot volumes mounted."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tarfile
from datetime import datetime, timezone

ROOT = Path("/snapshot")
REQUIRED = {"database/demiglace.ndb", "vault/data.key", "evidence/check.bin"}
WITNESS = "vault/rehearsal.head"
FILE = re.compile(r"attachments/[0-9a-f-]{36}-[0-9a-f-]{36}")
MANIFEST = "manifest.json"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pack():
    if {p.name for p in (ROOT/"database").iterdir()} - {"demiglace.ndb", "demiglace.ndb.owner"}:
        raise ValueError("Unrecognized database layout")
    if {p.name for p in (ROOT/"evidence").iterdir()} != {"check.bin"}:
        raise ValueError("Unrecognized evidence layout")
    names = set(REQUIRED)
    if (ROOT/WITNESS).exists():
        names.add(WITNESS)
    for item in (ROOT/"attachments").iterdir():
        if not FILE.fullmatch("attachments/"+item.name):
            raise ValueError("Unexpected attachment entry")
        names.add("attachments/"+item.name)
    manifest = {"version": 1, "utc": datetime.now(timezone.utc).isoformat(), "files": {}}
    history = Path("/dispatch-log/accepted.bin")
    if history.is_symlink():
        raise ValueError("Invalid dispatch history")
    if history.exists():
        manifest["dispatchDigest"] = digest(history)
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        for name in sorted(names):
            path = ROOT/name
            if path.is_symlink() or not path.is_file():
                raise ValueError("Missing or invalid snapshot file")
            manifest["files"][name] = digest(path)
            archive.add(path, arcname=name, recursive=False)
        raw = json.dumps(manifest, sort_keys=True).encode()
        info = tarfile.TarInfo(MANIFEST)
        info.size = len(raw)
        archive.addfile(info, io.BytesIO(raw))


def unpack():
    os.umask(0o077)
    for directory in ROOT.iterdir():
        if any(directory.iterdir()):
            raise ValueError("Restore requires empty volumes")
        os.chown(directory, 1654, 1654)
    os.setgid(1654)
    os.setuid(1654)
    marker = ROOT/"vault/restore.pending"
    marker.write_text("incomplete")
    files = {}
    manifest = None
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
        for entry in archive:
            name = entry.name
            if not entry.isfile() or manifest is not None or name in files:
                raise ValueError("Unexpected archive entry")
            stream = archive.extractfile(entry)
            if name == MANIFEST and entry.size <= 32*1024*1024:
                manifest = json.load(stream)
                continue
            if name not in REQUIRED and name != WITNESS and not FILE.fullmatch(name):
                raise ValueError("Unknown snapshot path")
            path = ROOT/name
            with path.open("xb") as target:
                while block := stream.read(1024*1024):
                    target.write(block)
                target.flush()
                os.fsync(target.fileno())
            files[name] = digest(path)
    while sys.stdin.buffer.read(65536):
        pass
    if not manifest or manifest["version"] != 1 or manifest["files"] != files or not REQUIRED <= files.keys():
        raise ValueError("Snapshot file or digest mismatch")
    if "dispatchDigest" in manifest:
        stamp = manifest["dispatchDigest"]
        if not isinstance(stamp, str) or not re.fullmatch("[0-9a-f]{64}", stamp):
            raise ValueError("Invalid dispatch digest")
        (ROOT/"vault/dispatch.origin").write_text(stamp.upper())
    marker.write_text("verified")
    print("Verified", len(files), "files from", manifest["utc"])


if __name__ == "__main__":
    {"pack": pack, "unpack": unpack}[sys.argv[1]]()
