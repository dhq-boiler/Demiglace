"""Start with an empty installation root and only OS directories in PATH."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import subprocess
import ssl
import unittest
from uuid import UUID

from zipfile import ZipFile
from urllib.parse import urlsplit
from windows_kit_portable import DIST, inventory


class DistributionInventory(unittest.TestCase):
    def build(self, names):
        archive = BytesIO()
        with ZipFile(archive, "w") as written:
            for name in names:
                written.writestr(name, name.encode("ascii"))
        with ZipFile(archive) as opened:
            return inventory(opened)

    def test_digests_paths_and_sizes_match_extracted_bytes_regardless_of_order(self):
        names = ["runner/kit_start.py", "python/Lib/a.py", "artifacts/sample.zip"]
        lines = [f"{sha256(n.encode('ascii')).hexdigest()} {len(n)} {n}\n" for n in names]
        self.assertEqual(self.build(names), "".join(sorted(lines)))
        self.assertEqual(self.build(names), self.build(reversed(names)))

    def test_empty_case_collisions_non_package_and_ambiguous_paths_are_rejected(self):
        for names in ([], ["ops/run.py","ops/Run.py"], ["device.bin"], ["ops/../runner/run.py"],
                      ["python/./tool"], ["ops/a./file"], ["runner//entry"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.build(names)

    def test_raw_noncanonical_separator_cannot_be_hidden_by_zipfile_normalization(self):
        archive = BytesIO()
        with ZipFile(archive, "w") as written:
            written.writestr("ops/check.py", b"sample")
        # On Windows writestr itself replaces backslashes before it creates the ZIP.
        raw = archive.getvalue().replace(b"ops/check.py", br"ops\check.py")
        with ZipFile(BytesIO(raw)) as opened:
            self.assertEqual(opened.infolist()[0].orig_filename, r"ops\check.py")
            with self.assertRaises(ValueError):
                inventory(opened)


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


def exercise_installed_files(target, env, folder):
    import _winapi
    from contextlib import contextmanager

    def verify(*args, reason=None):
        result = subprocess.run([target/"Run.exe", *args], stdin=subprocess.DEVNULL, cwd=folder,
            env=env, timeout=20, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert b"Traceback" not in result.stdout and str(folder).encode() not in result.stdout
        assert "再生依頼を最大".encode() not in result.stdout
        if reason:
            assert result.returncode and reason.encode() in result.stdout, result.stdout
        else:
            assert not result.returncode and b"PASS Windows Kit verification" in result.stdout, result.stdout

    @contextmanager
    def removed(path):
        saved = folder/"removed"
        path.rename(saved)
        try:
            yield
        finally:
            saved.rename(path)

    @contextmanager
    def changed(path):
        original = path.read_bytes()
        try:
            path.write_bytes(original[:-1]+bytes([original[-1]^1]))
            yield
        finally:
            path.write_bytes(original)

    verify("--verify-only")
    for name in ("runner/kit_start.py", "python/python.exe", "device.bin", "artifacts/kit-diagnostics/Fixture.pdb"):
        with removed(target/name):
            verify(reason="不足")
    for name in ("ops/windows_kit_capture.py", "python/python311._pth", "python/python.exe",
                 "ops/guest_fixture.py", "ops/aws_recorder.py", "artifacts/kit-diagnostics/Fixture.zip"):
        with changed(target/name):
            verify(reason="一致しません")
    extra = target/"ops/extra.txt"
    extra.touch(exist_ok=False)
    try:
        verify("--check", reason="配布対象外")
    finally:
        extra.unlink()
    with removed(target/"runner"):
        _winapi.CreateJunction(str(folder/"removed"),str(target/"runner"))
        try:
            verify("--verify-only",reason="リンク")
        finally:
            (target/"runner").rmdir()
    print("PASS installed launcher checks missing files, same-size changes, extras and junction before Python",flush=True)
    for name, reason in [("server.txt","接続先"),("server.pem","接続先"),("device.bin","登録情報")]:
        with changed(target/name):
            verify("--verify-only",reason=reason)
    verify("--verify-only")
    print("PASS registered origin, certificate and protected identity checked offline; intact profile reusable",flush=True)


def exercise_install_recovery(script, env, folder, api, project):
    import _winapi
    import time
    import psutil

    profile = folder/"interrupted"
    profile.mkdir()
    settings = dict(cwd=folder, env=dict(env, LOCALAPPDATA=str(profile)),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    work = profile/"Demiglace/kit-install-v1"
    stage = work/"client"
    target = work.parent/"WindowsKit"
    def devices():
        return {row["id"] for row in api(project+"/devices")}

    def start(interrupt):
        code = api(project+"/devices/code", "POST")["code"]
        with subprocess.Popen([script, "--pair-only"], stdin=subprocess.PIPE, **settings) as proc:
            try:
                proc.stdin.write((code+"\n").encode())
                proc.stdin.close()
                deadline = time.monotonic()+120
                while proc.poll() is None and time.monotonic() < deadline:
                    children = psutil.Process(proc.pid).children()
                    if stage.is_dir() and any(p.name().lower()=="tar.exe" for p in children):
                        break
                    time.sleep(.01)
                else:
                    raise AssertionError("extraction did not start")
                if interrupt:
                    proc.kill()
                else:
                    target.mkdir()
                    (target/"mine").write_bytes(b"existing")
                assert proc.wait(timeout=120) != 0
                output = proc.stdout.read()
                assert code.encode() not in output
                if interrupt:
                    assert not psutil.wait_procs(children, timeout=10)[1]
                else:
                    assert b"--resume-install" in output and b"Paired " in output
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)

    def resume(expected, mode="--resume-install"):
        result = subprocess.run([script, mode], input=b"", timeout=30, **settings)
        assert result.returncode != 0 and expected.encode() in result.stdout, result.stdout
        assert b"Paired " not in result.stdout and b"Traceback" not in result.stdout

    before = devices()
    start(True)
    assert devices()==before and (work/"kit.zip").is_file() and (work/"release").is_file()
    foreign = folder/"unrelated"
    foreign.mkdir()
    (foreign/"keep").write_bytes(b"unrelated")
    link = stage/"linked"
    _winapi.CreateJunction(str(foreign), str(link))
    try:
        resume("配布対象外")
        assert (foreign/"keep").read_bytes()==b"unrelated" and (work/"kit.zip").is_file()
    finally:
        link.rmdir()
    with (work/"kit.zip").open("r+b"):
        resume("使用中")
    resume("一時ファイルを削除")
    assert not work.exists() and not target.exists() and devices()==before
    print("PASS killed during extraction, child stopped, locked and foreign files protected, partial install removed",flush=True)

    start(False)
    enrolled = devices()
    assert enrolled > before and len(enrolled)==len(before)+1
    assert (target/"mine").read_bytes()==b"existing" and not (work/"kit.zip").exists()
    target.rename(profile/"occupied")
    identity = stage/"device.bin"
    saved = identity.read_bytes()
    resume("--resume-install", "--pair-only")
    identity.rename(profile/"missing")
    try:
        resume("登録状況")
    finally:
        (profile/"missing").rename(identity)
    for name, reason in [("Run.exe","一致しません"), ("server.pem","一致しません"),
                         ("server.txt","一致しません"), ("device.bin","登録情報"),
                         ("runner/kit_start.py","一致しません")]:
        path = stage/name
        original = path.read_bytes()
        try:
            path.write_bytes(original[:-1]+bytes([original[-1]^1]))
            resume(reason)
            assert not target.exists()
        finally:
            path.write_bytes(original)
    assert identity.read_bytes()==saved and devices()==enrolled
    result = subprocess.run([script, "--resume-install"], stdin=subprocess.DEVNULL, timeout=30, **settings)
    assert result.returncode==0 and b"PASS Windows Kit verification" in result.stdout, result.stdout
    assert b"Paired " not in result.stdout and not work.exists()
    assert (target/"device.bin").read_bytes()==saved and devices()==enrolled
    resume("登録済み")
    assert subprocess.run([target/"Run.exe", "--verify-only"], stdin=subprocess.DEVNULL,
                          timeout=30, **settings).returncode==0
    assert (profile/"occupied/mine").read_bytes()==b"existing"
    print("PASS occupied target preserved, incomplete or changed registration held, verified offline resume without reenrollment",flush=True)
    device, = enrolled-before
    def seen():
        row, = (r for r in api(project+"/devices") if r["id"]==device)
        return row["seen"]
    assert seen() is None
    check = subprocess.run([target/"Run.exe", "--check"], stdin=subprocess.DEVNULL,
                           timeout=150, **settings)
    assert check.returncode==0 and b"PASS portable device signed probe" in check.stdout, check.stdout
    assert seen() and devices()==enrolled and not work.exists()
    assert (target/"device.bin").read_bytes()==saved
    print("PASS signed probe confirmed by Web for the same recovered device identity",flush=True)


def portable_environment(profile):
    system = Path(os.environ["SystemRoot"])/"System32"
    shell = system/"WindowsPowerShell/v1.0/powershell.exe"
    env = dict(os.environ, LOCALAPPDATA=str(profile), PSModulePath=str(shell.parent/"Modules"),
               PATH=os.pathsep.join(map(str,(system,system.parent,shell.parent))))
    for key in list(env):
        if key.upper().startswith(("PYTHON","DOTNET_","VIRTUAL_ENV","CARGO","RUST")):
            del env[key]
    return env


def install(server, cert, api, project, folder):
    profile = folder/"empty local data"
    profile.mkdir()
    env = portable_environment(profile)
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
    if os.getenv("DG_INSTALL_ONLY")=="1" and os.getenv("DG_KIT_INSTALL_RECOVERY")=="1":
        exercise_install_recovery(script, env, folder, api, project)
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
    exercise_installed_files(target, env, folder)
    assert (target/"device.bin").read_bytes()==saved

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
    subprocess.run([target/"Run.exe","--check"],
                   cwd=folder,env=env,check=True,timeout=150)
    assert not list(trials.iterdir())
    print("PASS portable recovery after interrupted trial",flush=True)
    pending = profile/"Demiglace"/f"pending-{device}.bin"

    def launch(interrupt=False, resume=False, *, once=False, cancel=None):
        command = [target/"Run.exe","--once"] if once else [target/"Run.exe"]
        if interrupt or cancel is not None:
            import psutil
            import time
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, cwd=folder, env=env) as proc:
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
                        if cancel is not None:
                            start = time.monotonic()
                            cancel()
                            assert proc.wait(timeout=15)==0
                            assert not psutil.wait_procs(children,timeout=5)[1]
                            assert not pending.exists() and not list(trials.iterdir())
                            print(f"PASS active capture cancelled and descendants stopped in {time.monotonic()-start:.2f}s",
                                  flush=True)
                            return frames.parent.parent.name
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
            subprocess.run([target/"Run.exe","--once"],
                           cwd=folder,env=env,check=True,timeout=90)
            assert not pending.exists() and not list(trials.iterdir())
            return
        result = subprocess.run(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                cwd=folder,env=env,timeout=390)
        rows = result.stdout.decode("utf8",errors="replace").splitlines()
        for row in rows:
            print(row,flush=True)
        assert not list(trials.iterdir()) and not pending.exists()
        result.check_returncode()
        matches = [row.split() for row in rows if row.startswith("PASS Windows Kit ")]
        assert len(matches)==(1 if once else 2)
        return {m[3]:m[4] for m in matches}
    return dict(device=str(device)), launch
