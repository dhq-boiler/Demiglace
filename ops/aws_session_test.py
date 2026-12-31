"""Fixed lab replay and offline verification of a local evidence archive."""
import ctypes
from datetime import datetime, timedelta
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, NamedTemporaryFile
from uuid import UUID
from zipfile import ZipFile, ZIP_STORED

from aws_recorder import FILES, QUEUE_MOVIE_BYTES, SUBJECT, record

LIMITS = {"steps.json": 1024**2, "agent.json": 65536, "capture.mp4": 128*1024**2}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(archive, trial, expected):
    with archive.open("rb") as source:
        if not trial.int or hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError("Evidence archive mismatch")
        source.seek(0)
        return verify_entries(source, trial)


def check_timeline(info):
    numeric=("firstFrameMs","invokeMs","observedMs","endMs","durationMs","decoded",
             "distinctDuringSave","progressUpdates","desktopDpi","exitCode")
    if (any(type(info.get(k)) is not int for k in numeric)
            or not isinstance(info.get("epoch"),str)
            or datetime.fromisoformat(info["epoch"]).utcoffset()!=timedelta(0)
            or info["desktopDpi"]<=0 or not 0<=info["firstFrameMs"]<8000):
        raise ValueError("Invalid recording metadata")
    frames=info.get("frameMs")
    start,observed,end=info["invokeMs"],info["observedMs"],info["endMs"]
    duration=info["durationMs"]
    if (not isinstance(frames,list) or not frames or len(frames)>info["decoded"]
            or any(type(t) is not int for t in frames) or frames[0]!=0
            or any(a>b for a,b in zip(frames,frames[1:]))
            or not 0<start<observed<=end<=30000 or not start<duration<=30000
            or abs(duration-end)>150 or not observed-100<=frames[-1]<=end):
        raise ValueError("Invalid frame timeline")
    during=sum(start<=t<observed for t in frames)
    if not (4<=info["distinctDuringSave"]<=during and 4<=info["progressUpdates"]<info["decoded"]):
        raise ValueError("Invalid progress counts")


def verify_entries(source, trial):
    with ZipFile(source) as bundle, TemporaryDirectory() as tmp:
        entries = bundle.infolist()
        if len(entries) != len(LIMITS) or set(bundle.namelist()) != set(LIMITS):
            raise ValueError("Unexpected evidence files")
        for entry in entries:
            if entry.compress_type != ZIP_STORED or not 0 < entry.file_size <= LIMITS[entry.filename]:
                raise ValueError("Invalid evidence entry")
        info = json.loads(bundle.read("steps.json"))
        raw = bundle.read("agent.json")
        agent = json.loads(raw)
        if (not isinstance(info,dict) or not isinstance(info.get("sessions"),dict)
                or not isinstance(agent,dict) or not isinstance(info.get("agent"),dict)
                or type(agent.get("exitCode")) is not int or type(info["agent"].get("exitCode")) is not int):
            raise ValueError("Invalid replay receipt")
        check_timeline(info)
        sessions = info["sessions"]
        if (info["attempt"] != str(trial) or agent["attempt"] != str(trial)
                or sessions["attempt"] != str(trial) or type(sessions["controller"]) is not int
                or sessions["controller"] != 0 or type(sessions["desktop"]) is not int or sessions["desktop"] <= 0
                or sessions["receipt"] != hashlib.sha256(raw).hexdigest().upper()
                or agent != info["agent"] or agent["transport"] != "named-pipe"
                or agent["actions"] != ["ResetFixture","SaveFixture"] or agent["exitCode"] != 0
                or info["exitCode"] != 0 or info["variant"] != "Original"
                or info["outcome"] != "保存失敗  ·  Draft title is empty."
                or info["hashes"] != {name:digest(SUBJECT/name) for name in FILES}):
            raise ValueError("Replay evidence mismatch")
        movie = Path(tmp)/"capture.mp4"
        movie.write_bytes(bundle.read("capture.mp4"))
        if digest(movie) != info["sha256"]:
            raise ValueError("Recording digest mismatch")
        probe = subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams",
                                         "-of","json",movie], timeout=30)
        stream, = json.loads(probe)["streams"]
        if (stream["codec_name"] != "h264" or stream["codec_type"] != "video"
                or round(float(stream["duration"])*1000) != info["durationMs"]
                or int(stream["nb_read_frames"]) != info["decoded"]):
            raise ValueError("Recording properties mismatch")
        subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i",movie,"-f","null","-"],
                       check=True, timeout=30)
        return info


def retain(root, trial, folder):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder/(trial.hex+".zip")
    with TemporaryDirectory(dir=folder) as tmp:
        archive = Path(tmp)/"pending.zip"
        with ZipFile(archive,"x") as bundle:
            for name in LIMITS:
                bundle.write(root/name, name)
        checksum = digest(archive)
        verify(archive, trial, checksum)
        # A second run must never overwrite the evidence for a previous attempt.
        os.link(archive, target)
    return target, checksum


