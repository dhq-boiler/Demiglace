"""Pair and run one outbound Windows preflight."""
import argparse
import base64
import getpass
import json
from pathlib import Path
import ssl
import time
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,HTTPSHandler,HTTPRedirectHandler,ProxyHandler
from urllib.error import HTTPError,URLError
import uuid

from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
import windows_probe as win


def encoded(data):
    return base64.b64encode(data).decode("ascii")


class Direct(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


class Runner:
    def __init__(self,server,cert):
        address=urlsplit(server)
        if address.scheme!="https" or not address.hostname or address.username or address.path or address.query or address.fragment:
            raise ValueError("HTTPS origin required")
        self.server=server
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=cert)
        self.http=build_opener(ProxyHandler({}),Direct(),HTTPSHandler(context=context))

    def send(self,action,data):
        req=Request(self.server+"/api/projects/runner/"+action,json.dumps(data).encode(),
                    {"Content-Type":"application/json"})
        with self.http.open(req,timeout=10) as response:
            return json.load(response)

    def enroll(self,name,code,*,before_enroll=None):
        project,secret=code.strip().split(".")
        key=ec.generate_private_key(ec.SECP256R1())
        public=key.public_key().public_bytes(serialization.Encoding.DER,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
        body=dict(project=str(uuid.UUID(project)),code=secret,name=name,publicKey=encoded(public))
        private=key.private_bytes(serialization.Encoding.DER,serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption())
        if before_enroll is not None:
            prepared=self.send("prepare-enrollment",body)
            device=str(uuid.UUID(prepared["id"]))
            body["reservedDevice"]=device
            before_enroll(dict(server=self.server,device=device,project=body["project"],key=encoded(private)))
        terminal=self.send("enroll",body)
        if before_enroll is not None and terminal["id"]!=device:
            raise ValueError("Enrollment response mismatch")
        return dict(server=self.server,device=terminal["id"],key=encoded(private))

    def confirm_enrollment(self,state):
        result=self.send("probe",self.sign(state,"enrollment",[]))
        if result!={"id":state["device"],"project":state["project"]}:
            raise ValueError("Enrollment confirmation mismatch")

    def sign(self,state,product,checks,batch=None,command=None):
        if state["server"]!=self.server:
            raise ValueError("Server mismatch")
        key=serialization.load_der_private_key(base64.b64decode(state["key"]),password=None)
        fields=dict(device=state["device"],timestamp=time.time_ns()//1000000,
                    product=product,checks=checks,batch=batch,command=command)
        if product=="enrollment":
            fields["enrollmentProject"]=str(uuid.UUID(state["project"]))
        payload=json.dumps(fields,separators=(",",":"))
        signature=key.sign(payload.encode(),ec.ECDSA(hashes.SHA256()))
        return dict(device=state["device"],payload=payload,signature=encoded(signature))

    def probe(self,state,product,repo=None,fixture=None):
        first=self.send("probe",self.sign(state,product,[]))
        job=first if first["mode"]=="preflight" else None
        checks=win.inspect(product,job,repo,fixture)
        result=self.send("probe",self.sign(state,product,checks,first.get("batch")))
        return dict(batch=first.get("batch"),checks=checks,mode=result["mode"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    actions = ["pair", "probe", "save-demo", "register-ai", "remove-ai"]
    if (Path(__file__).resolve().parents[1]/"ops/windows_kit_runner.py").is_file():
        actions.append("windows-kit")
    parser.add_argument("action", choices=actions)
    parser.add_argument("--server",default="https://127.0.0.1:5188")
    parser.add_argument("--cert",type=Path,required=True)
    parser.add_argument("--model")
    parser.add_argument("--name",default="Windows")
    parser.add_argument("--device",type=uuid.UUID)
    parser.add_argument("--product",choices=win.PORTS)
    parser.add_argument("--repo",type=Path)
    parser.add_argument("--fixture",type=Path)
    parser.add_argument("--wait",type=int,default=0)
    args=parser.parse_args()
    client=Runner(args.server,args.cert)
    root=win.LOCAL/"Demiglace"/"devices"
    if args.action=="pair":
        root.mkdir(parents=True,exist_ok=True)
        state=client.enroll(args.name,getpass.getpass("登録コード（表示されません） "))
        device=uuid.UUID(state["device"])
        with (root/f"{device}.bin").open("xb") as f:
            f.write(win.protect(json.dumps(state).encode()))
        print("登録済み端末 ID",device)
    else:
        if not args.device or (args.action=="probe" and not args.product):
            parser.error("--device and --product required")
        state=json.loads(win.protect((root/f"{args.device}.bin").read_bytes(),True))
        if args.action in ("register-ai","remove-ai"):
            from investigation import register
            if args.action=="register-ai" and not args.model:
                parser.error("--model name:tag required")
            print(register(client,state,args.model if args.action=="register-ai" else None) or "AI 登録解除")
            return
        if args.action=="windows-kit":
            import sys
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ops"))
            from windows_kit_runner import run_kit
            return run_kit(client,state,args.wait)
        if args.action=="save-demo":
            from visual_studio import run_once
            return run_once(client,state,args.wait)
        print(json.dumps(client.probe(state,args.product,args.repo,args.fixture),indent=2))


if __name__=="__main__":
    try:
        main()
    except HTTPError as error:
        raise SystemExit({403:"認証失敗。コードの期限と端末登録を確認してください。",
                          409:"登録上限、端末の時計、試行群の状態を確認してください。"}.get(
                            error.code,f"接続失敗 HTTP {error.code}"))
    except (OSError,URLError,ValueError) as error:
        raise SystemExit(f"検査中止 ({type(error).__name__})。証明書、保存先、接続設定を確認してください。")
