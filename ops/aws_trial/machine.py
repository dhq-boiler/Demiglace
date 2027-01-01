"""Trusted local bridge for #50 and #54. Sync only reconnects to a previously journaled job."""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import boto3
from authority import SHA, WINDOW, Refused, canonical, fields, identifier, number, require
from automation import STOP_EARLY
from botocore.config import Config
from guest_stages import DIAGNOSTICS, STAGES, diagnostic_text, valid_projection

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from replay_media import playback

REGION = "ap-northeast-1"
ROOT = Path.home() / ".demiglace-aws-auto"
SCRIPT = Path(__file__).resolve().parents[1] / "self-work.ps1"
CONFIG = Config(
    retries={"total_max_attempts": 1},
    connect_timeout=5,
    read_timeout=30,
    ignore_configured_endpoint_urls=True,
)
PHASES = {
    "booked",
    "planning",
    "creating",
    "armed",
    "preflight",
    "watching",
    "draining",
    "preserving",
    "sealed",
    "deleting",
    "verified",
    "closed",
}
OUTCOME = {
    "observed": "合成WPFの操作証跡を確認",
    "guest-failed": "合成WPFの失敗記録を確認",
    "unconfirmed": "操作未判定",
}
PREFLIGHT_FAILURES = {
    "occupied": "試行前に対象資源が存在。",
    "foreign-interface": "試行用ネットワークで想定外の接続を検出。",
    "recovery-policy": "回収権限と対象範囲の一致を確認できず。",
    "preflight-timeout": "起動前検査の期限（10分）に到達。",
    "preflight-error": "起動前の処理でエラーが発生。",
}
for step, label in (
    ("inventory", "残存資源の確認"),
    ("recovery-simulation", "回収権限の検査（SimulatePrincipalPolicy）"),
    ("recovery-assume", "監視役から回収役への切り替え（AssumeRole）"),
    ("launch-assume", "起動役への切り替え（AssumeRole）"),
):
    PREFLIGHT_FAILURES[step + "-denied"] = label + "が拒否されたため、起動前に停止。"
    PREFLIGHT_FAILURES[step + "-unavailable"] = label + "で一時障害が発生し、起動前に停止。"
    PREFLIGHT_FAILURES[step + "-error"] = label + "でエラーが発生したため、起動前に停止。"


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def identity(info):
    fields(info, "Request", "Machine", "Profile", "Anchor", "Release")
    match = re.fullmatch(r"arn:aws:iam::([0-9]{12}):role/DG50-Control-Machine", info["Machine"])
    require(match and re.fullmatch(SHA, info["Release"]), "machine")
    account = match[1]
    require(
        info["Request"] == f"arn:aws:lambda:{REGION}:{account}:function:DG50-Control-Request", "requester"
    )
    for key, kind in (("Profile", "profile"), ("Anchor", "trust-anchor")):
        require(
            re.fullmatch(
                f"arn:aws:rolesanywhere:{REGION}:{account}:{kind}/"
                r"[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}",
                info[key],
            ),
            "issuer",
        )
    return account


