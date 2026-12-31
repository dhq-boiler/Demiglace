"""Device-side, fixed Windows Kit only. No server-supplied commands or paths."""
import ctypes
from hashlib import file_digest, sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from uuid import UUID

import guest_fixture
from aws_transfer import collect
from windows_kit_receive import CAPTURE_BYTES, DIGEST, MIB, REPLAY_BYTES, SIZE, extract, receive
from visual_studio import Lease, LeaseInactive, require_desktop, run_once
from windows_kit_capture import PlaybackStopped, check_playback, run_capture
from windows_kit_workspace import (
    CleanupPending, _exclusive, _plain, available_bytes, recover, report_failure, trial_base, workspace,
)
from windows_probe import protect

ARCHIVE = Path(__file__).resolve().parents[1]/"artifacts"/f"windows-kit-{DIGEST[:12]}.zip"
DIAGNOSTICS = ARCHIVE.parent/"kit-diagnostics"
VARIANTS = {"ResetFixture / "+name: name for name in ("Original", "Fixed", "Exit")}
CAPTURE = """from os import environ
from pathlib import Path
from uuid import UUID
from sys import argv
from aws_recorder import record
record(Path.cwd(),35,attempt=UUID(argv[1]),variant=environ["DG_KIT_VARIANT"],agent=True)
"""
DIAGNOSTIC_CAPTURE = """from os import environ
from pathlib import Path
from uuid import UUID
from sys import argv
import guest_fixture
from guest_recorder import record
record(Path.cwd(),35,attempt=UUID(argv[1]),variant=environ["DG_KIT_VARIANT"],agent=True,
       payload=guest_fixture.load(Path.cwd()/"diagnostics"))
"""


class KitPreflightError(RuntimeError):
    pass


class KitReceiptError(RuntimeError):
    def __init__(self):
        super().__init__("録画と保管先の原本を照合できません。試行履歴で録画の保存状況とサーバーの対応版を確認してください。")


def verify_vault(lease, batch, movie, digest, size):
    status = lease.send("status", windowsKit=True)
    run = status.get("run")
    if (status.get("recordingStored") is not True or status.get("state") != "active"
            or status.get("batchId") != batch or not isinstance(run, dict) or run.get("id") != lease.run
            or run.get("deviceId") != lease.state["device"] or run.get("phase") != "collecting"):
        raise KitReceiptError()
    receipt = status.get("recordingReceipt")
    expected = dict(run=lease.run, sha256=digest, bytes=size, durationMs=movie["durationMs"], stepMs=movie["stepMs"])
    if (not isinstance(receipt, dict) or receipt.get("reason")!=movie.get("reason")
            or any(type(receipt.get(k)) is not type(v) or receipt[k] != v for k, v in expected.items())):
        raise KitReceiptError()


def require_space(path, required):
    try:
        available = available_bytes(path)
    except OSError as error:
        raise KitPreflightError("作業先の空き容量を確認できません。保存先のアクセス権を確認してください。") from error
    if available < required:
        raise KitPreflightError(
            f"作業先の空き容量が不足しています。必要 {(required + MIB - 1) // MIB} MiB、"
            f"空き {available // MIB} MiB。空き容量を確保してから再実行してください。")


def diagnostic_files():
    try:
        _plain(DIAGNOSTICS, True)
        package = guest_fixture.load(DIAGNOSTICS)
        guest_fixture.check_package(*package)
        return package
    except (OSError, ValueError) as error:
        raise KitPreflightError("診断用の検体またはシンボルが一致しません。Windows Kit を再取得してください。") from error


def stage_diagnostics(root):
    archive, symbols = diagnostic_files()
    try:
        payload = root/"diagnostics"
        payload.mkdir()
        # The original kit remains byte-identical for previously published recipes.
        files = {payload/"Fixture.zip": archive, payload/"Fixture.pdb": symbols}
        for source, dest in (("aws_recorder.py","guest_recorder.py"),("guest_fixture.py","guest_fixture.py"),
                             ("guest_render.py","guest_render.py")):
            files[root/"ops"/dest] = guest_fixture.read_file(Path(__file__).with_name(source),64*1024)
        for file, data in files.items():
            with file.open("xb") as stream:
                stream.write(data)
            if guest_fixture.read_file(file,len(data))!=data:
                raise ValueError("Failed to stage diagnostics")
        guest_fixture.check_package(*guest_fixture.load(payload))
    except (OSError,ValueError) as error:
        raise KitPreflightError("診断用のファイルを配置できません。作業先と空き容量を確認してください。") from error


