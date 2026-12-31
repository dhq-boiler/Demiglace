"""Build a lab-only archive. Never register tasks or request elevation in this test."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from windows_kit import BASE, build
from session_evidence_test import packaged


def preflight_script(archive,digest,*,source=None):
    folder=BASE/"ops/session-kit"
    template=(folder/"preflight.ps1").read_text(encoding="ascii")
    if not re.fullmatch("[0-9a-f]{64}",digest) or archive.name!=f"session-lab-{digest[:12]}.zip":
        raise ValueError("Unexpected preflight inputs")
    source=source or archive
    with ZipFile(source) as package:
        expanded=sum(item.file_size for item in package.infolist())
    for marker,value in {
        "@ARCHIVE_BYTES@":str(source.stat().st_size),
        "@EXPANDED_BYTES@":str(expanded),
        "@DIGEST@":digest,
        "@DESKTOP@":(BASE/"experiments/aws-recorder/DesktopProbe.cs").read_text(encoding="ascii"),
        "@READ_RIGHTS@":(folder/"read-rights.ps1").read_text(encoding="ascii"),
        "@HOST_CHECK@":(folder/"host-check.ps1").read_text(encoding="ascii"),
    }.items():
        if template.count(marker)!=1:
            raise ValueError("Invalid preflight template")
        template=template.replace(marker,value.rstrip())
    script=archive.with_suffix(".ps1")
    script.write_text(template,encoding="ascii",newline="\r\n")
    return script


def exercise(*, evidence_only=False):
    folder = BASE / "artifacts"
    folder.mkdir(exist_ok=True)
    system = Path(os.environ["SystemRoot"]) / "System32"
    shell = system / "WindowsPowerShell/v1.0/powershell.exe"
    env = dict(os.environ, PATH=os.pathsep.join(map(str, (system, system.parent, shell.parent))),
               PSModulePath=str(shell.parent / "Modules"))
    with TemporaryDirectory(dir=folder, prefix="session lab ") as tmp:
        archive = Path(tmp) / "lab.zip"
        digest = build(archive, session_lab=True)
        staging = Path(tmp) / "staging"
        with ZipFile(archive) as zip_file:
            zip_file.extractall(staging)
        script = staging / "ops/aws_session_portable.ps1"

        def probe(reason=None):
            result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-File", script],
                                    cwd=tmp, env=env, timeout=100, capture_output=True)
            if reason:
                if not result.returncode or reason not in result.stderr:
                    raise RuntimeError(result.stderr)
                print("PASS rejected", reason.decode())
                return
            if result.returncode:
                raise RuntimeError(result.stderr.decode("mbcs", errors="replace"))
            status = json.loads(result.stdout)
            if status["RegistrationAttempted"] or status["Ready"] != status["StandardUser"]:
                raise RuntimeError(status)
            print("PASS desktop refusal, task definition and isolated tools", status)

        if not evidence_only:
            probe()
        packaged(staging,env,shell)
        if evidence_only:
            print("PASS synthetic archive only, no desktop preflight or task registration")
            return
        host = staging / "dotnet/dotnet.exe"
        host.write_bytes(b"invalid")
        probe(b"Unexpected or corrupt kit file")
        host.unlink()
        probe(b"Incomplete kit")
        target = folder / f"session-lab-{digest[:12]}.zip"
        archive.replace(target)
        probe=preflight_script(target,digest)
        target.with_name(target.stem+"-probe.ps1").write_bytes(probe.read_bytes())
    print("PASS staging removed", target, digest)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--evidence-only",action="store_true",
                        help="Check the packaged offline receipt and delivery using a temporary kit, without desktop access")
    exercise(evidence_only=parser.parse_args().evidence_only)
