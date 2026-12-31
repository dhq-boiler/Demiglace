"""Recreate the C06 receiver without the dispatch journal, peer keys or original container."""
import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from handoff_peer_test import deliver
from handoff_transport import unique, verify
from handoff_transport_test import certificate, docker, expected_receipt, IMAGE, SCRIPT


LABEL = "dev.demiglace.rehearsal"
CONFIG = "/dev/shm/c06"
INBOX = "/tmp/receipts"


@contextmanager
def volume():
    name = "dgkeep"+uuid4().hex
    print("Temporary receipt volume", name, flush=True)
    docker("volume", "create", "--label", LABEL+"="+name, name)
    try:
        yield name
    finally:
        check_volume(name)
        docker("volume", "rm", name)
        assert not docker("volume","ls","-q","--filter","name=^"+name+"$")
        print("PASS receipt volume removed", flush=True)


def check_volume(name):
    info, = json.loads(docker("volume","inspect",name))
    if info["Driver"]!="local" or info.get("Options") or info["Labels"].get(LABEL)!=name:
        raise RuntimeError("Unexpected receipt volume")


@contextmanager
def isolated(name, config, *, reading):
    check_volume(name)
    mount = "type=volume,source="+name+",target=/tmp"+(",readonly" if reading else "")
    cid = docker("run","-d","--name",name+"-"+uuid4().hex,"--pull=never","--network=none",
                 "--read-only","--user=1654:1654","--cap-drop=ALL","--security-opt=no-new-privileges",
                 "--mount",mount,IMAGE,"sleep","120").decode().strip()
    try:
        info, = json.loads(docker("inspect",cid))
        mounted, = info["Mounts"]
        if (mounted["Name"]!=name or mounted["Destination"]!="/tmp" or mounted["RW"]==reading or
                info["HostConfig"]["NetworkMode"]!="none" or not info["HostConfig"]["ReadonlyRootfs"] or
                docker("exec",cid,"id","-u").strip()!=b"1654"):
            raise RuntimeError("Unexpected receiver isolation")
        docker("exec",cid,"mkdir","-m","700",CONFIG)
        for filename,data in {"transfer.py":SCRIPT.read_bytes(),**config}.items():
            docker("exec","-i",cid,"sh","-ec","umask 077; cat > "+CONFIG+"/"+filename,data=data)
        yield cid
    finally:
        docker("rm","-f",cid)
        assert not docker("ps","-aq","--filter","id="+cid)


def process(cid, mode):
    return ["exec","-i",cid,"python","-I","-B",CONFIG+"/transfer.py",mode,
            "--config",CONFIG,"--inbox",INBOX]


def deposit(name, policy, packet):
    expected = json.loads(policy,object_pairs_hook=unique)
    with TemporaryDirectory() as tmp:
        sender, receiver, stranger = [Path(tmp)/part for part in ("sender","receiver","stranger")]
        public = certificate(sender,"sender")
        remote = certificate(receiver,"receiver")
        certificate(stranger,"stranger")
        for folder in (sender,stranger):
            (folder/"peer.pem").write_bytes(remote)
        config = {"expected.json":policy,"peer.pem":public,"identity.pem":(receiver/"identity.pem").read_bytes()}
        with isolated(name, config, reading=False) as cid:
            docker("exec",cid,"mkdir","-m","700",INBOX)
            cmd = ["docker",*process(cid,"receive")]
            deliver(cmd,stranger,packet,expected,refuse=True)
            changed = dict(expected,until=(datetime.fromisoformat(expected["until"])+timedelta(seconds=1)).isoformat())
            deliver(cmd,sender,packet,changed,refuse=True)
            assert not docker("exec",cid,"ls","-A",INBOX)
            deliver(cmd,sender,packet,expected)
            deliver(cmd,sender,packet,expected)
            assert docker("exec",cid,"ls","-A",INBOX).splitlines()==[b"accepted.receipt"]
            assert docker("exec",cid,"ls","-A","/tmp").splitlines()==[b"receipts"]
    print("PASS",expected["provider"],"mTLS, altered conditions refused before commit, duplicate, origin receiver and peer keys removed",flush=True)


def read_back(name, policy, *, refuse=False):
    with isolated(name, {"expected.json":policy}, reading=True) as cid:
        assert docker("exec",cid,"ls","-A",CONFIG).splitlines()==[b"expected.json",b"transfer.py"]
        data = docker(*process(cid,"read"),refuse=refuse)
        if refuse:
            assert not data
            return
        receipt = json.loads(data,object_pairs_hook=unique)
        verify(base64.b64decode(receipt["Packet"],validate=True),json.loads(policy,object_pairs_hook=unique))
        return receipt


def retain(name, policy_path, binding, handoff):
    expected = expected_receipt(binding,handoff)
    expected["transferUntil"] = (datetime.now(timezone.utc)+timedelta(seconds=45)).isoformat()
    with policy_path.open("xb") as out:
        out.write(json.dumps(expected).encode())
    deposit(name,policy_path.read_bytes(),base64.b64decode(handoff["Packet"],validate=True))
    changed = dict(expected,until=(datetime.fromisoformat(expected["until"])+timedelta(seconds=1)).isoformat())
    read_back(name,json.dumps(changed).encode(),refuse=True)
    restored = read_back(name,policy_path.read_bytes())
    assert restored==handoff
    print("PASS",binding["provider"],"new read-only receiver, permission extension refused",flush=True)


def after_restore(name, policy_path):
    policy = policy_path.read_bytes()
    expected = json.loads(policy,object_pairs_hook=unique)
    assert datetime.fromisoformat(expected["transferUntil"])<=datetime.now(timezone.utc)
    result = read_back(name,policy)
    print("PASS",expected["provider"],"fresh reader after transfer cutoff, no second delivery",flush=True)
    return result
