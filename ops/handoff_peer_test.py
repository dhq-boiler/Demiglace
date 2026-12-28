"""C06 synthetic receiver over docker exec. No listening port or host mount."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
from contextlib import contextmanager
import json
from pathlib import Path
import shlex
import subprocess as sp
import tarfile
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Timer
from uuid import uuid4

from aws_pulse import SSH, ENGINES
from handoff_transport import PipeTLS, live, transmit, verify
from handoff_transport_test import certificate, IMAGE, SCRIPT


def command(target, *args):
    cmd = ["docker", *args]
    if target=="ssh":
        return [*SSH, shlex.join(cmd)]
    return [*ENGINES[target], *args]


def run(target, *args, timeout=25, **kwargs):
    return sp.check_output(command(target, *args), timeout=timeout, **kwargs).strip()


def runtime_config(target, tag, image):
    # The containerd store can report a manifest ID where the classic store reports a config ID.
    identifier = image["Id"].removeprefix("sha256:")
    descriptor = image.get("Descriptor") or {}
    if descriptor.get("mediaType")!="application/vnd.oci.image.manifest.v1+json":
        return identifier
    if descriptor["digest"]!="sha256:"+identifier:
        raise RuntimeError("Unexpected runtime descriptor")
    with TemporaryFile() as output:
        sp.run(command(target,"image","save",tag),stdout=output,check=True,timeout=180)
        output.seek(0)
        with tarfile.open(fileobj=output,mode="r:") as archive:
            def blob(digest):
                if len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
                    raise RuntimeError("Invalid runtime digest")
                entry=archive.getmember("blobs/sha256/"+digest)
                if not entry.isfile() or entry.size>4*1024*1024:
                    raise RuntimeError("Invalid runtime metadata")
                data=archive.extractfile(entry).read()
                if hashlib.sha256(data).hexdigest()!=digest:
                    raise RuntimeError("Runtime metadata mismatch")
                return json.loads(data)
            config=blob(identifier)["config"]["digest"].removeprefix("sha256:")
            if blob(config)["rootfs"]["diff_ids"]!=image["RootFS"]["Layers"]:
                raise RuntimeError("Runtime layer mismatch")
            return config


@contextmanager
def runtime(target):
    if target=="local":
        yield IMAGE
        return
    if target=="ssh":
        local = run("local", "info", "--format", "{{.ID}}")
        peer = run(target, "info", "--format", "{{.ID}}")
        if not local or not peer or local == peer:
            raise RuntimeError("Expected a separate Docker engine")
        print("PASS distinct Docker engines", flush=True)
    elif target=="wsl":
        if run(target,"info","--format","{{.Host.Security.Rootless}}")!=b"true":
            raise RuntimeError("Rootless Podman required")
    else:
        raise ValueError("Invalid receiver")
    label = "dgwire"+uuid4().hex
    tag = "localhost/"+label+":"+label
    installed = tag
    print("Temporary runtime", tag, flush=True)
    run("local", "image", "tag", IMAGE, tag)
    try:
        with TemporaryDirectory() as tmp:
            archive = Path(tmp)/"runtime.tar"
            run("local", "save", "-o", str(archive), tag, timeout=120)
            with archive.open("rb") as stream:
                run(target, "load", stdin=stream, timeout=180)
        source, = json.loads(run("local", "image", "inspect", tag))
        # Podman 3 can interpret the archive tag as the repository name.
        if target=="wsl" and sp.run(command(target,"image","exists",tag),timeout=10).returncode==1:
            installed = "localhost/"+label+":latest"
        dest, = json.loads(run(target, "image", "inspect", installed))
        if (source["RootFS"]["Layers"]!=dest["RootFS"]["Layers"] or
            runtime_config("local",tag,source)!=runtime_config(target,installed,dest)):
            raise RuntimeError("Different runtime")
        print("PASS",target,"runtime config digest and layers",flush=True)
        yield installed
    finally:
        try:
            run(target, "image", "rm", installed)
        finally:
            run("local", "image", "rm", tag)


def deliver(cmd, folder, packet, expected, *, refuse=False):
    digest = verify(packet, expected)
    live(expected)
    with sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as proc:
        timer = Timer(18, proc.kill)
        timer.start()
        try:
            stream = PipeTLS(folder, proc.stdout, proc.stdin, False)
            transmit(stream, packet, digest)
            if proc.wait(timeout=5):
                raise RuntimeError("Receiver did not finish")
            if refuse:
                raise AssertionError("Untrusted client accepted")
        except (EOFError, OSError):
            if not refuse or proc.wait(timeout=5)!=1 or b"handoff unavailable" not in proc.stderr.read().splitlines():
                raise
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def transport(target, image, binding, handoff):
    packet = base64.b64decode(handoff["Packet"], validate=True)
    expected = {k:binding[k] for k in ("project","attempt","run","provider","region","until")}
    expected.update(lookupOnly=binding.get("lookupOnly",False),
                    quote=binding["rehearsalQuote"], digest=handoff["Digest"],
                    refresh=handoff["Refresh"], issuedAt=handoff["IssuedAt"])
    verify(packet, expected)
    live(expected)
    name = "dgwire"+uuid4().hex
    with TemporaryDirectory() as tmp:
        sender, receiver, stranger = [Path(tmp)/n for n in ("sender","receiver","stranger")]
        client = certificate(sender, "sender")
        server = certificate(receiver, "receiver")
        certificate(stranger, "stranger")
        for folder in (sender, stranger):
            (folder/"peer.pem").write_bytes(server)
        files = {"identity.pem":(receiver/"identity.pem").read_bytes(), "peer.pem":client,
                 "expected.json":json.dumps(expected).encode(), "transfer.py":SCRIPT.read_bytes()}

        def call(*args, **kw):
            return run(target, *args, **kw)
        base = ["exec", "-i", name, "python", "-I", "-B", "/tmp/c06/transfer.py"]
        options = ["--config", "/tmp/c06", "--inbox", "/tmp/c06/inbox"]
        receive = command(target, *base, "receive", *options)
        def read():
            return json.loads(call(*base, "read", *options, input=b""))

        print("Temporary receiver", name, flush=True)
        call("run", *(["--rm"] if target!="wsl" else []), "--name", name, "--network=none", "--user=1654", "--cap-drop=ALL",
             "--security-opt=no-new-privileges", "--pull=never", "-d", image, "sleep", "240")
        try:
            info, = json.loads(call("inspect",name))
            if (info["HostConfig"]["NetworkMode"]!="none" or info["Mounts"] or
                    call("exec",name,"id","-u")!=b"1654"):
                raise RuntimeError("Receiver isolation failed")
            call("exec", name, "mkdir", "-m", "700", "-p", "/tmp/c06/inbox")
            for key, content in files.items():
                call("exec","-i",name,"sh","-ec","umask 077; cat > /tmp/c06/"+key,input=content)
            deliver(receive, stranger, packet, expected, refuse=True)
            assert not call("exec", name, "ls", "-A", "/tmp/c06/inbox")
            deliver(receive, sender, packet, expected)
            call("restart", "-t", "0", name)
            recovered = read()
            assert recovered == handoff
            deliver(receive, sender, packet, expected)
            assert read()==recovered
            assert call("exec", name, "ls", "-A", "/tmp/c06/inbox")==expected["digest"].encode()+b".packet"
            print("PASS", expected["provider"], target,
                  "offline mTLS pipe, untrusted sender denied, receiver restart and idempotent receipt", flush=True)
            return recovered
        finally:
            call("rm", "-f", name)
            assert not call("ps", "-aq", "--filter", "name=^/"+name+"$")
            print("PASS disposable receiver removed", flush=True)


def smoke(target):
    with runtime(target) as image:
        for provider, label in (("azure","Azure"), ("gcp","Google")):
            now = datetime.now(timezone.utc)
            ids = {k:str(uuid4()) for k in ("project","attempt","run","rehearsalQuote")}
            binding = dict(ids, provider=provider, region="test", until=(now+timedelta(minutes=5)).isoformat())
            scope = dict(provider=label, region="test", accountRef="demiglace-trial")
            key = dict(project=ids["project"], id=ids["attempt"], run=ids["run"], scope=scope)
            plan = dict(key=key, quoteId=ids["rehearsalQuote"])
            refresh = str(uuid4())
            for lookup in (False,True):
                row=dict(request=dict(plan=plan),state="Unknown",operation="synthetic",acceptedRefresh=refresh)
                if lookup:
                    row.update(operation=None,lookupOnly=True,monitorRun=key["run"],notBefore=None)
                data=json.dumps(row).encode()
                packet=dict(Packet=base64.b64encode(data).decode(),Digest=hashlib.sha256(data).hexdigest().upper(),
                            Refresh=refresh,IssuedAt=now.isoformat())
                if lookup:
                    packet["LookupOnly"]=True
                transport(target,image,dict(binding,lookupOnly=lookup),packet)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=["local","wsl","ssh"], default="local")
    smoke(parser.parse_args().target)

