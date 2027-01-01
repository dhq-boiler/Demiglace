"""Local, synthetic WPF evidence for an Azure rehearsal. No cloud SDK or screen capture."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from uuid import UUID

from PIL import Image

from aws_trial.package_guest import INPUTS, ROOT
from aws_trial.wpf_movie import COUNT, LIMIT, SIZE, profile, unpack_video
from guest_fixture import read_file
from replay_media import playback

STEPS = ("covered", "before", "invoked", "observed", "end")
FILES = {"Guest.dll", "Guest.pdb", "Guest.runtimeconfig.json", "Guest.deps.json"}
EXPECTED_FAULT = dict(method="SaveDraft", exception="InvalidOperationException", count=1)


def require(value, reason):
    if not value:
        raise ValueError(reason)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def write_once(path, data):
    with path.open("xb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())


def build(folder):
    for name, expected in INPUTS.items():
        content = read_file(ROOT / "experiments" / name, 64 * 1024)
        require(sha256(content).hexdigest() == expected, "Unreviewed WPF source")
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        write_once(target, content)
    require((folder / "aws-guest/WpfMovie.b64").read_bytes() == b64encode(profile()) + b"\n",
            "Unexpected recording format")
    out = folder / "out"
    subprocess.run(["dotnet", "publish", "aws-guest/Guest.csproj", "-c", "Release", "-r", "win-x64",
                    "--self-contained", "false", "--source", str(Path.home() / ".nuget/packages"),
                    "-p:UseAppHost=false", "-p:UseSharedCompilation=false", "-p:NuGetAudit=false",
                    "-p:EnableSourceLink=false", "-p:EmbedAllSources=false", "-p:DebugType=portable",
                    f"-p:PathMap={folder}=/fixture", "-o", out, "--nologo", "-v:q"],
                   cwd=folder, check=True, timeout=150)
    return out, identify(out)


def identify(out):
    require({p.name for p in out.iterdir()} == FILES, "Unexpected guest files")
    files = {name: read_file(out / name, 2**20) for name in FILES}
    symbols = json.loads(subprocess.check_output(
        ["pwsh", "-NoProfile", "-NonInteractive", "-File", ROOT / "ops/Test-GuestSymbols.ps1",
         "-Directory", out, "-AzureMovie"], stderr=subprocess.PIPE, timeout=30))
    generated = "/fixture/aws-guest/obj/Release/net10.0-windows/win-x64/"
    for name in (".NETCoreApp,Version=v10.0.AssemblyAttributes.cs", "Guest.AssemblyInfo.cs"):
        require(symbols.pop(generated + name, None), "Missing generated WPF document")
    require(symbols == {"/fixture/" + k: v for k, v in INPUTS.items() if k.endswith(".cs")},
            "Guest symbols do not match the reviewed source")
    for data in files.values():
        for private in (str(ROOT), str(Path.home()), str(out.parent)):
            require(all(private.lower().encode(enc) not in data.lower() for enc in ("utf-8", "utf-16le")),
                    "Local path in WPF payload")
    pdb = files.pop("Guest.pdb")
    package = {name: sha256(data).hexdigest() for name, data in files.items()}
    return dict(Artifact=sha256(encode(package)).hexdigest(), Symbols=sha256(pdb).hexdigest(),
                Recipe=sha256(encode(INPUTS)).hexdigest())


def unique(pairs):
    require(len(pairs) == len(dict(pairs)), "Duplicate property in receipt")
    return dict(pairs)


def extract(work, attempt):
    names = {f"{n}.png" for n in range(4)} | {"steps.json", "progress.bin", "capture.mp4.gz"}
    require({p.name for p in work.iterdir()} == names, "Missing or unexpected guest evidence")
    require(read_file(work / "progress.bin", 37) == UUID(attempt).hex.encode() + b"ERSVF",
            "Different trial or missing SaveDraft exception")
    steps = json.loads(read_file(work / "steps.json", 512), object_pairs_hook=unique)
    require(type(steps) is dict and steps.keys() == set(STEPS), "Unexpected timing fields")
    frames = []
    for i in range(4):
        with Image.open(BytesIO(read_file(work / f"{i}.png", 65536)), formats=["PNG"]) as frame:
            require(frame.size == (360, 216) and not frame.is_animated, "Unexpected WPF frame")
            rgb = frame.convert("RGB")
        # The magenta occluder has the same window title. It must never enter the movie.
        require(not any(r > 240 and g < 30 and b > 240 for r, g, b in rgb.getdata()),
                "Occluder in capture")
        frames.append(rgb)
    area = (0, 0, 360, 180)
    require(frames[0].crop(area).tobytes() == frames[1].crop(area).tobytes() and
            min(frames[0].crop((0, 76, 360, 104)).convert("L").getextrema()) < 130 and
            len({frame.crop((0, 180, 360, 212)).tobytes() for frame in frames}) == 4,
            "Blank, overlaid or repeated WPF frame")
    video = b64encode(read_file(work / "capture.mp4.gz", LIMIT)).decode("ascii")
    clip, movie = unpack_video(video, steps, frames)
    return clip, dict(steps=steps, movie=movie, fault=EXPECTED_FAULT)


def protect(out, work, archive, binding, *, withhold=False):
    require(identify(out) == binding["kit"], "Guest release changed before start")
    work.mkdir()
    proc = subprocess.run(["dotnet", out / "Guest.dll", UUID(binding["attempt"]).hex], cwd=work,
                          capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=40)
    require(proc.returncode == 0, f"Synthetic guest stopped ({proc.returncode:08X})")
    clip, evidence = extract(work, binding["attempt"])
    if withhold:
        return None
    receipt = encode(dict(simulationOnly=True, binding=binding, **evidence))
    archive.mkdir()
    write_once(archive / "capture.mp4", clip)
    write_once(archive / "evidence.json", receipt)
    pin = sha256(receipt).hexdigest()
    read_archive(archive, binding, pin, decode=False)
    return pin


def read_archive(archive, binding, pin, *, decode):
    raw = read_file(archive / "evidence.json", 4096)
    require(sha256(raw).hexdigest() == pin, "Changed recording receipt")
    receipt = json.loads(raw, object_pairs_hook=unique)
    require(receipt["simulationOnly"] is True and encode(receipt["binding"]) == encode(binding),
            "Different trial or release")
    require(encode(receipt["fault"]) == encode(EXPECTED_FAULT), "Unexpected WPF fault")
    clip = read_file(archive / "capture.mp4", SIZE)
    movie = receipt["movie"]
    require(len(clip) == SIZE and sha256(clip).hexdigest() == movie["sha256"] and
            movie["stepMs"] == receipt["steps"]["invoked"] and movie["frames"] == COUNT and
            movie["durationMs"] == receipt["steps"]["end"], "Changed recording")
    if decode:
        require(playback(clip, movie["durationMs"], frames=COUNT) == COUNT, "Incomplete replay")
    return receipt
