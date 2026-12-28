"""One attempt per private mTLS listener. No cloud or Web credentials."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import tempfile

MAX = 65536


def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate field")
    return result


def verify(packet, expected):
    if not 0 < len(packet) <= MAX or hashlib.sha256(packet).hexdigest().upper()!=expected["digest"]:
        raise ValueError("unapproved packet")
    row=json.loads(packet,object_pairs_hook=unique)
    plan=row["request"]["plan"]
    key=plan["key"]
    scope=key["scope"]
    lookup=expected.get("lookupOnly",False)
    if type(lookup)!=bool or row.get("lookupOnly",False) is not lookup:
        raise ValueError("unexpected handoff mode")
    if lookup:
        if row["operation"] is not None or row.get("notBefore") is not None or row.get("monitorRun")!=expected["run"]:
            raise ValueError("unbound lookup receipt")
    elif not isinstance(row["operation"],str) or not row["operation"]:
        raise ValueError("missing operation")
    if (key["project"]!=expected["project"] or key["id"]!=expected["attempt"] or
        key["run"]!=expected["run"] or plan["quoteId"]!=expected["quote"] or
        scope["provider"]!={"azure":"Azure","gcp":"Google"}[expected["provider"]] or
        scope["region"]!=expected["region"] or scope["accountRef"]!="demiglace-trial" or
        row["acceptedRefresh"]!=expected["refresh"] or row["state"]!="Unknown"):
        raise ValueError("unapproved scope")
    return bytes.fromhex(expected["digest"])


def live(expected):
    if datetime.fromisoformat(expected["until"])<=datetime.now(timezone.utc):
        raise ValueError("expired transfer")


def identity(folder, server):
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    context.verify_mode=ssl.CERT_REQUIRED
    peer=(folder/"peer.pem").read_text(encoding="ascii")
    context.load_verify_locations(cadata=peer)
    context.load_cert_chain(folder/"identity.pem")
    return context,ssl.PEM_cert_to_DER_cert(peer)


def read_exact(stream, size):
    buf=bytearray()
    while len(buf)<size:
        part=stream.recv(size-len(buf))
        if not part:
            raise EOFError()
        buf.extend(part)
    return bytes(buf)


def store(folder, packet, expected):
    path=folder/(expected["digest"]+".packet")
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as out:
        temp=Path(out.name)
    try:
        with temp.open("wb") as out:
            out.write(packet)
            out.flush()
            os.fsync(out.fileno())
        try:
            os.link(temp,path)
        except FileExistsError:
            if path.read_bytes()!=packet:
                raise ValueError("conflicting durable packet")
        if os.name=="posix":
            fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        temp.unlink(missing_ok=True)


def receive(stream, inbox, expected):
    length = int.from_bytes(read_exact(stream, 4), "big")
    if not 0 < length <= MAX:
        raise ValueError("invalid packet size")
    packet = read_exact(stream, length)
    digest = verify(packet, expected)
    live(expected)
    store(inbox, packet, expected)
    stream.sendall(b"stored:"+digest)


def transmit(stream, packet, digest):
    stream.sendall(len(packet).to_bytes(4, "big")+packet)
    if read_exact(stream, 39) != b"stored:"+digest:
        raise ValueError("receipt mismatch")


class PipeTLS:
    """TLS over a binary docker exec stream without publishing a listener."""
    def __init__(self, folder, source, sink, server):
        self.source, self.sink = source, sink
        self.input, self.output = ssl.MemoryBIO(), ssl.MemoryBIO()
        context, pinned = identity(folder, server)
        self.session = context.wrap_bio(self.input, self.output, server_side=server,
                                        server_hostname=None if server else "receiver")
        self.exchange(self.session.do_handshake)
        if self.session.getpeercert(binary_form=True) != pinned:
            raise ValueError("unexpected peer")

    def exchange(self, operation, *args):
        while True:
            try:
                return operation(*args)
            except ssl.SSLWantReadError:
                pass
            finally:
                if self.output.pending:
                    self.sink.write(self.output.read())
                    self.sink.flush()
            chunk = self.source.read1(16384)
            if not chunk:
                raise EOFError()
            self.input.write(chunk)

    def recv(self, size):
        return self.exchange(self.session.read, size)

    def sendall(self, data):
        while data:
            data = data[self.exchange(self.session.write, data):]


def serve(folder, inbox, address, port, expected):
    context,peer=identity(folder,True)
    with socket.create_server((address,port)) as listener:
        print("ready",flush=True)
        while True:
            sock,_=listener.accept()
            with sock:
                sock.settimeout(5)
                try:
                    with context.wrap_socket(sock,server_side=True) as stream:
                        if stream.getpeercert(binary_form=True)!=peer:
                            continue
                        receive(stream, inbox, expected)
                except (OSError,EOFError,ValueError,TypeError,KeyError,RecursionError):
                    continue


def send(folder, address, port, expected, packet):
    digest=verify(packet,expected)
    live(expected)
    context,peer=identity(folder,False)
    with socket.create_connection((address,port),timeout=8) as sock:
        with context.wrap_socket(sock,server_hostname=address) as stream:
            if stream.getpeercert(binary_form=True)!=peer:
                raise ValueError("untrusted receiver")
            transmit(stream, packet, digest)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("serve","send","read","receive"))
    parser.add_argument("--config",type=Path,required=True)
    parser.add_argument("--inbox",type=Path)
    parser.add_argument("--address",default="127.0.0.1")
    parser.add_argument("--port",type=int,default=9443)
    args=parser.parse_args()
    expected=json.loads((args.config/"expected.json").read_bytes(),object_pairs_hook=unique)
    if args.mode=="receive":
        stream = PipeTLS(args.config, sys.stdin.buffer, sys.stdout.buffer, True)
        receive(stream, args.inbox, expected)
    elif args.mode=="serve":
        serve(args.config,args.inbox,args.address,args.port,expected)
    elif args.mode=="send":
        send(args.config,args.address,args.port,expected,sys.stdin.buffer.read(MAX+1))
        print("stored")
    else:
        live(expected)
        digest=expected["digest"]
        if len(digest)!=64 or len(bytes.fromhex(digest))!=32:
            raise ValueError("invalid digest")
        packet=(args.inbox/(digest+".packet")).read_bytes()
        verify(packet,expected)
        receipt=dict(Packet=base64.b64encode(packet).decode("ascii"),Digest=digest,
                     Refresh=expected["refresh"],IssuedAt=expected["issuedAt"])
        if expected.get("lookupOnly"):
            receipt["LookupOnly"]=True
        print(json.dumps(receipt))


if __name__=="__main__":
    try:
        main()
    except (OSError,EOFError,ValueError,TypeError,KeyError,RecursionError):
        sys.exit("handoff unavailable")

