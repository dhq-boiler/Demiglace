"""Pair the portable runner once, or wait for a single Windows Kit batch."""
import json
from hashlib import sha256
import os
import subprocess
from threading import Event
from windows_kit_workspace import CleanupPending, recover, run_child, workspace
from windows_kit_capture import PlaybackStopped, run_capture
from pathlib import Path
import sys
from uuid import UUID

from device import Runner
from windows_kit_runner import ARCHIVE, KitPreflightError, KitReceiptError, preflight, run_kit, stage_diagnostics
from windows_kit_receive import extract, receive
import windows_probe as win

ROOT = Path(__file__).resolve().parents[1]


def check_tools():
    preflight()
    with workspace() as (root, lock):
        with ARCHIVE.open("rb") as source:
            receive(source,root/"kit.zip")
        extract(root/"kit.zip",root)
        env = dict(os.environ, DOTNET_ROOT=str(root/"dotnet"), DOTNET_ROOT_X64=str(root/"dotnet"),
                   DOTNET_MULTILEVEL_LOOKUP="0", PATH=str(Path(os.environ["SystemRoot"])/"System32"))
        def run(tool,*args):
            return run_child(lock,[root/tool,*args],stdout=subprocess.PIPE,cwd=root,env=env,timeout=30,stdin=subprocess.DEVNULL)
        run_capture(lock, root/"python/python.exe", "import aws_recorder; from PIL import Image, ImageChops",
                    UUID(int=0), cwd=root, env=env, stop=Event(), timeout=30)
        print("PASS portable recording job", flush=True)
        stage_diagnostics(root)
        run_capture(lock, root/"python/python.exe", """
from pathlib import Path
from uuid import UUID
from sys import argv
import guest_fixture
from guest_recorder import prepare_subject
subject = Path.cwd()/"subject"
prepare_subject(subject,UUID(argv[1]),"Fixed",guest_fixture.load(Path.cwd()/"diagnostics"))
guest_fixture.observation(subject,UUID(argv[1]),"Fixed")
""", UUID(int=1), cwd=root, env=env, stop=Event(), timeout=30)
        print("PASS portable diagnostic fixture and symbols", flush=True)
        versions=run("dotnet/dotnet.exe","--list-runtimes")
        for runtime in ("NETCore","AspNetCore","WindowsDesktop"):
            if f"Microsoft.{runtime}.App 10.0.16 ".encode() not in versions:
                raise RuntimeError("Missing .NET runtime")
        run("media/ffmpeg.exe","-nostdin","-v","error","-f","lavfi","-i","color=size=64x64:rate=2:duration=1",
            "-c:v","libx264","probe.mp4")
        codec=run("media/ffprobe.exe","-v","error","-show_entries","stream=codec_name","-of","csv=p=0","probe.mp4")
        if codec.strip()!=b"h264":
            raise RuntimeError("Unexpected output")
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
        state = client.enroll("Windows Kit",code)
        state["certificate"] = certificate
        with identity.open("xb") as output:
            output.write(win.protect(json.dumps(state).encode()))
        print("Paired",UUID(state["device"]),flush=True)
        return
    state = registration(identity, server, certificate)
    if sys.argv[1:] == ["verify"]:
        print("PASS Windows Kit verification", flush=True)
        return
    client = Runner(server,str(ROOT/"server.pem"))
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
        run_kit(client,state,0 if sys.argv[1:] else 600)
    else:
        raise ValueError("Unknown action")


if __name__=="__main__":
    try:
        main()
    except (KitPreflightError, KitReceiptError, PlaybackStopped, CleanupPending) as error:
        print(error, flush=True)
        raise SystemExit(20)
