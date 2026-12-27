"""One independent witness per simulation environment. Never launches resources."""
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import sqlite3
import ssl

ZERO = "0"*64


def initialize(path):
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE events (seq INTEGER PRIMARY KEY, previous TEXT UNIQUE, head TEXT UNIQUE NOT NULL)")
        db.execute("INSERT INTO events VALUES (0,NULL,?)", (ZERO,))


def lookup(path, change=None):
    # An absent database must never turn into an empty history during a request.
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=rw", uri=True, timeout=.5)) as db, db:
        if change is not None:
            if not re.fullmatch(rb"[A-F0-9]{128}",change):
                raise ValueError("Invalid transition")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
        head, = db.execute("SELECT head FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        if not re.fullmatch("[A-F0-9]{64}",head):
            raise ValueError("Invalid witness")
        if change is None:
            return head.encode()
        if change[:64]!=head.encode():
            return None
        try:
            db.execute("INSERT INTO events(previous,head) VALUES (?,?)",(head,change[64:].decode()))
        except sqlite3.IntegrityError:
            return None
        return change[64:]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, body=b""):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path!="/v1/head":
            return self.respond(404)
        self.check()

    def do_POST(self):
        if self.path!="/v1/advance":
            return self.respond(404)
        if self.headers.get_all("Content-Length")!=["128"] or "Transfer-Encoding" in self.headers:
            return self.respond(400)
        packet=self.rfile.read(128)
        if not re.fullmatch(rb"[A-F0-9]{128}",packet):
            return self.respond(400)
        self.check(packet)

    def check(self, change=None):
        try:
            result=lookup(self.server.path, change)
        except (sqlite3.Error,ValueError,TypeError,OSError):
            return self.respond(503)
        if result is None:
            return self.respond(409)
        self.respond(200 if change is None else 201,result)


class Witness(ThreadingHTTPServer):
    def __init__(self, folder, address):
        self.path=folder/"history.db"
        lookup(self.path)
        self.context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version=ssl.TLSVersion.TLSv1_2
        self.context.verify_mode=ssl.CERT_REQUIRED
        peer=(folder/"peer.pem").read_text(encoding="ascii")
        self.context.load_verify_locations(cadata=peer)
        self.peer=ssl.PEM_cert_to_DER_cert(peer)
        self.context.load_cert_chain(folder/"identity.pem")
        super().__init__(address, Handler)

    def finish_request(self, request, address):
        request.settimeout(3)
        try:
            with self.context.wrap_socket(request,server_side=True) as stream:
                if stream.getpeercert(binary_form=True)==self.peer:
                    super().finish_request(stream,address)
        except OSError:
            pass


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("init","serve"))
    parser.add_argument("folder",type=Path)
    parser.add_argument("--bind",default="127.0.0.1")
    parser.add_argument("--port",type=int,default=9444)
    args=parser.parse_args()
    if args.mode=="init":
        initialize(args.folder/"history.db")
    else:
        with Witness(args.folder,(args.bind,args.port)) as server:
            server.serve_forever()

