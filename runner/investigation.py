"""Read-only SaveFixture diagnosis with an installed Ollama model."""
import http.client
import json
import re
import socket
import threading
import time
import uuid
from contextlib import closing, contextmanager

FIELDS=("hypothesis","unknown","nextCheck")
MODEL=re.compile(r"[a-z0-9][a-z0-9_.-]{0,47}:[a-z0-9_.-]{1,32}")
PROMPT="""保存ボタンを押すと例外で停止した。以下の1ステップのデバッガ観測だけを根拠に、
hypothesis に原因の仮説、unknown にまだ確認できない点、nextCheck に次に人が行える比較検証を、
各1文、各100文字以内の日本語で記す。原因を断定せず、未実施の操作を実施済みと書かない。
emptyTitle=true はタイトルが空文字という意味。SaveDraft での空タイトルの扱いに着目する。
仮説にはタイトルと例外の関係を示し、検証案には空文字と通常のタイトルの比較を含める。出力は指定のJSONのみ。"""


@contextmanager
def watch_request(conn,stop,until):
    if stop is None:
        yield
        return
    def expired():
        return stop.is_set() or time.monotonic()>=until
    if expired():
        raise TimeoutError()
    conn.connect()
    # HTTPConnection can detach its socket while a Connection: close body is still being read.
    stream=conn.sock
    finished=threading.Event()
    def watch():
        while not finished.wait(.1):
            if expired():
                try:
                    stream.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return
    watcher=threading.Thread(target=watch)
    watcher.start()
    try:
        if expired():
            raise TimeoutError()
        yield
    finally:
        finished.set()
        watcher.join()


def local(path,body=None,timeout=3,*,stop=None,until=None):
    # Fixed loopback, no system proxy, redirects or cloud endpoints.
    conn=http.client.HTTPConnection("127.0.0.1",11434,timeout=min(timeout,3) if stop is not None else timeout)
    with closing(conn), watch_request(conn,stop,until):
        if stop is not None:
            conn.sock.settimeout(max(.01,min(timeout,until-time.monotonic())))
        conn.request("GET" if body is None else "POST","/api/"+path,
                     None if body is None else json.dumps(body),{"Content-Type":"application/json"})
        response=conn.getresponse()
        if response.status!=200:
            raise OSError("Ollama unavailable")
        raw=response.read(262145)
        if len(raw)>262144:
            raise ValueError("response size")
        return json.loads(raw)


def installed(name,**control):
    if not MODEL.fullmatch(name) or "cloud" in name:
        raise ValueError("local model:tag required")
    for m in local("tags",**control)["models"]:
        if (m["name"]==name and not m.get("remote_host") and not m.get("remote_model")
                and m.get("size",0)>0 and re.fullmatch("[0-9a-f]{64}",m["digest"])):
            return m["digest"]
    raise ValueError("local model unavailable")


def register(client,state,name):
    agent=dict(id=str(uuid.uuid4()),model=name,digest=installed(name)) if name else None
    command=dict(action="registerAI",lease=str(uuid.uuid4()),agent=agent)
    client.send("probe",client.sign(state,"fixture",[],command=command))
    return agent


def analyze(agent,trace,timeout,**control):
    try:
        if installed(agent["model"],**control)!=agent["digest"]:
            return dict(status="changed")
        facts=dict(step=1,action="SaveFixture",exception="System.InvalidOperationException",
                   line=trace["line"],frames=trace["frames"],emptyTitle=trace["emptyTitle"])
        schema=dict(type="object",required=list(FIELDS),additionalProperties=False,
                    properties={k:dict(type="string",maxLength=240) for k in FIELDS})
        result=local("generate",dict(model=agent["model"],prompt=PROMPT+json.dumps(facts),
                     format=schema,stream=False,think=False,options=dict(temperature=0,num_predict=384,num_ctx=4096)),timeout,**control)
        report=json.loads(result["response"])
        if (result.get("done") is not True or result.get("done_reason")!="stop" or
                not isinstance(report,dict) or set(report)!=set(FIELDS) or
                any(not isinstance(v,str) or not 1<=len(v.strip())<=240 or len(v)>240
                    or not v.isprintable() for v in report.values())):
            return dict(status="invalid")
        return dict(status="reported",**report)
    except TimeoutError:
        return dict(status="timeout")
    except (OSError,http.client.HTTPException):
        return dict(status="unavailable")
    except (ValueError,KeyError,TypeError,AttributeError):
        return dict(status="invalid")


def investigate(lease,agent,trace,deadline):
    lease.guard()
    lease.send("investigating")
    time_left=min(60,deadline-time.time()-12)
    until=time.monotonic()+time_left
    report=dict(status="timeout")
    if time_left>=4:
        report=analyze(agent,trace,time_left,stop=lease.done,until=until)
    lease.guard()
    if time.monotonic()>=until:
        report=dict(status="timeout")
    lease.send("investigated",report=report)

