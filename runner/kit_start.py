"""Pair the portable runner once, or wait for a single Windows Kit batch."""
import json
import os
from hashlib import sha256
from http.client import HTTPException
import subprocess
from threading import Event
from windows_kit_workspace import CleanupPending, recover, run_child, workspace
from windows_kit_capture import PlaybackStopped, run_capture
from pathlib import Path
import sys
from uuid import UUID

from device import Runner
from windows_kit_runner import (ARCHIVE, KitPreflightError, KitReceiptError, capture_environment,
                                preflight, run_kit, stage_diagnostics)
from windows_kit_receive import extract, receive
import windows_probe as win

ROOT = Path(__file__).resolve().parents[1]


def check_tools():
    preflight()
    with workspace() as (root, lock):
        with ARCHIVE.open("rb") as source:
            receive(source,root/"kit.zip")
        extract(root/"kit.zip",root)
        env = capture_environment(root)
        def run(tool,*args):
            return run_child(lock,[root/tool,*args],stdout=subprocess.PIPE,cwd=root,env=env,timeout=30,stdin=subprocess.DEVNULL)
        run_capture(lock, root/"python/python.exe", "import aws_recorder; from PIL import Image, ImageChops",
                    UUID(int=0), cwd=root, env=env, stop=Event(), timeout=30)
        print("PASS portable recording job", flush=True)
        versions=run("dotnet/dotnet.exe","--list-runtimes")
        for runtime in ("NETCore","AspNetCore","WindowsDesktop"):
            if f"Microsoft.{runtime}.App 10.0.16 ".encode() not in versions:
                raise RuntimeError("Missing .NET runtime")
        stage_diagnostics(root)
        run_capture(lock, root/"python/python.exe", "from guest_render import check; check()",
                    UUID(int=0), cwd=root, env=env, stop=Event(), timeout=75)
        print("PASS offscreen WPF Original and Fixed, symbols, MP4 encoding and decoding", flush=True)
    print("PASS bundled Python, Pillow, .NET and H264",flush=True)


def registration(identity, server, certificate):
    try:
        state = json.loads(win.protect(identity.read_bytes(), True))
        UUID(state["device"])
        if not state["key"]:
            raise ValueError()
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise KitPreflightError("端末の登録情報を確認できません。登録したユーザーと導入先を確認してください。") from error
    if state.get("server") != server or state.get("certificate") != certificate:
        raise KitPreflightError("登録時の接続先または証明書と一致しません。管理者に確認してください。")
    return state


def main():
    identity = ROOT/"device.bin"
    try:
        server = (ROOT/"server.txt").read_bytes().decode("ascii")
        certificate = sha256((ROOT/"server.pem").read_bytes()).hexdigest()
    except (OSError, UnicodeError) as error:
        raise KitPreflightError("接続先または証明書を確認できません。") from error
    if sys.argv[1:] == ["pair"]:
        if identity.exists():
            raise FileExistsError("Already paired")
        client = Runner(server,str(ROOT/"server.pem"))
        code = sys.stdin.readline(80).strip()
        pending = ROOT.parent/"enrolling.bin"
        def persist(state):
            state["certificate"] = certificate
            data = win.protect(json.dumps(state).encode())
            with pending.open("xb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
        try:
            state = client.enroll("Windows Kit",code,before_enroll=persist)
            pending.rename(identity)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise KitPreflightError("登録結果を保存できません。端末の登録状況を確認してください。") from error
        print("Paired",UUID(state["device"]),flush=True)
        return
    if sys.argv[1:] == ["confirm"]:
        state = registration(ROOT.parent/"enrolling.bin", server, certificate)
        try:
            Runner(server,str(ROOT/"server.pem")).confirm_enrollment(state)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise KitPreflightError("有効な登録を確認できません。端末の登録状況を確認してください。") from error
        print("PASS Windows Kit enrollment confirmed",flush=True)
        return
    state = registration(identity, server, certificate)
    if sys.argv[1:] == ["verify"]:
        print("PASS Windows Kit verification", flush=True)
        return
    client = Runner(server,str(ROOT/"server.pem"))
    if sys.argv[1:] in (["layout"], ["layout-once"]):
        from guest_vault import run_portable
        wait = 600 if sys.argv[1] == "layout" else 0
        print("合成 WPF の画面外描画を検証します。デスクトップは録画しません。", flush=True)
        run_portable(client, state, wait)
        return
    if sys.argv[1:] == ["check"]:
        recover()
        response = client.send("probe",client.sign(state,"fixture",[]))
        if response["mode"] not in ("idle","preflight"):
            raise ValueError("Unexpected preflight state")
        print("PASS portable device signed probe",flush=True)
        check_tools()
    elif sys.argv[1:] in ([],["once"]):
        problem = win.desktop_problem()
        if problem:
            recover()
            print(problem+"再生依頼は取得していません。操作できる状態で Run.exe を開いてください。",flush=True)
            raise SystemExit(20)
        if not sys.argv[1:]:
            print("再生依頼を最大10分間待ちます。",flush=True)
        try:
            run_kit(client,state,0 if sys.argv[1:] else 600)
        except (OSError, HTTPException, json.JSONDecodeError) as error:
            # An unhandled traceback would expose the local paths and URLs omitted from diagnostics.
            raise SystemExit(f"録画処理で通信またはファイル操作に失敗しました（{type(error).__name__}）。"
                             "接続と試行履歴を確認してください。") from None
    else:
        raise ValueError("Unknown action")


if __name__=="__main__":
    try:
        main()
    except (KitPreflightError, KitReceiptError, PlaybackStopped, CleanupPending) as error:
        print(error, flush=True)
        raise SystemExit(20)
