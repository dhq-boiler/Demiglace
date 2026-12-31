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
import stat
import sys
import tempfile

MAX = 65536
RETAINED = b"DG-C06-receipt-v1\0"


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
    if "transferUntil" in expected and (not expected["run"] or row.get("monitorRun")!=expected["run"]):
        raise ValueError("unmonitored retained receipt")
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
    return acknowledgement(expected)


def acknowledgement(expected):
    if "transferUntil" not in expected:
        return bytes.fromhex(expected["digest"])
    # The same packet approved for a different transfer window must not acknowledge this one.
    scope = json.dumps(expected, sort_keys=True, separators=(",",":"), allow_nan=False).encode()
    return hashlib.sha256(RETAINED + scope).digest()


def live(expected, *, reading=False):
    now = datetime.now(timezone.utc)
    until = datetime.fromisoformat(expected["until"])
    if now>=until:
        raise ValueError("expired monitor")
    if "transferUntil" not in expected:
        return
    issued = datetime.fromisoformat(expected["issuedAt"])
    cutoff = datetime.fromisoformat(expected["transferUntil"])
    if not issued < cutoff <= until or now<issued or (not reading and now>=cutoff):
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


def slot(folder, expected):
    digest=expected["digest"]
    if len(digest)!=64 or len(bytes.fromhex(digest))!=32:
        raise ValueError("invalid digest")
    if "transferUntil" in expected:
        return folder/"accepted.receipt", RETAINED+acknowledgement(expected)
    return folder/(digest+".packet"), b""


def contents(path, limit):
    flags = os.O_RDONLY | getattr(os,"O_BINARY",0) | getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_NONBLOCK",0)
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("not a regular receipt")
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("invalid receipt")
        data = stream.read(limit+1)
        if len(data)>limit:
            raise ValueError("oversized receipt")
        return data


def read_receipt(folder, expected):
    live(expected,reading=True)
    path, prefix = slot(folder, expected)
    data = contents(path, len(prefix)+MAX)
    if not data.startswith(prefix):
        raise ValueError("changed receipt binding")
    packet = data[len(prefix):]
    verify(packet,expected)
    receipt=dict(Packet=base64.b64encode(packet).decode("ascii"),Digest=expected["digest"],
                 Refresh=expected["refresh"],IssuedAt=expected["issuedAt"])
    if expected.get("lookupOnly"):
        receipt["LookupOnly"]=True
    return receipt


def store(folder, packet, expected):
    path, prefix = slot(folder, expected)
    data = prefix+packet
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as out:
            temp=Path(out.name)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if prefix:
            live(expected)
        try:
            os.link(temp,path)
        except FileExistsError:
            if contents(path,len(data))!=data:
                raise ValueError("conflicting durable packet")
        if os.name=="posix":
            fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def receive(stream, inbox, expected):
    if "transferUntil" in expected:
        header = RETAINED+acknowledgement(expected)
        if read_exact(stream,len(header))!=header:
            raise ValueError("unexpected transfer binding")
    length = int.from_bytes(read_exact(stream, 4), "big")
    if not 0 < length <= MAX:
        raise ValueError("invalid packet size")
    packet = read_exact(stream, length)
    digest = verify(packet, expected)
    live(expected)
    store(inbox, packet, expected)
    stream.sendall(b"stored:"+digest)


def transmit(stream, packet, digest, *, retained=False):
    header = RETAINED+digest if retained else b""
    stream.sendall(header+len(packet).to_bytes(4, "big")+packet)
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
            transmit(stream, packet, digest, retained="transferUntil" in expected)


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
        print(json.dumps(read_receipt(args.inbox, expected)))


if __name__=="__main__":
    try:
        main()
    except (OSError,EOFError,ValueError,TypeError,KeyError,RecursionError):
        sys.exit("handoff unavailable")