def authenticate(info, files):
    account = identity(info)
    fields(files, "helper", "sha256", "certificate", "privateKey")
    helper, cert, key = (Path(files[k]) for k in ("helper", "certificate", "privateKey"))
    require(
        all(p.is_absolute() and p.is_file() and not p.is_symlink() for p in (helper, cert, key))
        and helper.suffix.lower() not in (".bat", ".cmd")
        and sha256(helper.read_bytes()).hexdigest() == files["sha256"],
        "signer",
    )
    if os.name == "posix":
        require(key.stat().st_mode & 0o077 == 0 and key.stat().st_uid == os.geteuid(), "key-permissions")
    # A default credential chain can silently select the human operator or a different AWS application.
    clean = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "LANG")
    }
    proc = subprocess.run(
        [
            str(helper),
            "credential-process",
            "--certificate",
            str(cert),
            "--private-key",
            str(key),
            "--trust-anchor-arn",
            info["Anchor"],
            "--profile-arn",
            info["Profile"],
            "--role-arn",
            info["Machine"],
            "--session-duration",
            "900",
            "--region",
            REGION,
        ],
        capture_output=True,
        env=clean,
        stdin=subprocess.DEVNULL,
        timeout=25,
        check=False,
    )
    require(proc.returncode == 0, "certificate")
    data = json.loads(proc.stdout)
    exp = datetime.fromisoformat(data["Expiration"])
    require(
        data["Version"] == 1
        and exp.tzinfo
        and 90 < exp.timestamp() - time.time() <= 930
        and all(data.get(k) for k in ("AccessKeyId", "SecretAccessKey", "SessionToken")),
        "session",
    )
    session = boto3.Session(
        aws_access_key_id=data["AccessKeyId"],
        aws_secret_access_key=data["SecretAccessKey"],
        aws_session_token=data["SessionToken"],
        region_name=REGION,
    )
    sts = session.client("sts", config=CONFIG).get_caller_identity()
    require(
        sts["Account"] == account
        and sts["Arn"].startswith(f"arn:aws:sts::{account}:assumed-role/DG50-Control-Machine/"),
        "identity",
    )
    return session.client("lambda", config=CONFIG), exp.timestamp()


class Agent:
    def __init__(self, info, files):
        identity(info)
        self.info = info
        self.files = files
        self.expires = 0

    def invoke(self, event):
        if self.expires - time.time() < 90:
            self.api, self.expires = authenticate(self.info, self.files)
        reply = self.api.invoke(
            FunctionName=self.info["Request"],
            InvocationType="RequestResponse",
            Payload=canonical(event).encode(),
        )
        require(reply["StatusCode"] == 200 and "FunctionError" not in reply, "response")
        limit = 600000 if event["action"] == "images" else 16384
        with reply["Payload"] as stream:
            raw = stream.read(limit + 1)
        require(0 < len(raw) <= limit, "response-size")
        result = json.loads(raw)
        if "error" in result:
            reason = result["error"]
            raise Refused(reason if re.fullmatch("[a-z-]{1,40}", reason) else "invalid-response")
        if event["action"] == "window":
            if "drillJob" in result:
                fields(result, "grant", "release", "mode", "drillJob")
                identifier(result["drillJob"])
                require(result["mode"] == "wpf", "window")
            else:
                fields(result, "grant", "release", "mode")
            require(
                result["release"] == event["release"] and result["mode"] in ("rehearsal", "wpf"), "window"
            )
            identifier(result["grant"])
            return result
        require(
            all(event[k] == result[k] for k in ("grant", "release", "job")) and result.get("phase") in PHASES,
            "mismatched-job",
        )
        require(valid_projection(result), "invalid-diagnostic")
        if result["phase"] == "closed":
            issue = validate_movie(result)
            if issue == 50:
                require(len(raw) <= 400000, "response-size")
        else:
            trial_issue(result)
        if "drill" in result:
            validate_drill(result)
        return result


def validate_drill(row):
    report = row["drill"]
    require(
        row["mode"] == "wpf" and row["number"] == 1 and type(report) is dict
        and type(report.get("abnormal")) is bool
        and report.keys() <= {"abnormal", "discarded", "bound", "verified", "binding", "at", "reason"}
        and all(type(report[k]) is int for k in ("discarded", "bound", "verified", "at") if k in report)
        and (("at" in report) == ("reason" in report))
        and ("reason" not in report or report["reason"] in ("result", "stopped", "safety", "deadline", "other"))
        and ("binding" not in report or isinstance(report["binding"], str) and re.fullmatch(SHA, report["binding"])),
        "invalid-drill",
    )
    return report


def trial_issue(row):
    if "issue" not in row:
        require("movie" not in row and "protectedAt" not in row, "issue")
        return 50
    require(type(row["issue"]) is int and row["issue"] == 54, "issue")
    return 54