def preflight(*, verify=False):
    symbols = None
    if os.path.lexists(DIAGNOSTICS):
        diagnostic_files()
        symbols = guest_fixture.SYMBOLS
    require_space(trial_base(), REPLAY_BYTES + (MIB if symbols else 0))
    try:
        if _plain(ARCHIVE, False).st_size != SIZE:
            raise ValueError("Wrong size")
        if verify:
            with ARCHIVE.open("rb") as source:
                if file_digest(source, "sha256").hexdigest() != DIGEST:
                    raise ValueError("Wrong digest")
    except (OSError, ValueError) as error:
        raise KitPreflightError("Windows Kit を照合できません。配布版のファイルを確認してください。") from error
    return symbols


def capture_environment(root):
    env = {k:v for k,v in os.environ.items() if k.upper() in (
        "SYSTEMROOT", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "SYSTEMDRIVE", "COMSPEC")}
    env.update(TMP=str(root), TEMP=str(root), DOTNET_ROOT=str(root/"dotnet"),
               DOTNET_ROOT_X64=str(root/"dotnet"), DOTNET_MULTILEVEL_LOOKUP="0", DOTNET_CLI_TELEMETRY_OPTOUT="1",
               PATH=os.pathsep.join(map(str, (root/"python", root/"media", root/"dotnet",
                                              Path(os.environ["SystemRoot"])/"System32"))))
    return env


def record(root, attempt, lease, lock, expected_build, variant, *, diagnostics=False):
    def check():
        check_playback(lease.done)

    check()
    extra = MIB if diagnostics else 0
    require_space(root, REPLAY_BYTES + extra)
    try:
        with ARCHIVE.open("rb") as source:
            receive(source, root/"kit.zip", check=check)
        extract(root/"kit.zip", root, check=check)
    except (OSError, ValueError) as error:
        raise KitPreflightError("Windows Kit の展開に失敗しました。配布版と空き容量を確認してください。") from error
    (root/"kit.zip").unlink()
    if diagnostics:
        stage_diagnostics(root)
        hashes = guest_fixture.FILES.copy()
    else:
        subject = root/"experiments/replay-poc/Fixture/bin/Release/net10.0-windows/publish"
        hashes = {path.name: sha256(path.read_bytes()).hexdigest() for path in subject.iterdir()}
    if not expected_build or expected_build != hashes.get("Fixture.dll"):
        raise KitPreflightError("検体のビルドが再生手順と一致しません。手順の版と配布版を確認してください。")
    require_space(root, CAPTURE_BYTES + extra)
    env = dict(capture_environment(root), DG_KIT_VARIANT=variant)
    check()
    lease.guard()
    require_desktop()
    try:
        lease.send("restored")
    except HTTPError as error:
        if error.code == 409 and lease.send("status")["state"] == "stopping":
            raise PlaybackStopped() from error
        raise
    run_capture(lock, root/"python/python.exe", DIAGNOSTIC_CAPTURE if diagnostics else CAPTURE, attempt,
                env=env, cwd=root, timeout=50, stop=lease.done)
    check()
    return json.loads((root/"steps.json").read_bytes()), (root/"capture.mp4").read_bytes(), hashes


def pending_path(state):
    return trial_base().parent/f"pending-{UUID(state['device'])}.bin"


def cleared(attempt):
    root = trial_base()/attempt.hex
    for path in (root, root.with_suffix(".lease")):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        return False
    return True


