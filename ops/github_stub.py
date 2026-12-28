"""Isolated HTTPS fixture, only reachable on the test Compose network."""
import json
import ssl
from threading import Event
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

with open("/tls/combination.json") as source:
    combination=json.load(source)

class Handler(BaseHTTPRequestHandler):
    posts = 0
    attempts = 0
    gets = 0
    polls = 0
    merge_polls = 0
    merged_four = False
    variant = ""
    changed = False
    waiting = Event()
    release = Event()

    def reply(self, status, value):
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(json.dumps(value).encode())

    def do_GET(self):
        if self.path in ("/integrate","/squash","/wrongbase","/edited") and self.client_address[0]=="127.0.0.1":
            Handler.variant=self.path[1:]
            return self.reply(200,True)
        if self.path=="/merge-four" and self.client_address[0]=="127.0.0.1":
            Handler.merged_four=True
            return self.reply(200,True)
        if self.path=="/waiting" and self.client_address[0]=="127.0.0.1":
            return self.reply(200,Handler.waiting.wait(3))
        if self.path=="/counts" and self.client_address[0]=="127.0.0.1":
            return self.reply(200,dict(gets=Handler.gets,posts=Handler.attempts))
        Handler.gets+=1
        if self.headers.get("Authorization") != "Bearer fixture":
            return self.reply(403,{})
        if Handler.variant and Handler.variant+self.path in combination:
            variant,Handler.variant=Handler.variant,""
            return self.reply(200,combination[variant+self.path])
        if self.path in combination:return self.reply(200,combination[self.path])
        if self.path.startswith("/repos/demo/test/git/commits/"):
            sha=self.path.split("/")[-1]
            if sha=="1"*40:return self.reply(403,{})
            if sha=="2"*40:return self.reply(200,dict(sha="0"*40,tree=dict(sha="e"*40)))
            if sha=="3"*40:return self.reply(200,dict(sha=sha,tree=dict(sha="9"*40)))
            return self.reply(200,dict(sha=sha,tree=dict(sha="e"*40),
                parents=[dict(sha="a"*40),dict(sha="d"*40 if sha=="f"*40 else "b"*40)]))
        if "/files?per_page=100&page=" in self.path:
            number=int(self.path.split("/")[-2])
            page=int(self.path.split("=")[-1])
            if number==12:
                return self.reply(200,[dict(filename="src/新.cs",status="renamed",previous_filename="src/旧.cs",patch="PRIVATE"),
                                       dict(filename="src/<img>.cs",status="removed")])
            if number==13:return self.reply(200,[dict(filename="src/旧.cs",status="modified")])
            if number==15:Handler.changed=True
            if number==16:return self.reply(200,[])
            if number==17:return self.reply(503,{})
            if number==18:return self.reply(200,[dict(filename="same",status="added")]*2)
            if number==9:
                return self.reply(200,[dict(filename=f"file{i}",status="added") for i in range((page-1)*100,min(page*100,101))])
            return self.reply(200,[dict(filename="one",status="modified")])
        number=int(self.path.split("/")[-1])
        if number==5:
            return self.reply(503,{})
        if number==6:
            self.send_response(302)
            self.send_header("Location","/repos/demo/test/issues/1")
            return self.end_headers()
        if self.path.startswith("/repos/demo/test/pulls/"):
            if number==14:
                if not Handler.waiting.is_set():
                    Handler.waiting.set()
                    assert Handler.release.wait(5)
                    return self.reply(200,dict(id=14,number=14,html_url="https://github.com/demo/test/pull/14",
                        state="closed",merged=True,merge_commit_sha="c"*40,
                        base=dict(repo=dict(full_name="demo/test"),ref="main",sha="a"*40),
                        head=dict(ref="feature/demo",sha="b"*40)))
                Handler.release.set()
            if number==4 and Handler.merged_four:
                Handler.merged_four=False
                Handler.merged_count=getattr(Handler,"merged_count",0)+1
                digit=min(Handler.merged_count,4)
                return self.reply(200,dict(id=9007199254740997,number=4,html_url="https://github.com/demo/test/pull/4",
                    state="closed",merged=True,merge_commit_sha=str(digit)*40,
                    base=dict(repo=dict(full_name="demo/test"),ref="main",sha="5"*40),
                    head=dict(ref="feature/demo",sha="b"*40)))
            if number==4:
                Handler.polls+=1
                if Handler.polls%3==0:
                    return self.reply(503,{})
            data=dict(id=9007199254740993+number,number=number,html_url=f"https://github.com/demo/test/pull/{number}",
                      state="closed" if number in (7,8) else "open",merged=number==7,draft=number==9,
                      mergeable=True,merge_commit_sha=("f" if number==13 or Handler.polls%3==2 else "c")*40,body="PRIVATE PR DETAILS",
                      base=dict(repo=dict(full_name="demo/test"),ref="main",sha="a"*40),
                      head=dict(repo=dict(full_name="demo/test"),ref="feature/demo" if number in (4,13) else f"feature/{number}",sha=("d" if Handler.polls%3==2 else "b")*40))
            if number==25:
                Handler.merge_polls+=1
                if Handler.merge_polls==3:return self.reply(503,{})
                if Handler.merge_polls>=2:data.update(state="closed",merged=True,merge_commit_sha="c"*40)
            if number in (7,8,9,12,13,15,16,17,18):
                data["changed_files"]={7:0,8:3001,9:101,12:2,18:2}.get(number,1)
            if number==15 and Handler.changed:data["head"]["sha"]="d"*40
            if number==10:data["head"]["sha"]="invalid"
            if number==11:data["base"]["repo"]["full_name"]="other/repo"
            return self.reply(200,data)
        data=dict(id=9007199254740993+number,html_url=f"https://github.com/Demo/Test/issues/{number}",
                  title="保存に失敗する",body="<img src=x onerror=alert(1)>\nテスト用原文")
        if number==2:
            data["pull_request"]={}
        self.reply(200,data)

    def do_POST(self):
        Handler.attempts+=1
        if self.headers.get("Transfer-Encoding")=="chunked":
            body=bytearray()
            while size:=int(self.rfile.readline(),16):
                body.extend(self.rfile.read(size))
                self.rfile.readline()
            message=json.loads(body)
        else:
            message=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert message==dict(body="Demiglace でこの課題を追跡しています。")
        assert self.headers.get("Authorization")=="Bearer fixture"
        if self.path=="/repos/demo/test/issues/4/comments":
            return self.reply(503,{})
        assert self.path=="/repos/demo/test/issues/1/comments"
        Handler.posts+=1
        self.reply(201 if Handler.posts==1 else 409,{})

server=ThreadingHTTPServer(("0.0.0.0",443),Handler)
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain("/tls/cert.pem","/tls/key.pem")
server.socket=ctx.wrap_socket(server.socket,server_side=True)
server.serve_forever()
