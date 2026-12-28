"""Exercise Windows Kit enrollment across dropped HTTPS requests and replies in a disposable project."""
from contextlib import contextmanager
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from uuid import uuid4
import requests


def require_enrollment_test():
    if (os.getenv("DG_KIT_BOOTSTRAP")!="1" or os.getenv("DG_INSTALL_ONLY")!="1"
            or os.getenv("DG_KIT_TRANSPORT")!="native" or not os.getenv("DG_KIT_DISTRIBUTION")
            or "DG_KIT_RELEASE" in os.environ or "DG_KIT_TRUST" in os.environ
            or os.getenv("DG_KIT_NATIVE_DIAGNOSTICS")=="1" or os.getenv("DG_KIT_INSTALL_RECOVERY")=="1"):
        raise ValueError("Enrollment loss requires an isolated local test distribution")


class EnrollmentDurability(unittest.TestCase):
    def setUp(self):
        from aws_guest_test import issue
        from device import Runner
        import kit_start
        self.kit = kit_start
        self.root = Path(self.enterContext(TemporaryDirectory()))/"client"
        self.root.mkdir()
        issue(self.root,"server.pem")
        (self.root/"server.txt").write_text("https://127.0.0.1:12345",encoding="ascii")
        self.enterContext(patch.object(kit_start,"ROOT",self.root))
        self.enterContext(patch.object(sys,"argv",["kit_start.py","pair"]))
        self.enterContext(patch.object(sys,"stdin",StringIO(f"{uuid4()}.{uuid4().hex}\n")))
        self.send = self.enterContext(patch.object(Runner,"send"))
        self.send.side_effect = [{"id":str(uuid4())},{"id":str(uuid4())}]

    def test_sync_failure_prevents_registration(self):
        with patch("os.fsync",side_effect=OSError()), self.assertRaises(self.kit.KitPreflightError):
            self.kit.main()
        self.assertEqual([c.args[0] for c in self.send.call_args_list],["prepare-enrollment"])
        self.assertFalse((self.root/"device.bin").exists())

    def test_existing_pending_record_cannot_be_overwritten(self):
        pending = self.root.parent/"enrolling.bin"
        pending.write_bytes(b"keep")
        with self.assertRaises(self.kit.KitPreflightError):
            self.kit.main()
        self.assertEqual(pending.read_bytes(),b"keep")
        self.assertEqual([c.args[0] for c in self.send.call_args_list],["prepare-enrollment"])

    def test_wrong_reply_leaves_pending_record_outside_installation(self):
        with self.assertRaises(self.kit.KitPreflightError):
            self.kit.main()
        self.assertEqual([c.args[0] for c in self.send.call_args_list],["prepare-enrollment","enroll"])
        self.assertTrue((self.root.parent/"enrolling.bin").is_file())
        self.assertFalse((self.root/"device.bin").exists())

    def test_loss_scenario_excludes_desktop_replay_and_real_signing_profiles(self):
        with patch.dict(os.environ,clear=True,DG_KIT_BOOTSTRAP="1",DG_INSTALL_ONLY="1",
                        DG_KIT_TRANSPORT="native",DG_KIT_DISTRIBUTION="temp"):
            require_enrollment_test()
            for key,value in (("DG_KIT_TRANSPORT","ssh"),("DG_KIT_NATIVE_DIAGNOSTICS","1"),
                              ("DG_INSTALL_ONLY","0"),("DG_KIT_INSTALL_RECOVERY","1"),
                              ("DG_KIT_RELEASE","mock"),("DG_KIT_TRUST","mock")):
                with self.subTest(key=key), patch.dict(os.environ,{key:value}),self.assertRaises(ValueError):
                    require_enrollment_test()


def rejected(client, action, body, status=403):
    try:
        client.send(action,body)
    except HTTPError as error:
        with error:
            assert error.code==status, (action,error.code)
    else:
        raise AssertionError(f"Unexpected success for {action}")


