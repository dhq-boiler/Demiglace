"""Exercise the bundled WPF sample offscreen. Never claim a job or issue a recorder receipt."""
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from uuid import UUID, uuid4

import guest_fixture as guest

ROOT = Path(__file__).resolve().parents[1]
SIZE = (552, 300)
TICK_MS = 40
OUTCOMES = {"Original":"保存失敗  ·  Draft title is empty.", "Fixed":"保存完了  ·  無題"}


def validate_layout(data, attempt, variant):
    if (not isinstance(attempt,UUID) or not attempt.int or variant not in OUTCOMES
            or type(data) is not dict or set(data)!={
                "attempt","variant","mode","actions","epoch","invoked","observed","times","outcome"}
            or data["attempt"]!=str(attempt) or data["variant"]!=variant or data["mode"]!="offscreen"
            or data["actions"]!=["ResetFixture","SaveFixture"] or data["outcome"]!=OUTCOMES[variant]
            or type(data["epoch"]) is not str or datetime.fromisoformat(data["epoch"]).utcoffset()!=timedelta(0)):
        raise ValueError("Unexpected WPF layout result")
    times = data["times"]
    if (type(times) is not list or len(times)!=13
            or any(type(t) is not int for t in [*times,data["invoked"],data["observed"]])
            or times[0]!=0 or times[1]!=data["invoked"] or times[1]<300
            or times[-1]!=data["observed"] or times[-1]>10000
            or any(b-a<TICK_MS for a,b in zip(times,times[1:-1])) or times[-1]<=times[-2]):
        raise ValueError("Unexpected WPF frame times")


def encode(subject, movie, times, *, media=ROOT/"media", check_frame=None, lock=None):
    from PIL import Image, ImageChops, ImageStat
    if check_frame is None:
        from guest_recorder import check_frame

    names = [f"frame{i:02d}.png" for i in range(len(times))]
    if {path.name for path in subject.glob("frame*.png")}!=set(names):
        raise ValueError("Missing or unexpected WPF frame")
    # Quantize against one clock, so rounding never accumulates across the progress steps.
    ticks = [t//TICK_MS for t in times]
    ticks.append(ticks[-1]+1000//TICK_MS)
    frames, images = [], []
    for i,name in enumerate(names):
        png = guest.read_file(subject/name,128*1024)
        with Image.open(BytesIO(png),formats=["PNG"]) as image:
            if image.size!=SIZE:
                raise ValueError("Unexpected WPF frame size")
            rgb = image.convert("RGB")
        check_frame(rgb)
        if images and not ImageChops.difference(images[-1],rgb).getbbox():
            raise ValueError("Unchanged WPF frame")
        images.append(rgb)
        frames.extend([png]*(ticks[i+1]-ticks[i]))
    def media_output(args, *, timeout, data=None):
        options = dict(timeout=timeout, input=data, stdout=subprocess.PIPE)
        if data is None:
            options["stdin"] = subprocess.DEVNULL
        if lock is None:
            return subprocess.run(args, check=True, **options).stdout
        from windows_kit_workspace import run_child
        return run_child(lock, args, **options)

    ffmpeg = [media/"ffmpeg.exe","-nostdin","-v","error","-xerror"]
    media_output([*ffmpeg,"-n","-f","image2pipe","-framerate","25","-c:v","png","-i","pipe:0",
                    "-an","-c:v","libx264","-bf","0","-pix_fmt","yuv420p","-movflags","+faststart",movie],
                 data=b"".join(frames),timeout=15)
    digest = sha256(guest.read_file(movie,1048576)).hexdigest()
    probe = media_output([media/"ffprobe.exe","-v","error","-of","json","-show_entries",
        "stream=codec_name,width,height,nb_frames,duration",movie],timeout=10)
    stream, = json.loads(probe)["streams"]
    duration = len(frames)*TICK_MS
    if (stream["codec_name"]!="h264" or (stream["width"],stream["height"])!=SIZE
            or int(stream["nb_frames"])!=len(frames) or round(float(stream["duration"])*1000)!=duration):
        raise ValueError("Unexpected WPF movie")
    # Check the decoded pixels at the seek point and at the end, not just the MP4 header.
    indices = [0,1,6,12]
    selection = "+".join(f"eq(n\\,{ticks[i]})" for i in indices)
    decoded = media_output([*ffmpeg,"-i",movie,"-vf","select="+selection,"-fps_mode","passthrough",
        "-pix_fmt","rgb24","-f","rawvideo","pipe:1"],timeout=10)
    stride = SIZE[0]*SIZE[1]*3
    if len(decoded)!=len(indices)*stride:
        raise ValueError("Missing WPF video samples")
    for j,index in enumerate(indices):
        actual = Image.frombytes("RGB",SIZE,decoded[j*stride:(j+1)*stride])
        errors = {k:max(ImageStat.Stat(ImageChops.difference(actual,images[k])).mean) for k in indices}
        if errors[index]>4 or errors[index]>=min(e for k,e in errors.items() if k!=index):
            raise ValueError("WPF image and decoded frame differ")
    return duration,digest


def render(folder,attempt,variant,payload):
    from guest_recorder import prepare_subject

    if not isinstance(attempt,UUID) or not attempt.int or variant not in OUTCOMES:
        raise ValueError("Unknown trial")
    subject = folder/"subject"
    hashes = prepare_subject(subject,attempt,variant,payload)
    subprocess.run([ROOT/"dotnet/dotnet.exe",subject/"Fixture.dll","--check-layout"],cwd=subject,
                   stdin=subprocess.DEVNULL,check=True,timeout=15)
    report = json.loads(guest.read_file(subject/"layout.json",2048))
    validate_layout(report,attempt,variant)
    outcome,elapsed = guest.read_file(subject/(attempt.hex+".txt"),256).decode("utf-8").splitlines()
    if outcome!=report["outcome"] or not 0<int(elapsed)<=report["observed"]:
        raise ValueError("WPF result mismatch")
    trace = guest.observation(subject,attempt,variant)
    duration,digest = encode(subject,folder/"capture.mp4",report["times"])
    return dict(report,hashes=hashes,exception=trace,durationMs=duration,sha256=digest)


def check():
    payload = guest.load(ROOT/"diagnostics")
    for variant in OUTCOMES:
        folder = ROOT/variant
        folder.mkdir()
        render(folder,uuid4(),variant,payload)
