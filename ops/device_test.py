import base64
import json
import time
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec


def enroll(call,owner,root,*,check_unreserved=False):
    path=root+"/devices"
    code=call(owner,path+"/code","POST")["code"]
    project,secret=code.split(".")
    key=ec.generate_private_key(ec.SECP256R1())
    public=key.public_key().public_bytes(serialization.Encoding.DER,
                                        serialization.PublicFormat.SubjectPublicKeyInfo)
    body=dict(project=project,code=secret,name="検査機",publicKey=base64.b64encode(public).decode())
    if check_unreserved:
        call(None,"/runner/prepare-enrollment","POST",dict(body,name="Windows Kit"),403)
        call(None,"/runner/enroll","POST",dict(body,reservedDevice=project),403)
    terminal=call(None,"/runner/enroll","POST",body)
    call(None,"/runner/enroll","POST",body,403)
    device=terminal["id"]

    def signed(product="kudaki",batch=None,command=None):
        payload=json.dumps(dict(device=device,timestamp=time.time_ns()//1000000,
                                product=product,batch=batch,command=command,checks=["sdk","vs"]))
        signature=key.sign(payload.encode(),ec.ECDSA(hashes.SHA256()))
        return dict(device=device,payload=payload,signature=base64.b64encode(signature).decode())
    return device,signed


def exercise_devices(call,owner,guest,root,queue,version):
    path=root+"/devices"
    call(guest,path+"/code","POST",expect=403)
    call(guest,path,expect=403)
    old=call(owner,path+"/code","POST")["code"].split(".")
    device,signed=enroll(call,owner,root,check_unreserved=True)
    call(None,"/runner/enroll","POST",dict(project=old[0],code=old[1],name="old",publicKey="bad"),403)
    call(guest,path+"/"+device,"DELETE",expect=403)
    def probe(msg,expect=200):
        return call(None,"/runner/probe","POST",msg,expect)
    msg=signed()
    probe(dict(msg,payload=msg["payload"]+" "),403)
    assert probe(msg)["mode"]=="idle"
    probe(msg,409)
    import uuid
    other,other_signed=enroll(call,owner,root)
    playback=queue.rsplit("/",2)[0]+"/playback?version=1"
    assert call(guest,playback)["devices"]==[]
    options=call(owner,playback)
    assert {t["id"] for t in options["devices"]}=={device,other}
    assert all("publicKey" not in t for t in options["devices"])
    body=dict(requestId=str(uuid.uuid4()),digest=version["digest"],count=1,deviceId=device)
    call(owner,queue,"POST",dict(body,deviceId=str(uuid.uuid4())),409)
    batch=call(owner,queue,"POST",body)
    assert probe(other_signed())["mode"]=="idle"
    assert call(owner,playback.split("?")[0])["target"]["version"]==1
    call(owner,path+"/"+other,"DELETE",expect=204)
    assert probe(signed("kata"))["mode"]=="idle"
    result=probe(signed())
    assert result["batch"]==batch["id"] and result["mode"]=="preflight"
    assert set(result)=={"batch","digest","buildHash","fixtureHash","mode"}
    probe(signed(batch=batch["id"]))
    assert next(t for t in call(owner,path) if t["id"]==device)["probe"]["batch"]==batch["id"]
    assert call(owner,queue)["batch"]["state"]=="waiting"
    assert call(owner,queue)["waitingFor"]=="preflight"
    call(owner,queue+"/"+batch["id"]+"/cancel","POST")
    probe(signed(batch=batch["id"]),409)
    call(owner,queue,"POST",dict(body,requestId=str(uuid.uuid4())))
    call(owner,path+"/"+device,"DELETE",expect=204)
    assert call(owner,queue)["batch"]["state"]=="revoked"
    probe(signed(),403)
    assert call(owner,path)[0]["revoked"]
    print("PASS pairing, single use, signature, replay, preflight binding, cancellation and revocation",flush=True)
