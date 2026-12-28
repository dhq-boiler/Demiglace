"""Build and exercise a local, binary-only x64 Windows guest. No cloud or desktop capture."""
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4
from zipfile import ZipFile

from aws_recorder import check_frame
import guest_fixture as guest
import guest_render
from windows_kit_receive import DIGEST, SIZE

BASE = Path(__file__).resolve().parents[1]
KIT = BASE/"artifacts"/f"windows-kit-{DIGEST[:12]}.zip"
EXE = "Demiglace-Guest.exe"
DATA = "runtime.bin"
IMAGE_SHA256 = "fceb7302ef10f1406cbecb52c8de29ccf522098c0247e0f71ffd13676e251032"
MEDIA = {
    "ffmpeg.exe": "4ecef963223afb07a9be98112ef9dc08a1ebb9bb02065181724d29dfa33fd42f",
    "ffprobe.exe": "adf6085195bf744bfb00f18e4db68716104fca4359b092358985a0ef0147da78",
}
RUNTIME = re.compile(
    r"dotnet/(?:dotnet\.exe|LICENSE\.txt|ThirdPartyNotices\.txt|host/fxr/11\.0\.1/hostfxr\.dll|"
    r"shared/Microsoft\.(?:WindowsDesktop|NETCore)\.App/10\.0\.16/(?:[a-zA-Z-]+/)?"
    r"[A-Za-z0-9_.-]+\.(?:dll|runtimeconfig\.json|deps\.json))")


def runtime_files(source):
    # The all-in-one local kit also contains scripts, media tools and a Python interpreter.
    with source.open("rb") as data:
        if os.fstat(data.fileno()).st_size != SIZE or file_digest(data, "sha256").hexdigest() != DIGEST:
            raise ValueError("Unapproved Windows Kit")
        data.seek(0)
        with ZipFile(data) as kit:
            names = sorted(name for name in kit.namelist() if RUNTIME.fullmatch(name))
            if len(names) != 477 or len({name.lower() for name in names}) != len(names):
                raise ValueError("Unexpected runtime inventory")
            for name in names:
                yield name, kit.read(name)


def package(target, fixture):
    import guest_fixture_build
    with TemporaryDirectory() as tmp:
        staged = Path(tmp)/"subject"
        guest.stage(staged, *guest.load(fixture))
        guest_fixture_build.inspect(staged)
        return assemble(target, staged)


def assemble(target, staged):
    guest.verify(staged)
    files = []
    with target.open("xb") as out:
        def append(name, data):
            files.append(f"{sha256(data).hexdigest()} {len(data)} {name}\n")
            out.write(data)

        for name, content in runtime_files(KIT):
            append(name, content)
        for name in sorted(guest.FILES):
            append("subject/"+name, (staged/name).read_bytes())
    with target.open("rb") as image:
        if file_digest(image, "sha256").hexdigest() != IMAGE_SHA256:
            raise ValueError("Unexpected guest image")
    return "".join(files)


def build(output, fixture):
    output.mkdir()
    with TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        manifest = work/"index"
        manifest.write_text(package(work/DATA, fixture), encoding="ascii", newline="\n")
        # Cargo's dependency paths otherwise expose the build user's profile in panic locations.
        flags = ["-Cstrip=symbols", "-Ctarget-feature=+crt-static", "-Clink-arg=/Brepro"]
        for path in (Path.home(), BASE, work):
            flags.extend(f"--remap-path-prefix={prefix}=/build" for prefix in (str(path), path.as_posix()))
        cache = BASE/"artifacts/guest-native-build"
        env = dict(os.environ, CARGO_TARGET_DIR=str(cache), CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags),
                   GUEST_INDEX=str(manifest), GUEST_SIZE=str((work/DATA).stat().st_size))
        subprocess.run(["cargo", "build", "--release", "--offline", "--locked", "--features", "guest",
                        "--bin", "Demiglace-Guest", "--manifest-path", BASE/"ops/kit-starter/Cargo.toml"],
                       check=True, env=env, timeout=180)
        binary = (cache/"release"/EXE).read_bytes()
        offset = int.from_bytes(binary[60:64], "little")
        if not binary.startswith(b"MZ") or binary[offset:offset+6] != b"PE\0\0\x64\x86":
            raise ValueError("Expected an x64 PE")
        lowered = binary.lower()
        for location in (BASE, Path.home(), work):
            for name in (str(location), location.as_posix()):
                if any(name.lower().encode(enc) in lowered for enc in ("utf-8", "utf-16le")):
                    raise ValueError("Local path in guest launcher")
        (work/EXE).write_bytes(binary)
        for name in (EXE, DATA):
            (work/name).rename(output/name)
    return inventory(output)