def check_reservation(client, state, code):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    def public(key):
        data = key.public_key().public_bytes(serialization.Encoding.DER,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
        return base64.b64encode(data).decode()

    key = serialization.load_der_private_key(base64.b64decode(state["key"]),password=None)
    other = public(ec.generate_private_key(ec.SECP256R1()))
    body = dict(project=state["project"],name="Windows Kit",code=code.split(".")[1],publicKey=public(key))
    assert client.send("prepare-enrollment",body)=={"id":state["device"]}
    rejected(client,"prepare-enrollment",dict(body,publicKey=other),409)
    rejected(client,"enroll",body)
    rejected(client,"enroll",dict(body,reservedDevice=str(uuid4())))
    rejected(client,"enroll",dict(body,reservedDevice=state["device"],publicKey=other))
    print("PASS reservation pinned to original public key and server-issued ID, including repeat prepare",flush=True)


@contextmanager
def loss_relay(root, origin, upstream_cert):
    from aws_guest_test import issue
    assert urlsplit(origin).hostname == "127.0.0.1"
    issue(root,"server.pem")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(root/"server.pem",root/"server.pem.key")
    calls = []
    prefix = "/api/projects/runner/"

    class Relay(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_POST(self):
            action = self.path.removeprefix(prefix)
            if self.path != prefix+action or action not in ("windows-kit","prepare-enrollment","enroll","probe"):
                return self.send_error(404)
            length = int(self.headers["Content-Length"])
            if not 0 < length < 4096:
                return self.send_error(400)
            body = self.rfile.read(length)
            calls.append(action)
            if action == "enroll" and self.server.lose_request:
                return
            with requests.Session() as client:
                client.trust_env = False
                with client.post(origin+self.path,data=body,headers={"Content-Type":"application/json"},
                                 verify=str(upstream_cert),allow_redirects=False,timeout=60,stream=True) as reply:
                    if action == "enroll":
                        self.server.accepted = reply.status_code == 200
                        return
                    self.send_response(reply.status_code)
                    self.send_header("Content-Type",reply.headers.get("Content-Type","application/json"))
                    if "Content-Length" in reply.headers:
                        self.send_header("Content-Length",reply.headers["Content-Length"])
                    self.end_headers()
                    for block in reply.iter_content(256*1024):
                        self.wfile.write(block)

    with ThreadingHTTPServer(("127.0.0.1",0),Relay) as relay:
        relay.socket = tls.wrap_socket(relay.socket,server_side=True)
        relay.lose_request = relay.accepted = False
        (root/"port.txt").write_text(str(relay.server_port),encoding="ascii")
        thread = Thread(target=relay.serve_forever,args=(.05,),daemon=True)
        thread.start()
        try:
            yield relay, calls
        finally:
            relay.shutdown()
            thread.join()


def exercise_enrollment_loss(compose,client,api,web,project,cert,folder):
    from windows_kit_portable import DIST
    import windows_probe as win
    root = folder/"pair recovery"
    root.mkdir()
    starter = root/"Start-Demiglace.exe"
    shutil.copyfile(DIST.parent/starter.name,starter)
    system = Path(os.environ["SystemRoot"])/"System32"
    env = dict(os.environ, PATH=os.pathsep.join(map(str,(system,system.parent))))
    env = {k:v for k,v in env.items() if not k.upper().startswith(("PYTHON","DOTNET_","VIRTUAL_ENV"))}

    def devices():
        return {row["id"]:row for row in api(project+"/devices")}

    def launch(mode, code="", *, success=False, reason=None):
        result = subprocess.run([starter,mode],env=env,cwd=root,input=(code+"\n").encode(),
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
        assert not code or code.split(".")[1].encode() not in result.stdout
        assert b"Traceback" not in result.stdout and b"Paired " not in result.stdout
        assert (result.returncode==0)==success, (mode,result.returncode,result.stdout[-400:])
        if reason:
            assert reason.encode() in result.stdout, (mode,result.stdout[-400:])

    with loss_relay(root,client.server,cert) as (relay,calls):
        for lose_request in [True,False]:
            profile = folder/("not registered" if lose_request else "lost reply")
            profile.mkdir()
            env["LOCALAPPDATA"] = str(profile)
            work = profile/"Demiglace/kit-install-v1"
            target = profile/"Demiglace/WindowsKit"
            pending = work/"enrolling.bin"
            relay.lose_request = lose_request
            calls.clear()
            before = devices()
            code = api(project+"/devices/code","POST")["code"]
            launch("--pair-only",code,reason="--confirm-install")
            assert calls==["windows-kit","prepare-enrollment","enroll"]
            assert relay.accepted is not lose_request
            assert pending.is_file() and not target.exists() and not (work/"client/device.bin").exists()
            saved = pending.read_bytes()
            receipt = (work/"pairing").read_bytes()
            plain = win.protect(saved,True)
            state = json.loads(plain)
            assert set(state)=={"project","key","device","certificate","server"}
            assert code.split(".")[1].encode() not in plain and state["key"].encode() not in saved
            device = state["device"]
            assert state["project"]==project[1:]
            calls.clear()
            launch("--pair-only",code,reason="--confirm-install")
            launch("--resume-install",reason="--confirm-install")
            assert not calls and pending.read_bytes()==saved
            if lose_request:
                launch("--confirm-install",reason="登録状況")
                assert calls==["probe"] and devices()==before and pending.read_bytes()==saved
                assert not target.exists()
                print("PASS undelivered enrollment left pending; confirmation issued one probe and no enrollment",flush=True)
                check_reservation(client,state,code)
                assert devices()==before
                continue

            enrolled = devices()
            assert enrolled.keys()-before.keys()=={device}
            assert enrolled[device]["seen"] is None and enrolled[device]["probe"] is None
            web.close()
            compose("up","-d","--no-deps","--force-recreate","--wait","web")
            assert devices()==enrolled
            api(project+"/devices/code","POST")
            from device import Runner
            local = Runner(state["server"],root/"server.pem")
            for msg in [local.sign(state,"enrollment",["sdk"]),
                        local.sign(state,"enrollment",[],batch=str(uuid4())),
                        local.sign(state,"enrollment",[],command={"action":"claim","lease":str(uuid4())}),
                        dict(local.sign(state,"enrollment",[]),device=str(uuid4()))]:
                rejected(client,"probe",msg)
            assert devices()==enrolled
            print("PASS enrollment confirmation rejects checks, batch, dispatch and different device",flush=True)
            try:
                pending.write_bytes(saved[:-1]+bytes([saved[-1]^1]))
                launch("--confirm-install",reason="登録情報")
                assert not calls and not target.exists()
                pending.write_bytes(win.protect(json.dumps(dict(state,project=str(uuid4()))).encode()))
                launch("--confirm-install",reason="登録状況")
                assert calls==["probe"] and not target.exists()
            finally:
                pending.write_bytes(saved)
            assert devices()==enrolled
            print("PASS altered local record and signed cross-project confirmation refused without device changes",flush=True)
            calls.clear()
            launch("--confirm-install",success=True,reason="PASS Windows Kit enrollment confirmed")
            identity = target/"device.bin"
            assert identity.read_bytes()==saved and not work.exists() and calls==["probe"]
            assert devices()==enrolled
            launch("--confirm-install",reason="登録済み")
            assert calls==["probe"]
            verify = subprocess.run([target/"Run.exe","--verify-only"],env=env,cwd=root,timeout=30,
                                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            assert verify.returncode==0 and b"PASS Windows Kit verification" in verify.stdout
            assert calls==["probe"]
            print("PASS lost success response recovered with one signed confirmation after Web recreation and code rotation",flush=True)

            # A revoked device must remain unusable even with its original, intact recovery record.
            work.mkdir()
            (work/"pairing").write_bytes(receipt)
            target.rename(work/"client")
            (work/"client/device.bin").rename(pending)
            api(project+"/devices/"+device,"DELETE",expect=204)
            revoked = devices()
            calls.clear()
            launch("--confirm-install",reason="登録状況")
            assert calls==["probe"] and pending.read_bytes()==saved and not target.exists()
            assert devices()==revoked and revoked[device]["revoked"]
            print("PASS revocation blocked recovery without reenrollment, queue access or changes to the device ledger",flush=True)
