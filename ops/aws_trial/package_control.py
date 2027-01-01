"""Build reproducible owner inputs. No AWS account, profile, login or network connection is used."""

import argparse
import json
import shutil
from hashlib import sha256
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from authority import canonical, require
from control_stack import STAGING_BUCKET, build, private_bucket, validate

HERE = Path(__file__).resolve().parent
MODULES = (
    "authority.py",
    "automation.py",
    "build_stack.py",
    "guest.ps1",
    "guest_stages.py",
    "handlers.py",
    "launch.py",
    "operator_trial.py",
    "quote.py",
    "trial_cloud.py",
    "trial_stack.py",
    "trial_storage.py",
    "watch.py",
    "wpf_movie.py",
)
PARENTS = ("aws_rates.py", "aws_total.py")


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def wheels(folder):
    pins = {}
    for line in (HERE / "control-requirements.txt").read_text(encoding="ascii").splitlines():
        label, checksum = line.split(" --hash=sha256:")
        pins[checksum] = label
    for file in sorted(folder.glob("*.whl")):
        require(pins.pop(file_hash(file), None), "unapproved-wheel")
        yield file
    require(not pins, "missing-wheel")


def add(z, name, data):
    path = PurePosixPath(name)
    require(
        not path.is_absolute()
        and ".." not in path.parts
        and "\\" not in name
        and ":" not in name
        and name not in z.namelist()
        and not name.endswith(".pth"),
        "package-path",
    )
    member = ZipInfo(name)
    member.create_system = 3
    member.external_attr = 0o100644 << 16
    z.writestr(member, data, compress_type=ZIP_DEFLATED, compresslevel=6)


def assemble(folder, output):
    with ZipFile(output, "x") as z:
        for name in MODULES + PARENTS:
            base = HERE if name in MODULES else HERE.parent
            add(z, name, (base / name).read_bytes().replace(b"\r\n", b"\n"))
        for file in wheels(folder):
            with ZipFile(file) as wheel:
                for member in sorted(wheel.namelist()):
                    if not member.endswith("/"):
                        add(z, member, wheel.read(member))
        require(sum(i.file_size for i in z.infolist()) < 250 * 1024**2, "package-size")


def package(spec, kit, folder, destination):
    validate(spec)
    require(kit.stat().st_size == spec["size"] and file_hash(kit) == spec["kit"], "unapproved-kit")
    destination.mkdir(parents=True, exist_ok=False)
    zipped = destination / "control.zip"
    assemble(folder, zipped)
    stack = build(spec, file_hash(zipped))
    seed = {
        "Resources": {
            "Artifacts": dict(
                private_bucket(STAGING_BUCKET + spec["account"]),
                DeletionPolicy="Retain",
                UpdateReplacePolicy="Retain",
            )
        }
    }
    for name, data in (("control.json", stack), ("seed.json", seed), ("spec.json", spec)):
        (destination / name).write_text(canonical(data), encoding="ascii")
    shutil.copyfile(kit, destination / "fixture.zip")
    shutil.copyfile(HERE / "owner.py", destination / "owner.py")
    files = {p.name: file_hash(p) for p in sorted(destination.iterdir())}
    listing = destination / "checksums.json"
    listing.write_text(canonical(files), encoding="ascii")
    return file_hash(listing)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("kit", type=Path)
    parser.add_argument("wheels", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(
        "checksums.json SHA256",
        package(json.loads(args.spec.read_text(encoding="utf8")), args.kit, args.wheels, args.output),
    )