def validate_movie(row):
    if trial_issue(row) == 50:
        return 50
    if row.get("verdict") == "unconfirmed":
        # An archived operation without pre-termination protection cannot prove a successful recording.
        require(row.get("mode") == "wpf" and row.get("operation") in ("unconfirmed", "observed")
                and row.get("stage") is None, "movie-outcome")
    if row.get("operation") == "observed":
        require(row.get("mode") == "wpf", "movie")
        movie = row.get("movie")
        fields(movie, "sha256", "durationMs", "frames", "stepMs")
        require(type(movie["sha256"]) is str and re.fullmatch(SHA, movie["sha256"]), "movie")
        duration = number(movie["durationMs"], 1, 30000)
        number(movie["frames"], 8, 8)
        number(movie["stepMs"], 1, duration)
    else:
        require("movie" not in row and row.get("verdict") != "observed", "movie")
    if "protectedAt" in row:
        zeros = row.get("zeros")
        start, deadline, sent, at = (row.get(k) for k in ("start", "deadline", "sent", "protectedAt"))
        require(row.get("operation") == "observed" and row.get("verdict") != "unconfirmed"
                and type(zeros) is list and len(zeros) == 2 and type(zeros[0]) is int
                and all(type(t) is int for t in (start, deadline, sent, at))
                and deadline == start + WINDOW and start <= sent <= at <= zeros[0]
                and at < deadline - STOP_EARLY, "movie-protection")
    elif row.get("verdict") == "observed":
        raise Refused("movie-protection")
    return 54


def verify_playback(clip, steps, movie):
    require(movie["durationMs"] == steps["end"] and movie["stepMs"] == steps["invoked"]
            and sha256(clip).hexdigest() == movie["sha256"], "movie-proof")
    try:
        playback(clip, movie["durationMs"], frames=movie["frames"])
    except (OSError, ValueError):
        raise Refused("movie-playback") from None


def note(row):
    job = identifier(row["job"])
    finished = row["phase"] == "closed"
    require(finished or row.get("hold"), "not-reportable")
    reserve = number(row["charge"], 1, 500)
    total = number(row["monthTotal"], reserve, 3000)
    mode = {"wpf": "合成WPF", "rehearsal": "起動なし予行"}[row["mode"]]
    status = OUTCOME[row["operation"]]
    stage = row.get("stage")
    if row["operation"] == "guest-failed":
        require(type(stage) is str and stage in STAGES, "stage")
        status += "（" + stage + "）"
        if stage in DIAGNOSTICS:
            status += " " + DIAGNOSTICS[stage]
    else:
        require(stage is None, "stage")
    proof = row.get("receipt")
    require(proof is None or re.fullmatch(SHA, proof), "receipt")
    if row["operation"] != "unconfirmed":
        require(proof and row.get("sent") and row.get("zeros"), "incomplete-proof")
    issue = validate_movie(row)
    lines = [f"【AWS自動試験・{mode}】#{issue} / {job}", status]
    if row["operation"] == "observed" and row.get("verdict") == "unconfirmed":
        lines.append("VM終了前の証跡保全は未確認。試行の判定は保留。")
    require(valid_projection(row), "invalid-diagnostic")
    if "drill" in row:
        drill = validate_drill(row)
        if drill.get("discarded"):
            lines.append("回収試験のため、起動担当内でEC2の起動成功応答を破棄。")
        if row.get("cancelled") and drill.get("reason") == "stopped":
            lines.append("中断要求を受けて回収を開始。制御プロセス再起動の成否は端末の証跡と照合。")
    if "diagnostic" in row:
        phase = "done" if row["operation"] == "observed" else stage
        lines.append(diagnostic_text(phase, row["diagnostic"]))
    if row.get("dry"):
        lines.append("起動の予行を確認。実機の操作は未判定。")
    elif not row.get("sent") and row.get("fault") in PREFLIGHT_FAILURES:
        lines.append(PREFLIGHT_FAILURES[row["fault"]])
    if not row.get("sent"):
        lines.append("VMの起動要求なし。")
    if row.get("zeros"):
        a, b = row["zeros"]
        require(type(a) is int and type(b) is int and b - a >= 30, "observations")
        lines.append(f"VM等の残存ゼロを{b - a}秒間隔で2回確認。")
    elif row.get("sent"):
        require(not finished, "missing-recovery")
        lines.append("VM等の回収未確認。")
    if not finished:
        lines.append("新規試行を停止中。管理者が台帳と対象資源を照合してください。")
    elif row.get("deleted"):
        lines.append("対象スタックの削除履歴を確認。")
    else:
        require(not row.get("sent") and not row.get("dry"), "missing-deletion")
        lines.append("環境作成前に停止。")
    if row.get("verdict") == "late":
        lines.append("回収込み30分を超過。")
    if proof:
        lines.append("証跡 SHA-256 " + proof)
    if "movie" in row:
        movie = row["movie"]
        lines.append(f"録画 {movie['durationMs']}ms、{movie['frames']}フレーム、操作 {movie['stepMs']}ms。")
        lines.append("録画 SHA-256 " + movie["sha256"])
    if "protectedAt" in row:
        lines.append(f"事前保全時刻 {row['protectedAt']}（Unix秒）。")
    lines.append(
        f"試験枠の確保額 {reserve}円。受付時の月計 {total}円（予約・未精算込み）。実請求は別途照合。"
    )
    return "\n".join(lines)


