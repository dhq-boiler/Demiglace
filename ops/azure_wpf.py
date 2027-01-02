"""Local, synthetic WPF evidence for an Azure rehearsal. No cloud SDK or screen capture."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from itertools import accumulate
import json
import os
from pathlib import Path
import stat
from struct import unpack_from
import subprocess
from uuid import UUID

from PIL import Image

from aws_trial.package_guest import INPUTS, ROOT
from aws_trial.wpf_movie import COUNT, LIMIT, SIZE, TIMES, header, profile, unpack_video
from guest_fixture import read_file
from replay_media import playback

STEPS = ("covered", "before", "invoked", "observed", "end")
FILES = {"Guest.dll", "Guest.pdb", "Guest.runtimeconfig.json", "Guest.deps.json"}
DESKTOP_VERSION = "10.0.16"
DESKTOP_FRAMEWORKS = ("Microsoft.NETCore.App", "Microsoft.WindowsDesktop.App")
DESKTOP_FILES = 239
DESKTOP_PAYLOAD = "a126f94c4e8b8e2199bb30e37db1561185e39885714fe8d39626aa674a8cdaf5"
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


def build(folder, *, self_contained=False):
    folder = folder.absolute()
    for name, expected in INPUTS.items():
        content = read_file(ROOT / "experiments" / name, 64 * 1024)
        require(sha256(content).hexdigest() == expected, "Unreviewed WPF source")
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        write_once(target, content)
    require((folder / "aws-guest/WpfMovie.b64").read_bytes() == b64encode(profile()) + b"\n",
            "Unexpected recording format")
    out = folder / "out"
    host = ([f"-p:RuntimeFrameworkVersion={DESKTOP_VERSION}", "-p:UseAppHost=true",
             "-p:AppHostDotNetSearch=AppLocal", "-p:SatelliteResourceLanguages=en"]
            if self_contained else ["-p:UseAppHost=false"])
    subprocess.run(["dotnet", "publish", "aws-guest/Guest.csproj", "-c", "Release", "-r", "win-x64",
                    "--self-contained", str(self_contained).lower(),
                    "--source", str(Path.home() / ".nuget/packages"), *host,
                    "-p:UseSharedCompilation=false", "-p:NuGetAudit=false",
                    "-p:EnableSourceLink=false", "-p:EmbedAllSources=false", "-p:DebugType=portable",
                    f"-p:PathMap={folder}=/fixture", "-o", out, "--nologo", "-v:q"],
                   cwd=folder, check=True, timeout=150,
                   env=dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1",
                            DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="true"))
    return out, identify(out)


def identify(out):
    return _identify(out)[0]


def _identify(out):
    entry = out.lstat()
    require(stat.S_ISDIR(entry.st_mode) and
            not (getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
            "Expected a regular guest directory")
    names = {p.name for p in out.iterdir()}
    bundled = names != FILES
    app = FILES | {"Guest.exe"} if bundled else FILES
    runtime = names - app
    require(app <= names and (not bundled or len(runtime) == DESKTOP_FILES and
            all(name.endswith(".dll") or name == "createdump.exe" for name in runtime)),
            "Unexpected guest files")
    markers = (str(ROOT), str(Path.home()), str(out.absolute().parent))
    if bundled:
        markers += ("C:\\Users\\", "BEGIN PRIVATE KEY", "aws_secret_access_key=")
    private = {form.lower().encode(enc) for path in markers
               for form in (path, path.replace("\\", "/")) for enc in ("utf-8", "utf-16le")}
    package = {}
    for name in names:
        data = read_file(out / name, 2**25 if name in runtime else 2**20)
        lower = data.lower()
        require(not any(marker in lower for marker in private), "Local path or secret in WPF payload")
        package[name] = sha256(data).hexdigest()
        if name == "Guest.exe":
            pe = int.from_bytes(data[60:64], "little")
            require(data.startswith(b"MZ") and data[pe:pe+6] == b"PE\0\0\x64\x86",
                    "Expected a win-x64 guest apphost")
        if name == "Guest.runtimeconfig.json":
            options = json.loads(data, object_pairs_hook=unique)["runtimeOptions"]
            if bundled:
                frameworks = [dict(name=framework, version=DESKTOP_VERSION) for framework in DESKTOP_FRAMEWORKS]
                require(options.get("tfm") == "net10.0" and options.get("includedFrameworks") == frameworks and
                        "framework" not in options and "frameworks" not in options and
                        "additionalProbingPaths" not in options, "Unexpected bundled desktop framework")
            else:
                require("includedFrameworks" not in options, "Missing bundled desktop runtime")
    if bundled:
        # The release's own deps file cannot vouch for the runtime files beside it.
        require(sha256(encode({name: package[name] for name in runtime})).hexdigest() == DESKTOP_PAYLOAD,
                "Bundled desktop runtime content mismatch")
    symbols = json.loads(subprocess.check_output(
        ["pwsh", "-NoProfile", "-NonInteractive", "-File", ROOT / "ops/Test-GuestSymbols.ps1",
         "-Directory", out, "-AzureMovie"], stderr=subprocess.PIPE, timeout=30))
    generated = "/fixture/aws-guest/obj/Release/net10.0-windows/win-x64/"
    for name in (".NETCoreApp,Version=v10.0.AssemblyAttributes.cs", "Guest.AssemblyInfo.cs"):
        require(symbols.pop(generated + name, None), "Missing generated WPF document")
    require(symbols == {"/fixture/" + k: v for k, v in INPUTS.items() if k.endswith(".cs")},
            "Guest symbols do not match the reviewed source")
    pdb = package.pop("Guest.pdb")
    kit = dict(Artifact=sha256(encode(package)).hexdigest(), Symbols=pdb,
               Recipe=sha256(encode(INPUTS)).hexdigest())
    return kit, bundled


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
    out = out.absolute()
    kit, bundled = _identify(out)
    require(kit == binding["kit"], "Guest release changed before start")
    command = ["dotnet", out / "Guest.dll"]
    env = None
    if bundled:
        command = [out / "Guest.exe"]
        # A shared runtime, inherited profiler or credentials must not play a part in this rehearsal.
        # Without ProgramData some display drivers put their own files in the evidence directory.
        allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA",
                   "APPDATA", "PROGRAMDATA"}
        env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
        env["DOTNET_DISABLE_GUI_ERRORS"] = "1"
    work.mkdir()
    proc = subprocess.run([*command, UUID(binding["attempt"]).hex], cwd=work, env=env,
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


def check_movie(clip, steps, movie):
    # The guest supplies both the receipt and its digest. The MP4 clock must corroborate the milestones.
    require(type(steps) is dict and steps.keys() == set(STEPS) and all(type(t) is int for t in steps.values()),
            "Unexpected recording milestones")
    require(len(clip) == SIZE, "Changed recording size")
    deltas = [unpack_from(">I", clip, TIMES + i*8)[0] for i in range(COUNT)]
    require(min(deltas) > 0 and sum(deltas) <= 30000 and clip.startswith(header(deltas)),
            "Changed recording profile")
    ticks = list(accumulate(deltas, initial=0))
    require(ticks[2::2] == [steps[k] for k in ("covered", "before", "observed", "end")] and
            ticks[5] < steps["invoked"] <= ticks[6], "Changed recording milestones")
    expected = dict(sha256=sha256(clip).hexdigest(), durationMs=ticks[-1], frames=COUNT, stepMs=steps["invoked"])
    require(encode(movie) == encode(expected), "Changed recording")


def read_archive(archive, binding, pin, *, decode):
    raw = read_file(archive / "evidence.json", 4096)
    require(sha256(raw).hexdigest() == pin, "Changed recording receipt")
    receipt = json.loads(raw, object_pairs_hook=unique)
    require(type(receipt) is dict and receipt.keys() == {"simulationOnly", "binding", "fault", "movie", "steps"},
            "Unexpected receipt format")
    require(receipt["simulationOnly"] is True and encode(receipt["binding"]) == encode(binding),
            "Different trial or release")
    require(encode(receipt["fault"]) == encode(EXPECTED_FAULT), "Unexpected WPF fault")
    clip = read_file(archive / "capture.mp4", SIZE)
    movie = receipt["movie"]
    check_movie(clip, receipt["steps"], movie)
    if decode:
        require(playback(clip, movie["durationMs"], frames=COUNT) == COUNT, "Incomplete replay")
    return receipt
