"""Local experiment only. The controller cannot supply a process, window or path."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID
from PIL import Image, ImageChops
import hashlib
import json
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]/"experiments"
SUBJECT = ROOT/"replay-poc/Fixture/bin/Release/net10.0-windows/publish"
RECORDER = ROOT/"aws-recorder/bin/Release/net10.0-windows10.0.19041.0/Recorder.exe"
AGENT = ROOT/"aws-agent/bin/Release/net10.0-windows10.0.19041.0/Agent.exe"
QUEUE_MOVIE_BYTES = 1024**2
FILES = ("Fixture.exe", "Fixture.dll", "Original.dll", "Fixed.dll", "Regression.dll",
         "Fixture.deps.json", "Fixture.runtimeconfig.json")


def check_frame(image):
    r,g,b = image.split()
    pink = ImageChops.darker(ImageChops.darker(r,b),ImageChops.invert(g))
    if pink.getextrema()[1] > 190:
        raise ValueError("Overlay contamination")
    low,high = image.convert("L").getextrema()
    if high-low < 80:
        raise ValueError("Blank image")


def prepare_subject(subject, attempt, variant, payload=None):
    if payload is not None:
        from guest_fixture import stage
        hashes = stage(subject,*payload)
    else:
        subject.mkdir()
        hashes = {}
        for name in FILES:
            dest = subject/name
            shutil.copyfile(SUBJECT/name,dest)
            hashes[name] = hashlib.sha256(dest.read_bytes()).hexdigest()
    (subject/"trial.txt").write_text(f"{attempt}\n{variant}\n",encoding="ascii")
    return hashes


def encode_capture(run, video, *, queue_limit):
    def encode(target, *quality):
        run("ffmpeg","-nostdin","-v","error","-f","concat","-i","frames.ffconcat","-an",
            "-vf","pad=ceil(iw/2)*2:ceil(ih/2)*2","-c:v","libx264","-pix_fmt","yuv420p",
            *quality,"-bf","0","-fps_mode","vfr","-movflags","+faststart",target)

    encode(video)
    if queue_limit and video.stat().st_size>QUEUE_MOVIE_BYTES:
        # Reuse the original frames. Replaying the action or truncating the clip would change the evidence.
        smaller=video.with_name("compact.mp4")
        encode(smaller,"-crf","28")
        if smaller.stat().st_size>QUEUE_MOVIE_BYTES:
            raise ValueError("Recording exceeds vault limit")
        smaller.replace(video)


def record(folder, timeout, *, attempt: UUID, variant: str, agent=False, session_zero=False, payload=None,
           queue_limit=False):
    if variant not in ("Original","Fixed","Exit") or not isinstance(attempt, UUID) or not attempt.int:
        raise ValueError("Unknown trial")
    if payload is not None and (not agent or session_zero):
        raise ValueError("Guest diagnostics require an interactive agent")
    limit = time.monotonic()+timeout

    with TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        subject = work/"subject"
        hashes = prepare_subject(subject,attempt,variant,payload)

        def run(*args):
            return subprocess.run(args, cwd=work, check=True, stdout=subprocess.PIPE,
                                  timeout=max(0,limit-time.monotonic())).stdout

        if agent:
            if session_zero:
                run(AGENT,"--interactive",attempt.hex)
                bridge = json.loads((work/"session.json").read_bytes())
                original = (work/"agent.json").read_bytes()
                if (bridge["controller"]!=0 or bridge["desktop"]<=0 or bridge["attempt"]!=str(attempt)
                        or bridge["receipt"]!=hashlib.sha256(original).hexdigest().upper()):
                    raise ValueError("Unexpected desktop binding")
                (folder/"agent.json").write_bytes(original)
            else:
                run(AGENT)
            receipt = json.loads(original if session_zero else (work/"agent.json").read_bytes())
            if (receipt["attempt"]!=str(attempt) or receipt["actions"]!=["ResetFixture","SaveFixture"]
                    or receipt["exitCode"]!=(73 if variant=="Exit" else 0)):
                raise ValueError("Agent receipt mismatch")
            code = receipt["exitCode"]
        else:
            proc = subprocess.Popen([subject/"Fixture.exe"],cwd=subject)
            try:
                run(RECORDER,str(proc.pid))
                code = proc.wait(timeout=1)
                if code != (73 if variant=="Exit" else 0):
                    raise ValueError("Unexpected subject exit")
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=2)

        data = json.loads((work/"timing.json").read_text())
        w,h = data["Width"],data["Height"]
        times = data["Times"]
        start = times[0]
        during = [i for i,t in enumerate(times) if data["invoked"]<=t<data["observed"]]
        if (times!=sorted(times) or len(during)<4 or
                not start<data["invoked"]<data["observed"]<=data["end"] or
                times[-1]>data["end"] or (variant!="Exit" and times[-1]<data["observed"]-100)):
            raise ValueError("Incomplete timing")
        unique = set()
        with (work/"frames.bgra").open("rb") as raw, (work/"frames.ffconcat").open("w",encoding="ascii") as listing:
            for i,t in enumerate(times):
                pixels = raw.read(w*h*4)
                frame = Image.frombytes("RGB",(w,h),pixels,"raw","BGRX")
                check_frame(frame)
                if i in during:
                    unique.add(hashlib.sha256(frame.crop((0,h//3,w,2*h//3)).tobytes()).digest())
                frame.save(work/f"{i}.png")
                end = times[i+1] if i+1<len(times) else data["end"]
                listing.write(f"file '{i}.png'\nduration {max(1,end-t)/1000:.3f}\n")
            listing.write(f"file '{len(times)-1}.png'\n")
            if raw.read(1) or len(unique)<4:
                raise ValueError("Unexpected or frozen capture")

        video = folder/"capture.mp4"
        encode_capture(run,video,queue_limit=queue_limit)
        streams = json.loads(run("ffprobe","-v","error","-show_streams","-of","json",video))["streams"]
        if (len(streams)!=1 or streams[0]["codec_name"]!="h264" or
                abs(float(streams[0]["duration"])-(data["end"]-start)/1000)>.15):
            raise ValueError(f"Recording timing mismatch: expected {(data['end']-start)/1000:.3f}s, "
                             f"got {[s.get('duration') for s in streams]}")
        run("ffmpeg","-nostdin","-v","error","-xerror","-i",video,"-fps_mode","passthrough","decoded%d.png")
        decoded = sorted(work.glob("decoded*.png"),key=lambda p:int(p.stem[7:]))
        if len(decoded)<len(times):
            raise ValueError("Dropped frames")
        progress = []
        for path in decoded:
            with Image.open(path) as frame:
                rgb = frame.convert("RGB")
                check_frame(rgb)
                # Pixel hashes alone could change because of a blinking caret or compression.
                band = rgb.crop((w//50, h*44//100, w*49//50, h*55//100))
                progress.append(sum(count for count,(r,g,b) in band.getcolors(band.width*band.height)
                                    if r<70 and 75<g<180 and abs(g-b)<25))
        changes = sum(b-a>w*h*0.0004 for a,b in zip(progress,progress[1:]))
        if changes < 4:
            raise ValueError("No visible progress under overlay")
        summary = dict(attempt=str(attempt),variant=variant,exitCode=code,hashes=hashes,
                       epoch=data["epoch"],firstFrameMs=start,outcome=data["outcome"],teardownMs=data["teardownMs"],
                       teardownDeferred=data["deferred"],
                       durationMs=round(float(streams[0]["duration"])*1000),
                       frameMs=[t-start for t in times],invokeMs=data["invoked"]-start,
                       observedMs=data["observed"]-start,endMs=data["end"]-start,
                       distinctDuringSave=len(unique),progressUpdates=changes,decoded=len(decoded),
                       sha256=hashlib.sha256(video.read_bytes()).hexdigest())
        if payload is not None:
            from guest_fixture import observation
            summary["exception"] = observation(subject,attempt,variant)
        if agent:
            summary["agent"] = receipt
            if session_zero:
                summary["sessions"] = bridge
        (folder/"steps.json").write_text(json.dumps(summary,indent=2),encoding="utf8")