def record(text):
    issue = "54" if re.match(r"【AWS自動試験・(?:合成WPF|起動なし予行)】#54 / ", text) else "50"
    proc = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(SCRIPT), "Note", issue, "-Text", text],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
        cwd=SCRIPT.parent.parent,
        check=False,
    )
    require(proc.returncode == 0, "report-pending")


@contextmanager
def receipt_lock(stream):
    # A filesystem lock is released on process exit. A sentinel file would block recovery after a crash.
    stream.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        yield
    finally:
        stream.seek(0)
        if os.name == "nt":
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(stream, fcntl.LOCK_UN)


def deliver(folder, job, text):
    marker = folder / (identifier(job) + ".reported")
    value = sha256(text.encode("utf8")).hexdigest().encode("ascii")
    with marker.open("a+b") as stream, receipt_lock(stream):
        if value not in stream.read().splitlines():
            record(text)
            stream.write(b"\n" + value + b"\n")
            stream.flush()
            os.fsync(stream.fileno())


def journal(folder, job, grant, release):
    path = folder / (identifier(job) + ".json")
    request = {"job": job, "grant": identifier(grant), "release": release}
    require(re.fullmatch(SHA, release), "release")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="ascii") as out:
            out.write(canonical(request))
            out.flush()
            os.fsync(out.fileno())
    except FileExistsError:
        require(load(path) == request, "different-job")
    return path


def collect_images(agent, request, row, folder):
    from operator_trial import check_frames

    issue = validate_movie(row)
    filmed = issue == 54
    if filmed:
        require(row.get("phase") == "closed" and row.get("verdict") == "observed", "movie-protection")
        require(type(row.get("receipt")) is str and re.fullmatch(SHA, row["receipt"]), "receipt")
        first, second = row["zeros"]
        require(type(second) is int and type(row.get("deleted")) is int
                and first + 30 <= second <= row["deleted"], "observations")
    message = agent.invoke(dict(request, action="images"))
    require(message.get("receipt") == row["receipt"] and message.get("phase") == "closed"
            and all(message.get(k) == row.get(k) == request[k] for k in ("job", "grant", "release")), "archive")
    require(validate_movie(message) == issue, "issue")
    proof = {"job": request["job"], "receipt": row["receipt"]}
    if filmed:
        keys = ("mode", "operation", "verdict", "start", "deadline", "sent", "zeros", "deleted", "protectedAt", "movie")
        require(all(message.get(k) == row[k] for k in keys), "movie-proof")
        proof.update({k: row[k] for k in ("issue", "movie", "protectedAt")})
    if "diagnostic" in row or "diagnostic" in message:
        require(
            row.get("operation") == "observed" and valid_projection(row)
            and row.get("diagnostic") == message.get("diagnostic"),
            "invalid-diagnostic",
        )
        proof["diagnostic"] = row["diagnostic"]
    data = message["images"]
    image_fields = ("frames", "steps", "video") if filmed else ("frames", "steps")
    fields(data, *image_fields)
    # Revalidate the normalized pixels locally, without asking the service for machine identifiers.
    frames = check_frames(data["steps"], data["frames"])
    files = {
        str(i) + ".png": base64.b64decode(frame, validate=True) for i, frame in enumerate(data["frames"], 1)
    }
    if filmed:
        from wpf_movie import unpack_video

        try:
            clip, summary = unpack_video(data["video"], data["steps"], frames)
        except ValueError:
            raise Refused("movie-content") from None
        require(canonical(summary) == canonical(row["movie"]), "movie-proof")
        verify_playback(clip, data["steps"], row["movie"])
        proof["frameSha256"] = [sha256(raw).hexdigest() for raw in files.values()]
        files["capture.mp4"] = clip
    files["proof.json"] = canonical(dict(proof, steps=data["steps"])).encode()
    directory = folder / identifier(request["job"])
    directory.mkdir(exist_ok=True, mode=0o700)
    require(directory.resolve() == directory.absolute(), "local-conflict")
    for name, raw in files.items():
        path = directory / name
        require(not path.is_symlink(), "local-conflict")
        try:
            with path.open("xb") as out:
                out.write(raw)
                if filmed:
                    out.flush()
                    os.fsync(out.fileno())
        except FileExistsError:
            require(path.is_file() and path.stat().st_size == len(raw) and path.read_bytes() == raw, "local-conflict")


