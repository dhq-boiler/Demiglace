"""Run a pinned standard-user probe without the development PATH."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from session_kit_test import BASE,preflight_script


def exercise(digest):
    archive=BASE/"artifacts"/f"session-lab-{digest[:12]}.zip"
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=digest:
            raise ValueError("Wrong lab archive")
    system=Path(os.environ["SystemRoot"])/"System32"
    with TemporaryDirectory(prefix="DG User ") as folder:
        root=Path(folder)
        scratch=root/"temp"
        scratch.mkdir()
        sample=root/archive.name
        script=preflight_script(sample,digest,source=archive)
        source=script.read_text(encoding="ascii")
        assert not any(token in source for token in ("-Verb RunAs","RegisterTaskDefinition","LsaAddAccountRights","LsaRemoveAccountRights"))
        shells=[system/"WindowsPowerShell/v1.0/powershell.exe",Path(shutil.which("pwsh.exe"))]
        bindings=set()
        def run(shell,extra="",expected=None):
            env=dict(os.environ,TEMP=str(scratch),TMP=str(scratch),
                     PATH=os.pathsep.join(map(str,[system,system.parent,shell.parent])),
                     PSModulePath=str(shell.parent/"Modules"))
            command="$ErrorActionPreference='Stop'; & $env:DG_SCRIPT "+extra+" | ConvertTo-Json -Compress"
            result=subprocess.run([shell,"-NoProfile","-NonInteractive","-Command",command],
                env=dict(env,DG_SCRIPT=str(script)),cwd=scratch,capture_output=True,timeout=130)
            if list(scratch.glob("dg-probe-*")):
                raise RuntimeError("Probe files remain")
            if expected:
                if result.returncode==0 or expected not in result.stderr:
                    raise RuntimeError(result.stderr)
            else:
                import json
                if result.returncode:
                    raise RuntimeError(result.stderr)
                status=json.loads(result.stdout)
                assert status["KitSpace"]==status["ReplaySpace"]=="sufficient"
                binding=status["LogonBinding"]
                assert len(binding)==64 and bytes.fromhex(binding).hex()==binding
                assert b"S-1-5-" not in result.stdout
                bindings.add(binding)
                assert status["Kit"]==digest[:12] and status["DesktopOwner"] and status["Session"]>0
                assert status["RegistrationAttempted"] is False
                assert status["KitChecked"] is (extra!="-HostOnly")
                assert status["Ready"] is (status["StandardUser"] and status["KitChecked"])
                if not status["KitChecked"]:
                    assert status["Missing"] is None
                if not status["StandardUser"]:
                    assert status["HostCheck"]=="standard-user-required"
                assert all(key in status for key in ("BatchAllow","BatchDeny","RootAddFile"))
            print("PASS",shell.name,extra or expected or "verified archive, isolated preflight and cleanup",flush=True)
        for shell in shells:
            run(shell,"-HostOnly")
            assert not sample.exists()
        sample.write_bytes(b"incomplete")
        for shell in shells:
            run(shell,expected=b"Archive digest mismatch")
            run(shell,"-RegisterForReplay",b"RegisterForReplay")
        shutil.copyfile(archive,sample)
        for shell in shells:
            run(shell)
        assert len(bindings)==1
        print("PASS same logon across shells and probe phases")
        # A previous probe may be pinned by a pending lab run.
        target=archive.with_name(archive.stem+"-probe-"+hashlib.sha256(script.read_bytes()).hexdigest()[:12]+".ps1")
        shutil.copyfile(script,target)
        assert target.read_bytes()==script.read_bytes()
        print("PASS verified script",target.name,hashlib.sha256(target.read_bytes()).hexdigest())


if __name__=="__main__":
    exercise(sys.argv[1])