def reconcile(client, state):
    recover()
    path = pending_path(state)
    try:
        _plain(path, False)
    except FileNotFoundError:
        return
    with _exclusive(path, False) as file:
        recovered = resolve_pending(client, state, json.loads(protect(file.read(), True)))
    path.unlink()
    if "run" in recovered:
        print("Recovered Windows Kit", recovered["run"]["id"], flush=True)
    return recovered


def trial_reply(lease, batch, status):
    run = status["run"]
    if (status["batchId"], run["id"], run["deviceId"]) != (batch, lease.run, lease.state["device"]):
        raise ValueError("Unexpected trial")
    return run


def resolve_pending(client, state, data):
    if data["server"] != client.server or data["device"] != state["device"]:
        raise ValueError("Wrong recovery target")
    lease = Lease(client, state)
    lease.lease = str(UUID(data["lease"]))
    if data.get("claiming") is True:
        status = lease.send("resolveClaim", windowsKit=True)
        if status == {"unclaimed": True}:
            return status
        data["run"] = status["run"]["id"]
        data["batch"] = status["batchId"]
        if data.get("continueBatch") and data["continueBatch"] != data["batch"]:
            raise ValueError("Unexpected continuation")
    else:
        status = None
    lease.run = str(UUID(data["run"]))
    if not cleared(UUID(lease.run)):
        raise RuntimeError("Trial cleanup pending")
    if status is None:
        status = lease.send("status")
    run = trial_reply(lease, data["batch"], status)
    lease.sequence = len(run["events"])-1
    proof = data.get("movie", data.get("layoutMovie"))
    if (proof is not None and run["phase"] == "collecting" and status["state"] == "active"
            and status.get("recordingStored") is True):
        # A committed upload can outlive the controller. Never upload or re-run on recovery.
        verify_vault(lease, data["batch"], proof, proof["sha256"], proof["bytes"])
        collected = lease.send("collected", windowsKit=True, recordingDigest=proof["sha256"])
        run = trial_reply(lease, data["batch"], collected)
        if run["phase"] != "cleanup" or run["collection"] != "collected":
            raise KitReceiptError()
    if run["phase"] not in ("cleanup", "finished"):
        lease.send("stopped" if status["state"]=="stopping" else "failed")
    if run["phase"] != "finished":
        status = lease.send("released")
        run = trial_reply(lease, data["batch"], status)
    if run["phase"] != "finished" or run["cleanup"] != "released":
        raise RuntimeError("Unconfirmed cleanup")
    return status


def persist(path, data, *, replace=False):
    temp = path.with_suffix(".writing")
    # Only the device lock owner can replace a staging file left before publication.
    if os.path.lexists(temp):
        _plain(temp, False)
        temp.unlink()
    with _exclusive(temp, True) as file:
        file.write(protect(json.dumps(data).encode()))
        file.flush()
        os.fsync(file.fileno())
    if replace:
        temp.replace(path)
    else:
        temp.rename(path)


def persist_movie(lease, batch, movie, digest, size):
    # Keep only what the vault must prove on restart, never a second copy of the video.
    proof = dict(sha256=digest, bytes=size, durationMs=movie["durationMs"], stepMs=movie["stepMs"])
    if movie.get("reason") is not None:
        proof["reason"] = movie["reason"]
    persist(pending_path(lease.state), dict(server=lease.client.server, device=lease.state["device"],
            lease=lease.lease, batch=batch, run=lease.run, movie=proof), replace=True)


def claim(lease, batch):
    symbols = preflight()
    capabilities = {"kitSymbols":symbols} if symbols else {}
    return claim_trial(lease, batch, windowsKit=True, supportsVariants=True, **capabilities)


def claim_trial(lease, batch, **capabilities):
    path = pending_path(lease.state)
    data = dict(server=lease.client.server, device=lease.state["device"], lease=lease.lease)
    persist(path, dict(data, claiming=True, continueBatch=batch))
    job = lease.send("claim", continueBatch=batch, **capabilities)
    if job.get("idle") is True:
        path.unlink()
    else:
        persist(path, dict(data, batch=job["batchId"], run=job["run"]["id"]), replace=True)
    return job


