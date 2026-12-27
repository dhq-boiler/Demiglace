"""Start with an empty installation root and only OS directories in PATH."""
import os
from pathlib import Path
import subprocess
import ssl
from uuid import UUID

from zipfile import ZipFile
from urllib.parse import urlsplit
from windows_kit_portable import DIST


def signed_release(key, starter, archive_digest):
    from hashlib import sha256
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    record = b"Demiglace.WindowsKit.x64.v1\0"+sha256(starter).digest()+bytes.fromhex(archive_digest)
    r,s = utils.decode_dss_signature(key.sign(record, ec.ECDSA(hashes.SHA256())))
    return record + r.to_bytes(32,"big") + s.to_bytes(32,"big")


def synthetic_release(folder, source, starter):
    from hashlib import file_digest
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    release,trust = folder/"test.release",folder/"test.der"
    with source.open("rb") as stream:
        release.write_bytes(signed_release(key,starter.read_bytes(),file_digest(stream,"sha256").hexdigest()))
    trust.write_bytes(key.public_key().public_bytes(serialization.Encoding.DER,
                                                    serialization.PublicFormat.SubjectPublicKeyInfo))
    return release,trust


def install(server, cert, api, project, folder):
    profile = folder/"empty local data"
    profile.mkdir()
    system = Path(os.environ["SystemRoot"])/"System32"
    shell = system/"WindowsPowerShell/v1.0/powershell.exe"
    env = dict(os.environ, LOCALAPPDATA=str(profile), PSModulePath=str(shell.parent/"Modules"),
               PATH=os.pathsep.join(map(str,(system,system.parent,shell.parent))))
    for key in list(env):
        if key.upper().startswith(("PYTHON","DOTNET_","VIRTUAL_ENV")):
            del env[key]
    with ZipFile(folder/"Start-Demiglace.zip") as archive:
        assert sorted(archive.namelist())==["Start-Demiglace.exe","port.txt","server.pem"]
        assert ssl.PEM_cert_to_DER_cert(archive.read("server.pem").decode())==ssl.PEM_cert_to_DER_cert(cert.read_text())
        assert int(archive.read("port.txt"))==urlsplit(server).port
        assert archive.read("Start-Demiglace.exe")==(DIST.parent/"Start-Demiglace.exe").read_bytes()
        archive.extractall(folder/"starter")
    script = folder/"starter/Start-Demiglace.exe"
    target = profile/"Demiglace/WindowsKit"
    def run(code, env=env):
        return subprocess.run([script,"--pair-only"],
                              cwd=folder,env=env,input=(code+"\n").encode(),timeout=240,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    def check_clean():
        assert not list((profile/"Demiglace").glob("kit-install-*"))
    def issue():
        return api(project+"/devices/code","POST")["code"]
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    other = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    for name,change in [
            ("TRUST",lambda b:other), ("TRUST",lambda b:b"invalid"),
            ("RELEASE",lambda b:b[:-1]), ("RELEASE",lambda b:b+b"!"),
            ("RELEASE",lambda b:b[:65]+bytes([b[65]^1])+b[66:]),
            ("RELEASE",lambda b:b[:-1]+bytes([b[-1]^1])),
            ("STARTER",lambda b:b"!"+b[1:])]:
        file = Path(os.environ["DG_KIT_"+name])
        saved = file.read_bytes()
        try:
            file.write_bytes(change(saved))
            api(project+"/devices/starter",expect=409)
        finally:
            file.write_bytes(saved)
    print("PASS foreign signer, malformed key, altered release and substituted starter refused",flush=True)
    # Web の事前検査だけでは、ランチャーと異なる版を誤って署名した場合を検出できない。
    from hashlib import file_digest

    release = Path(os.environ["DG_KIT_RELEASE"])
    signer = Path(os.environ["DG_KIT_TRUST"])
    saved_release, saved_key = release.read_bytes(), signer.read_bytes()
    test_key = ec.generate_private_key(ec.SECP256R1())
    wrong = issue()
    with open(os.environ["DG_KIT_SOURCE"],"r+b",buffering=0) as archive:
        first = archive.read(1)
        try:
            archive.seek(0)
            archive.write(b"!")
            archive.seek(0)
            digest = file_digest(archive,"sha256").hexdigest()
            signer.write_bytes(test_key.public_key().public_bytes(
                serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo))
            release.write_bytes(signed_release(test_key, script.read_bytes(), digest))
            mismatch = run(wrong)
            assert mismatch.returncode and b"Distribution mismatch" in mismatch.stdout and not target.exists()
            check_clean()
            duplicate = run(wrong)
            assert duplicate.returncode and b"403" in duplicate.stdout and not target.exists()
            check_clean()
        finally:
            archive.seek(0)
            archive.write(first)
            signer.write_bytes(saved_key)
            release.write_bytes(saved_release)
    print("PASS launcher rejects signed wrong build and download cannot repeat before enrollment",flush=True)
    old = issue()
    code = issue()
    refused = run(old)
    assert refused.returncode and b"403" in refused.stdout and not target.exists(), refused.stdout
    check_clean()
    print("PASS replaced registration refused",flush=True)
    with open(os.environ["DG_KIT_SOURCE"],"r+b",buffering=0) as fake:
        original = fake.read(1)
        try:
            fake.seek(0)
            fake.write(b"!")
            mismatch = run(code)
            assert mismatch.returncode and b"409" in mismatch.stdout and not target.exists(), mismatch.stdout
            check_clean()
        finally:
            fake.seek(0)
            fake.write(original)
    print("PASS changed ZIP refused by server",flush=True)
    active = code
    with (target.parent/"kit-install.lock").open("rb"):
        blocked = run(active)
        assert blocked.returncode and "進行中".encode() in blocked.stdout
        assert not target.exists() and active.encode() not in blocked.stdout
        check_clean()
    missing = folder/"mock system"/"System32"
    missing.mkdir(parents=True)
    for name in ("curl.exe", "tar.exe"):
        refused = run(active, dict(env, SystemRoot=str(missing.parent)))
        assert refused.returncode and name.encode() in refused.stdout, refused.stdout
        assert active.encode() not in refused.stdout and not target.exists()
        check_clean()
        (missing/name).touch()
    print("PASS parallel install and missing OS tools rejected before download",flush=True)
    result = run(active)
    assert not result.returncode, result.stdout
    check_clean()
    assert active.encode() not in result.stdout
    another = folder/"duplicate profile"
    another.mkdir()
    duplicate = run(active, dict(env, LOCALAPPDATA=str(another)))
    assert duplicate.returncode and b"403" in duplicate.stdout and not (another/"Demiglace/WindowsKit").exists()
    print("PASS original code survived refusal and cannot be used after enrollment",flush=True)
    device = UUID(result.stdout.split(b"Paired ")[1].splitlines()[0].decode())
    assert device.bytes not in (target/"device.bin").read_bytes()
    assert str(device).encode() not in (target/"device.bin").read_bytes()
    saved = (target/"device.bin").read_bytes()
    assert run(active).returncode and (target/"device.bin").read_bytes()==saved
    print("PASS installed, paired and retained device on duplicate install",flush=True)

    crash = """from windows_kit_workspace import workspace
import time
with workspace() as (root, lock):
    (root/'capture.mp4').write_bytes(b'synthetic')
    print(root.name, flush=True)
    time.sleep(60)
"""
    trials = profile/"Demiglace/Trials"
    with subprocess.Popen([target/"python/python.exe","-B","-X","utf8","-c",crash],
                          cwd=folder,env=env,stdout=subprocess.PIPE) as child:
        abandoned = UUID(child.stdout.readline().decode().strip()).hex
        child.kill()
        child.wait(timeout=10)
    assert (trials/abandoned/"capture.mp4").read_bytes()==b"synthetic"
    subprocess.run([target/"python/python.exe","-B","-X","utf8",target/"runner/kit_start.py","check"],
                   cwd=folder,env=env,check=True,timeout=150)
    assert not list(trials.iterdir())
    print("PASS portable recovery after interrupted trial",flush=True)
    pending = profile/"Demiglace"/f"pending-{device}.bin"

    def launch(interrupt=False, resume=False):
        if interrupt:
            import psutil
            import time
            with subprocess.Popen([target/"Run.exe"], stdin=subprocess.DEVNULL, cwd=folder, env=env) as proc:
                try:
                    deadline = time.monotonic()+100
                    while proc.poll() is None and time.monotonic()<deadline:
                        time.sleep(.05)
                        frames = next(trials.glob("*/tmp*/frames.bgra"), None)
                        if not frames:
                            continue
                        children = psutil.Process(proc.pid).children(recursive=True)
                        running = {c.name().lower(): c for c in children}
                        if not {"agent.exe","fixture.exe"} <= running.keys():
                            continue
                        if max(c.io_counters().write_bytes for c in children)<1024**2:
                            continue
                        assert not frames.with_name("timing.json").exists()
                        proc.kill()
                        proc.wait(timeout=10)
                        assert not psutil.wait_procs(children, timeout=10)[1]
                        assert frames.exists() and not frames.with_name("timing.json").exists()
                        assert str(device).encode() not in pending.read_bytes()
                        print("PASS interrupted capture and stopped descendants", flush=True)
                        return frames.parent.parent.name
                    raise AssertionError("No active recording")
                finally:
                    if proc.poll() is None:
                        proc.kill()
        if resume:
            subprocess.run([target/"python/python.exe","-B","-X","utf8",target/"runner/kit_start.py","once"],
                           cwd=folder,env=env,check=True,timeout=90)
            assert not pending.exists() and not list(trials.iterdir())
            return
        result = subprocess.run([target/"Run.exe"],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                cwd=folder,env=env,timeout=390)
        rows = result.stdout.decode("utf8",errors="replace").splitlines()
        for row in rows:
            print(row,flush=True)
        assert not list(trials.iterdir()) and not pending.exists()
        result.check_returncode()
        matches = [row.split() for row in rows if row.startswith("PASS Windows Kit ")]
        assert len(matches)==2
        return {m[3]:m[4] for m in matches}
    return dict(device=str(device)), launch