def inventory(folder):
    root = folder.lstat()
    if (not stat.S_ISDIR(root.st_mode) or getattr(root,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or set(os.listdir(folder)) != {EXE, DATA}):
        raise ValueError("Unexpected guest package contents")
    result = {}
    for name in (EXE, DATA):
        entry = (folder/name).lstat()
        if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or
                getattr(entry,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("Expected a regular guest package")
        with (folder/name).open("rb") as data:
            result[name] = file_digest(data, "sha256").hexdigest()
    return result


def check_trial(attempt, variant):
    if not isinstance(attempt, UUID) or not attempt.int or variant not in guest_render.OUTCOMES:
        raise ValueError("Invalid offscreen trial")


def execute(folder, pins, attempt, variant, *, cancelled=None, lock=None):
    check_trial(attempt, variant)
    folder = folder.absolute()
    if inventory(folder) != pins or pins[DATA] != IMAGE_SHA256:
        raise ValueError("Unapproved guest binaries")
    with TemporaryDirectory(dir=folder.parent, prefix="guest trial ") as temp:
        system = os.environ["SystemRoot"]
        env = dict(SystemRoot=system, WINDIR=system, PATH=str(Path(system)/"System32"), TMP=temp, TEMP=temp)
        if cancelled and cancelled():
            raise InterruptedError("Trial cancelled")
        command = [folder/EXE, str(attempt), variant]
        options = dict(cwd=folder, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if lock is not None:
            from windows_kit_workspace import locked_process
            process = locked_process(lock, command, **options)
        else:
            process = subprocess.Popen(command, **options)
        with process as proc:
            until = time.monotonic()+60
            try:
                while True:
                    if cancelled and cancelled():
                        raise InterruptedError("Trial cancelled")
                    try:
                        stdout, stderr = proc.communicate(timeout=.25)
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic() >= until:
                            raise TimeoutError("Guest timed out")
            finally:
                if proc.poll() is None:
                    # Killing the launcher first can leave Windows image handles open during cleanup.
                    try:
                        (Path(temp)/f"dg-stop-{attempt}").touch(exist_ok=False)
                        proc.communicate(timeout=10)
                    except (OSError, subprocess.TimeoutExpired):
                        if proc.poll() is None:
                            proc.kill()
                        proc.communicate(timeout=10)
        if any(Path(temp).iterdir()):
            raise RuntimeError("Incomplete guest cleanup")
        if proc.returncode or stderr:
            status = stderr.strip()
            if not re.fullmatch(rb"guest:[a-z-]{1,24}", status):
                status = b"guest:process"
            raise RuntimeError(status.decode("ascii"))
        return stdout


def controller_media(media=None):
    if media is None:
        encoder = shutil.which("ffmpeg.exe")
        if not encoder:
            raise ValueError("Missing controller encoder")
        media = Path(encoder).resolve().parent
    for name, digest in MEDIA.items():
        with (media/name).open("rb") as handle:
            if file_digest(handle, "sha256").hexdigest() != digest:
                raise ValueError("Unapproved controller encoder")
    return media


def receive(reply, attempt, variant, output, *, lock=None, media=None):
    check_trial(attempt, variant)
    if not 32 < len(reply) <= 2**21 or sha256(reply[:-32]).digest() != reply[-32:]:
        raise ValueError("Incomplete or changed guest response")
    stream = BytesIO(reply[:-32])

    def read(limit):
        header = stream.read(4)
        size = int.from_bytes(header, "little")
        if len(header) != 4 or not 0 < size <= limit or len(data := stream.read(size)) != size:
            raise ValueError("Invalid guest output size")
        return data

    report = json.loads(read(2048))
    guest_render.validate_layout(report, attempt, variant)
    outcome, elapsed = read(256).decode("utf-8").splitlines()
    if outcome != report["outcome"] or not 0 < int(elapsed) <= report["observed"]:
        raise ValueError("WPF result mismatch")
    trace = json.loads(read(1024)) if variant == "Original" else None
    guest.validate_trace(trace, attempt, variant)
    media = controller_media(media)
    with TemporaryDirectory(dir=output.parent) as tmp:
        frames = Path(tmp)
        for index in range(13):
            (frames/f"frame{index:02d}.png").write_bytes(read(128*1024))
        if stream.read(1):
            raise ValueError("Unexpected guest output")
        # An encoder or validation failure must never publish a partial movie.
        evidence = frames/"result"
        evidence.mkdir()
        duration, digest = guest_render.encode(frames, evidence/"capture.mp4", report["times"],
                                               media=media, check_frame=check_frame, lock=lock)
        info = dict(report, exception=trace, durationMs=duration, sha256=digest,
                    image=IMAGE_SHA256, build=guest.FILES["Fixture.dll"], symbols=guest.SYMBOLS)
        (evidence/"steps.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        evidence.rename(output)
    return info


def exercise(output):
    import guest_fixture_build
    output.mkdir()
    with TemporaryDirectory(dir=output) as tmp:
        root = Path(tmp)
        guest_fixture_build.build(root/"fixture")
        pins = build(root/"release", root/"fixture")
        print("Local guest pins", pins)
        for variant in guest_render.OUTCOMES:
            attempt = uuid4()
            with TemporaryDirectory(dir=root) as scratch:
                folder = shutil.copytree(root/"release", Path(scratch)/"guest")
                reply = execute(folder, pins, attempt, variant)
            info = receive(reply, attempt, variant, output/variant)
            print("PASS offscreen", variant, attempt, info["outcome"], info["durationMs"], info["sha256"])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    exercise(parser.parse_args().output)