def _finish_trial(lease, attempt):
    try:
        clean = cleared(attempt)
    except (OSError, ValueError) as error:
        # Skipping finish would leave the renewal thread running after a failed inspection.
        report_failure(attempt.hex, "check", error)
        clean = False
    try:
        return lease.finish(clean), clean
    except (OSError, HTTPException, json.JSONDecodeError) as error:
        report_failure(attempt.hex, "finish", error)
        raise


def execute(lease, job):
    path = pending_path(lease.state)
    lease.run = job["run"]["id"]
    attempt = UUID(lease.run)
    lease.renew_seconds = 1
    lease.thread.start()
    stopped = False
    uploading = uncertain = False
    try:
        recipe = job["version"]["recipe"]
        variant = VARIANTS.get(recipe.get("restore"))
        if variant is None:
            raise KitPreflightError("Windows Kit の録画サンプルを確認してください。")
        env = recipe["environment"]
        diagnostics = env["fixtureHash"] == guest_fixture.ARTIFACT
        if diagnostics and (variant=="Exit" or env["buildHash"]!=guest_fixture.FILES["Fixture.dll"]):
            raise KitPreflightError("診断用の検体と手順の版が一致しません。")
        if ((not diagnostics and env["fixtureHash"] != DIGEST) or not env["recording"] or job.get("agent")
                or env["dpi"] != ctypes.windll.user32.GetDpiForSystem()):
            raise KitPreflightError("再生条件が一致しません。Windows Kit の版、録画設定と画面の拡大率を確認してください。")
        with workspace(attempt) as (root, lock):
            info, clip, hashes = record(root, attempt, lease, lock, env["buildHash"], variant, diagnostics=diagnostics)
        lease.guard()

        def send(action, sequence, **fields):
            nonlocal uploading
            if sequence != lease.sequence+1:
                raise ValueError("Dispatch out of order")
            if action == "recording":
                persist_movie(lease, job["batchId"], fields["movie"], info["sha256"], len(clip))
                uploading = True
            if action != "collected":
                return lease.send(action, **fields)
            try:
                return lease.send(action, windowsKit=True, recordingDigest=info["sha256"])
            except HTTPError as error:
                if error.code == 409:
                    raise KitReceiptError() from error
                raise

        def verify(movie, digest):
            verify_vault(lease, job["batchId"], movie, digest, len(clip))

        collect(send, info, clip, attempt, variant, hashes, env, verify, collect_partial=True)
        uploading = False
        print("PASS Windows Kit", attempt, info["sha256"])
    except (PlaybackStopped, LeaseInactive):
        stopped = True
    except (OSError, HTTPException, json.JSONDecodeError) as error:
        if not uploading or (isinstance(error, HTTPError) and error.code < 500):
            raise
        uncertain = True
    finally:
        if uncertain:
            # finish() would mark an acknowledged recording as missing before checking the receipt.
            lease.done.set()
            lease.thread.join()
            result = reconcile(lease.client, lease.state)
            if not result or "run" not in result:
                raise KitReceiptError()
            clean = True
        else:
            result, clean = _finish_trial(lease, attempt)
        run = trial_reply(lease, job["batchId"], result)
        released = run["phase"] == "finished" and run["cleanup"] == "released"
        if released and clean and not uncertain:
            path.unlink()
    if not clean:
        raise CleanupPending("試行領域の回収を確認できません。次回起動時に再確認します。")
    if stopped:
        if not released or result["state"] != "cancelled":
            raise PlaybackStopped()
        print("再生を取り消し、作業領域を回収しました。", flush=True)
    if uncertain and run["collection"] != "collected":
        raise KitReceiptError()
    return result["state"]


def device_lock(state):
    guard = pending_path(state).with_suffix(".lock")
    try:
        return _exclusive(guard, True)
    except FileExistsError:
        _plain(guard, False)
        return _exclusive(guard, False)


def run_kit(client, state, wait):
    with device_lock(state):
        if reconcile(client, state):
            print("復旧処理を終了しました。新しい予約は取得していません。", flush=True)
            return
        preflight(verify=True)
        return run_once(client, state, wait, kit=execute, kit_claim=claim)