def follow(agent, request, action, report=record, wait=time.sleep, clock=time.monotonic, *, stop_when=None):
    limit = clock() + 2450
    last = None
    while True:
        try:
            row = agent.invoke(dict(request, action=action))
        except Exception as exc:
            if isinstance(exc, Refused) and str(exc) != "check-status":
                raise
            if action == "status" or clock() >= limit:
                raise
            # An interrupted submit may already own a slot. Poll its ID without issuing a new request.
            if action != "stop" or stop_when is not None:
                action = "sync"
            wait(15)
            continue
        if row["phase"] != last:
            print(request["job"], row["phase"], flush=True)
            last = row["phase"]
        if action == "status":
            return row
        if row["phase"] == "closed" or row.get("hold"):
            if report is not None:
                report(note(row))
            return row
        require(clock() < limit, "resume-by-job")
        if stop_when is not None and stop_when(row):
            # The drill journals the decision before sending. A lost reply is followed by sync only.
            action = "stop"
            continue
        action = "sync"
        wait(15)


def prepare(agent, folder, job, requested_grant=None):
    # Never move an interrupted job to a new window, even when the operator issued a replacement.
    path = folder / (identifier(job) + ".json")
    release = agent.info["Release"]
    if not requested_grant:
        if path.exists():
            requested_grant = load(path)["grant"]
        else:
            window = agent.invoke({"action": "window", "release": release})
            require("drillJob" not in window, "drill-scope")
            requested_grant = window["grant"]
    return journal(folder, job, requested_grant, release)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "sync", "status", "stop"])
    parser.add_argument("job", help="stable 32-character lowercase request ID")
    parser.add_argument("--grant", help="optionally require a specific window ID for a new run")
    parser.add_argument("--folder", type=Path, default=ROOT)
    args = parser.parse_args()
    job = identifier(args.job)
    info = load(args.folder / "machine.json")
    agent = Agent(info, load(args.folder / "identity.json"))
    folder = args.folder / "jobs"
    if args.action == "run":
        prepare(agent, folder, job, args.grant)
    request = load(folder / (job + ".json"))
    fields(request, "job", "grant", "release")
    require(request["release"] == info["Release"] and request["job"] == job, "different-release")
    row = follow(
        agent,
        request,
        "submit" if args.action == "run" else args.action,
        report=None,
    )
    if args.action != "status":
        issue = trial_issue(row)
        text = note(row)
        if issue == 50:
            deliver(folder, job, text)
        if row["phase"] == "closed" and row["operation"] == "observed" and (
            issue == 50 or row["verdict"] == "observed"
        ):
            collect_images(agent, request, row, folder)
        if issue == 54:
            deliver(folder, job, text)
    print(canonical(row))
    if row["phase"] != "closed" or row["verdict"] not in ("observed", "dry-run"):
        sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - Never print SDK or signing-helper exception arguments.
        print("HOLD", str(exc) if isinstance(exc, Refused) else type(exc).__name__, file=sys.stderr)
        sys.exit(2)