def publish_once(target, data, *, conflict="Conflicting inbox file"):
    # Windows rename refuses an existing destination even if another writer wins the race.
    with NamedTemporaryFile(dir=target.parent, prefix=".dg-", suffix=".part", delete=False) as stream:
        temp=Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            try:
                temp.rename(target)
            except FileExistsError:
                pass
        finally:
            stream.close()
            temp.unlink(missing_ok=True)
    with target.open("rb") as existing:
        if existing.read(len(data)+1)!=data:
            raise ValueError(conflict)


def completion_record(archive, trial, expected):
    return archive.with_suffix(".ready"), f"{trial}\n{expected}\n".encode("ascii")


def complete(archive, trial, expected):
    if not trial.int or digest(archive)!=expected:
        raise ValueError("Evidence archive mismatch")
    marker, receipt=completion_record(archive,trial,expected)
    publish_once(marker,receipt,conflict="Conflicting completion record")


def deliver(archive, trial, expected, inbox):
    if os.name!="nt" or not inbox.is_absolute() or not inbox.is_dir() or inbox.samefile(archive.parent):
        raise ValueError("Expected a separate Windows inbox")
    with archive.open("rb") as source:
        raw=source.read(3*1024**2+1)
    if len(raw)>3*1024**2 or not trial.int or hashlib.sha256(raw).hexdigest()!=expected:
        raise ValueError("Evidence archive mismatch")
    ready,receipt=completion_record(archive,trial,expected)
    try:
        with ready.open("rb") as saved:
            if saved.read(len(receipt)+1)!=receipt:
                raise ValueError("Conflicting completion record")
    except FileNotFoundError as error:
        raise ValueError("Missing replay completion record") from error
    with ZipFile(BytesIO(raw)) as bundle:
        if bundle.getinfo("capture.mp4").file_size>QUEUE_MOVIE_BYTES:
            raise ValueError("Movie exceeds vault limit")
    verify_entries(BytesIO(raw),trial)
    target=inbox/(trial.hex+".zip")
    marker=target.with_suffix(".sha256")
    checksum=expected.encode("ascii")
    # The marker is the receiver's commit signal. Never pair an orphan marker with new data.
    if marker.exists():
        with marker.open("rb") as saved:
            if saved.read(65)!=checksum or not target.is_file():
                raise ValueError("Conflicting inbox marker")
        with target.open("rb") as saved:
            if saved.read(len(raw)+1)!=raw:
                raise ValueError("Conflicting inbox file")
        return
    publish_once(target,raw)
    publish_once(marker,checksum)


def exercise(trial, *, queued=False):
    if ctypes.windll.shell32.IsUserAnAdmin():
        raise RuntimeError("Expected a non-elevated desktop")
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        dpi=ctypes.windll.user32.GetDpiForSystem()
        record(root,35,attempt=trial,variant="Original",agent=True,session_zero=True,queue_limit=queued)
        if dpi<=0 or ctypes.windll.user32.GetDpiForSystem()!=dpi:
            raise ValueError("Desktop DPI changed during replay")
        steps=root/"steps.json"
        info=json.loads(steps.read_bytes())
        info["desktopDpi"]=dpi
        steps.write_text(json.dumps(info,indent=2),encoding="utf8")
        folder=Path(os.environ["LOCALAPPDATA"])/"Demiglace"/"session-evidence"
        _,checksum=retain(root,trial,folder)
        print(checksum,flush=True)


if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="--complete":
        trial=UUID(sys.argv[2])
        archive=Path(os.environ["LOCALAPPDATA"])/"Demiglace"/"session-evidence"/(trial.hex+".zip")
        complete(archive,trial,sys.argv[3])
        print("PASS Session 0 replay",trial,"ZIP",archive,"SHA256",sys.argv[3],flush=True)
    elif len(sys.argv)==5 and sys.argv[1]=="--deliver":
        trial=UUID(sys.argv[2])
        archive=Path(os.environ["LOCALAPPDATA"])/"Demiglace"/"session-evidence"/(trial.hex+".zip")
        deliver(archive,trial,sys.argv[3],Path(sys.argv[4]))
        print("PASS delivered session evidence",trial)
    elif len(sys.argv)==5 and sys.argv[1]=="--verify":
        info=verify(Path(sys.argv[2]),UUID(sys.argv[3]),sys.argv[4])
        print("PASS evidence consistency",info["attempt"],"MP4",info["sha256"],info["durationMs"])
    elif len(sys.argv)==2:
        exercise(UUID(sys.argv[1]))
    elif len(sys.argv)==3 and sys.argv[2]=="--queued":
        exercise(UUID(sys.argv[1]),queued=True)
    else:
        raise RuntimeError("Expected trial [--queued], --complete trial sha256, --verify archive trial sha256 or --deliver trial sha256 inbox")
