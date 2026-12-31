"""Run from the repository root with Docker Compose, Python and OpenSSL."""
import json
from contextlib import nullcontext
from pull_combination_test import exercise_combination, exercise_runner, fixture
import os
from pathlib import Path
import socket
import sys
import ssl
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import Request,urlopen
import uuid

def setup(folder):
    folder=Path(folder).resolve()
    (folder/"tls").mkdir(exist_ok=True)
    (folder/"config").mkdir(exist_ok=True)
    (folder/"tls"/"test.cnf").write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    subprocess.run(["openssl","req","-config","test.cnf","-x509","-newkey","rsa:2048","-nodes","-days","1",
        "-subj","/CN=api.github.com","-addext","subjectAltName=DNS:api.github.com,IP:127.0.0.1",
        "-keyout","key.pem","-out","cert.pem"],cwd=folder/"tls",check=True,stderr=subprocess.PIPE)
    (folder/"mock.yaml").write_text(f"""services:
  silverhamu:
    networks: [default, port]
  stub:
    image: python:3.12-slim-bookworm
    networks:
      default:
        aliases: [api.github.com]
    volumes:
      - ./ops/github_stub.py:/mock.py:ro
      - {folder.as_posix()}/tls:/tls:ro
    command: [python, /mock.py]
  web:
    depends_on:
      stub: {{condition: service_started}}
    environment:
      SSL_CERT_FILE: /mock.pem
      NO_PROXY: api.github.com
    volumes:
      - {folder.as_posix()}/config:/run/secrets/github:ro
      - {folder.as_posix()}/tls/cert.pem:/mock.pem:ro
networks:
  port: {{}}
  default:
    internal: true
""",encoding="utf-8")

def exercise(compose,port,folder):
    tls=ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))
    def user(name):
        return compose("exec","-T","web","dotnet","Demiglace.dll","user","create-admin" if name=="gitowner" else "create",name)
    owner=user("gitowner")
    reader=user("gitreader")
    def call(path,body=None,expect=200,token=owner,method=None):
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
        if path=="/mcp":
            headers["MCP-Protocol-Version"]="2025-06-18"
        url=f"https://127.0.0.1:{port}"+("" if path=="/mcp" or path.startswith("/api/") else "/api/projects")+path
        req=Request(url,None if body is None else json.dumps(body).encode(),headers,method=method)
        try:
            response=urlopen(req,context=tls,timeout=12)
        except HTTPError as error:
            response=error
        with response:
            if isinstance(expect,tuple):
                assert response.status in expect,(path,response.status,expect)
                return response.status
            assert response.status==expect,(path,response.status,expect)
            data=response.read().decode()
            if data:return json.loads(next((s[6:] for s in data.splitlines() if s.startswith("data: ")),data))

    def counts(path="/counts"):
        return json.loads(compose("exec","-T","stub","python","-c",
            "import ssl,http.client; c=http.client.HTTPSConnection('127.0.0.1',timeout=5,context=ssl.create_default_context(cafile='/tls/cert.pem'));"
            "c.request('GET','"+path+"');print(c.getresponse().read().decode())"))
    p="/"+call("",dict(name="GitHub"))["id"]
    call(p+"/workspace-display",dict(revision=0,level=0,extras=["pulls"]),method="PUT")
    git=p+"/github"
    issue="https://github.com/demo/test/issues/"
    post=dict(url=issue+"1")
    call(git,post,403)
    def configure(allow):
        config=dict(repositories=["Demo/Test"],token="fixture",allowPost=allow)
        (folder/"config"/(p[1:]+".json")).write_text(json.dumps(config))
    configure(False)
    call(p+"/members/gitreader",dict(roles=["read"],sensitive=[],revision=1),204,method="PUT")
    call(p+"/accept?revision=2",{},204,reader)
    call(git,post,403,reader)
    call(git,dict(url="https://example.invalid/demo/test/issues/1"),400)
    call(git,dict(url=issue.replace("demo","other")+"1"),403)
    assert counts()==dict(gets=0,posts=0)
    for url,code in [(issue+"2",422),(issue+"5",502),(issue+"6",502),(issue+"1?x",400),
                     (issue.replace("demo","other")+"1",403),("https://github.com/aa/../issues/1",400)]:
        call(git,dict(url=url),code)
    result=call(git,post)
    assert result["created"]
    ident=result["issue"]
    detail=p+"/issues/"+ident
    assert call(detail)["item"]["fields"]["title"]=="保存に失敗する"
    call(detail,dict(fields=dict(title="手元で修正"),revision=1),method="PUT")
    assert call(git,post)["issue"]==ident and len(call(p+"/issues")["items"])==1
    for suffix in ["pull/4","commit/"+"a"*40]:
        link=dict(issue=ident,url="https://github.com/Demo/Test/"+suffix)
        call(git,link)
        assert call(git,link)["exists"]
    call(git,dict(issue=ident,url=issue+"5"),502)
    item=call(detail,token=reader)
    assert item["item"]["fields"]["title"]=="手元で修正"
    links=item["gitHub"]["links"]
    assert len(links)==3 and links[0]["externalId"]=="9007199254740994"
    ro=call(p+"/clients",dict(name="github",minutes=30,scopes=["read"]),token=reader)["token"]
    rpc=dict(jsonrpc="2.0",id=1,method="tools/call",params=dict(name="get_issue",arguments=dict(issue=ident)))
    answer=json.loads(call("/mcp",rpc,token=ro)["result"]["content"][0]["text"])
    assert answer["github"]==links and answer["item"]==item["item"]
    for name,status in [("request_replay",403),("post_comment",404)]:
        denied=dict(rpc,params=dict(name=name,arguments={}))
        reply=call("/mcp",denied,token=ro)["result"]
        assert reply["isError"] and json.loads(reply["content"][0]["text"])["status"]==status
    assert counts()["posts"]==0
    pull=git+"/"+ident+"/pull"
    def query(n):
        return dict(url="https://github.com/demo/test/pull/"+str(n))
    queue=git+"/queue"
    call(queue,expect=403,token=reader)
    assert call(queue)["rows"][0]["reason"]=="unknown"
    before=counts()
    call(pull,query(4),403,reader)
    call(pull,query(7),404)
    call(pull,post,400)
    call(pull,dict(url=query(4)["url"].replace("demo","other")),403)
    assert counts()==before
    assert call(pull,query(4))["head"]["sha"]=="b"*40
    assert call(pull,query(4))["head"]["sha"]=="d"*40
    call(pull,query(4),502)
    assert call(queue)["rows"][0]["observation"] is None
    if os.environ.get("DG_WORK_UI")=="1":
        subprocess.run(["node","ops/github_ux.cjs"],check=True,timeout=80,
            input=json.dumps(dict(port=port,key=owner,reader=reader,project=p[1:],number=item["item"]["number"])).encode(),
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))
    for n,state in [(7,"merged"),(8,"withdrawn"),(9,"draft"),(12,"open"),(10,502),(11,422),(6,502),
                    (15,409),(16,"open"),(17,"open"),(18,"open")]:
        call(git,dict(query(n),issue=ident))
        if isinstance(state,int):
            call(pull,query(n),state)
            continue
        observed=call(pull,query(n))
        assert observed["state"]==state and observed["id"]==str(9007199254740993+n)
        assert observed["mergedCommit"]==("c"*40 if n==7 else None)
        assert "PRIVATE" not in str(observed) and "fixture" not in str(observed)
        if n==7:assert observed["files"]==[]
        if n in (8,16,17,18):assert observed["files"] is None and observed["fileCount"]>0
        if n==9:assert [f["path"] for f in observed["files"]]==[f"file{i}" for i in range(101)]
        if n==12:assert observed["files"][0]==dict(path="src/新.cs",previous="src/旧.cs",status="renamed")
    assert next(x for x in call(queue)["rows"] if x["link"]["reference"]=="15")["observation"] is None
    progress=git+"/"+ident+"/progress"
    call(progress,expect=403,token=reader)
    snapshot=call(progress)
    assert snapshot==next(g for g in call(queue)["progress"] if g["issue"]==ident)
    assert snapshot["state"]=="partial" and snapshot["merged"]==1 and snapshot["remaining"]>0 and snapshot["unconfirmed"]>0
    assert sum(snapshot[k] for k in ("merged","remaining","unconfirmed"))==len(snapshot["items"])
    assert next(x for x in snapshot["items"] if x["reference"]=="8")["state"]=="withdrawn"
    print("PASS #88 file pagination, empty, oversize, incomplete, failure, duplicates, stripped patch and concurrent head change")
    links=call(detail)["gitHub"]["links"]
    assert call(detail)["item"]==item["item"] and counts()["posts"]==0
    print("PASS #88 linked PR status, permissions, mismatch, no post or issue mutation")
    target=git+"/"+ident+"/comment"
    comment=dict(**post,revision=2,message=call(git)["message"],approved=True)
    call(target,comment,403)
    configure(True)
    call(target,dict(comment,approved=False),403)
    call(target,dict(comment,message="private"),403)
    call(target,comment,403,reader)
    call(target,dict(comment,revision=1),409)
    assert counts()["posts"]==0
    assert call(target,comment)["state"]=="sent"
    call(target,comment,409)
    assert counts()["posts"]==1
    second=call(git,dict(url=issue+"4"))["issue"]
    call(git,dict(post,issue=second),409)
    unknown=dict(comment,url=issue+"4",revision=1)
    call(git+"/"+second+"/comment",unknown,502)
    call(git+"/"+second+"/comment",unknown,409)
    assert call(p+"/issues/"+second)["gitHub"]["delivery"]["state"]=="unknown"
    call(git,dict(query(13),issue=ident))
    links=call(detail)["gitHub"]["links"]
    assert links[-1]["url"]==query(13)["url"]
    assert call(pull,query(13))["tree"] is None
    def row(n):
        return next(r for r in call(queue)["rows"] if r["link"]["reference"]==str(n))
    assert row(13)["reason"]=="noTree" and row(7)["reason"]=="merged"
    plan=git+"/"+ident+"/plan"
    def edit(n,action,**kwargs):
        r=row(n)
        return dict(url=query(n)["url"],poll=r["poll"],revision=(r["plan"] or {}).get("revision",0),action=action,**kwargs)
    owner_id=call(p+"/issues")["viewer"]
    call(p+"/issue-agents",dict(owner=owner_id,revision=0,name="build88",permissions=["builder"]),method="PUT")
    order=edit(12,"order",rank=10,reason="先に移行 <img>")
    call(plan,dict(order,reason="a"*301),400,method="PUT")
    call(plan,order,403,reader,method="PUT")
    call(plan,order,method="PUT")
    call(plan,order,409,method="PUT")
    call(plan,edit(13,"order",rank=20,after=query(12)["url"]),method="PUT")
    assert row(13)["plan"]["waiting"]
    call(plan,edit(12,"order",rank=30),409,method="PUT")
    call(plan,edit(12,"order",rank=10,after=query(13)["url"]),409,method="PUT")
    call(plan,edit(12,"claim",agent="absent"),403,method="PUT")
    stale=edit(12,"claim")
    call(pull,query(12))
    call(plan,stale,409,method="PUT")
    call(plan,edit(12,"claim",agent="build88"),method="PUT")
    call(plan,edit(12,"claim"),409,method="PUT")
    call(plan,edit(12,"stop"),409,method="PUT")
    call(plan,edit(12,"stop",clean=True),method="PUT")
    call(plan,edit(12,"claim"),method="PUT")
    assert row(12)["plan"]["assigned"]["agent"] is None
    judge=user("gitjudge")
    call(p+"/members/gitjudge",dict(roles=["approve"],sensitive=[],revision=3),204,method="PUT")
    call(p+"/accept?revision=4",{},204,judge)
    for action,rev in [("start",2),("review",3)]:
        call(detail+"/transition",dict(action=action,revision=rev))
    current=call(detail+"/rechecks")
    req=call(detail+"/rechecks",dict(action="request",revision=4,sequence=0,entries=current["entries"]))["request"]
    reviewer=call(p+"/clients",dict(name="git-review",minutes=30,scopes=["govern"],model="demo-v1",issue=ident),token=judge)["token"]
    assert call(pull,query(4))["tree"]=="e"*40
    call(plan,edit(4,"claim"),method="PUT")
    call(plan,edit(13,"claim"),409,method="PUT")
    call(plan,edit(4,"stop",clean=True),method="PUT")
    submit="/api/integration/rechecks/answer"
    answer=dict(issue=ident,requestId=req["id"],outcome="pass",artifact="1"*64,report="synthetic",
        findings=[dict(key=c["key"],status="pass",evidence="fixture") for c in req["criteria"]],
        pullUrl=query(4)["url"],baseSha="a"*40,headSha="b"*40,tree="e"*40)
    for field in ("baseSha","headSha","tree"):
        call(submit,dict(answer,**{field:"0"*40}),409,reviewer)
    call(submit,dict(answer,pullUrl=query(333)["url"]),404,reviewer)
    proof=call(submit,answer,token=reviewer)
    assert row(4)["reason"]=="matched" and row(4)["evidence"]["digest"]==proof["digest"]
    assert row(12)["reason"]=="noProof"
    shared="src/共通.cs"
    for bad in (["../bad"],["/abs"],["a\\b"],[".git/config"],["src/*.cs"],[shared]*2,[None],
                ["a"*257],[str(n) for n in range(33)]):
        call(plan,edit(12,"paths",paths=bad),400,method="PUT")
    call(plan,edit(12,"paths",paths=[shared]),method="PUT")
    def overlaps(n):
        return [query(n)["url"]+"@"+str(row(n)["plan"]["revision"])]
    claim=edit(13,"claim",paths=[shared],agent="build88")
    call(plan,claim,409,method="PUT")
    acknowledged=dict(claim,confirmed=overlaps(12))
    call(plan,edit(12,"paths",paths=[shared,"src/b.cs"]),method="PUT")
    call(plan,acknowledged,409,method="PUT")
    call(plan,dict(claim,confirmed=overlaps(12)),method="PUT")
    call(plan,edit(13,"paths",paths=[shared]),403,judge,method="PUT")
    call(plan,edit(13,"paths",paths=[shared],agent="build88"),403,method="PUT")
    call(plan,edit(12,"paths",paths=[shared]),409,method="PUT")
    call(plan,edit(12,"paths",paths=["src/別.cs"]),method="PUT")
    assert row(13)["plan"]["assigned"]["agent"]=="build88"
    print("PASS #88 planned paths, owner, malformed input, parallel work and stale confirmation")
    combo,change_order=exercise_combination(call,p,judge,folder)
    compose("restart","web")
    compose("up","--wait")
    assert call(detail)["gitHub"]["links"]==links
    assert call(git,post)["issue"]==ident
    assert row(4)["reason"]=="matched"
    assert combo(21)["combination"]["state"]=="matched"
    assert row(12)["plan"]["assigned"]["mine"] and row(13)["plan"]["waiting"]
    assert row(13)["plan"]["assigned"]["paths"]==[shared]
    def history(url,who):
        return [e for e in call(url+"/timeline",token=who)["items"] if e.get("pullHistory")]
    events=history(detail,owner)
    assert events==history(detail,judge) and not history(detail,reader)
    twelve=[e for e in events if " PR #12 ／" in e["text"]]
    assert [e["kind"] for e in twelve]==["pullObserved","pullOrder","pullClaim","pullStop","pullClaim","pullPaths","pullPaths","pullPaths"]
    assert "先に移行 <img>" in twelve[1]["text"] and "AI build88" in twelve[4]["text"] and "引継ぎ" in twelve[4]["text"]
    assert twelve[3]["pullHistory"]["headSha"]=="b"*40 and twelve[3]["pullHistory"]["issueRevision"]==2
    assert any("未統合で終了" in e["text"] for e in events)
    assert any(e["pullHistory"]["mergedCommit"]=="c"*40 for e in events)
    assert call(detail+"/rechecks")["state"]=="answered"
    def review_text(who):
        return next(e["text"] for e in call(detail+"/timeline",token=who)["items"] if e["kind"]=="rechecked")
    assert "単独候補　demo/test PR #4" in review_text(judge) and "e"*40 in review_text(owner)
    assert "単独候補" not in review_text(reader)
    configure_path=folder/"config"/(p[1:]+".json")
    assert call(progress,token=judge)==call(progress)
    original=configure_path.read_bytes()
    try:
        configure_path.write_text(json.dumps(dict(repositories=[])))
        hidden=call(progress)
        assert hidden["state"]=="unconfirmed" and hidden["unconfirmed"]==len(hidden["items"])
        assert all(x["state"]=="restricted" and not x["checkedAt"] and not x["mergedCommit"] for x in hidden["items"])
        assert not history(detail,owner)
        assert "単独候補" not in review_text(owner)
    finally:
        configure_path.write_bytes(original)
    print("PASS #88 timeline handover, dedup, rejected writes excluded, scoped visibility, no review invalidation and restart")
    print("PASS #88 exclusive branch, AI delegation, clean handover, stale plan, dependency cycle and restart")
    if os.environ.get("DG_WORK_UI")=="1":
        subprocess.run(["node","ops/pull_queue_ux.cjs"],check=True,timeout=50,
            input=json.dumps(dict(port=port,key=judge,owner=owner,project=p[1:],digest=proof["digest"])).encode(),
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))
    group_path=git+"/"+combo(21)["issue"]
    for n,mode,expected in [(23,"integrate","partial"),(21,"integrate","partial"),
                            (22,"squash","unverifiedOrder"),(22,"wrongbase","diverged"),
                            (22,"edited","different"),(22,"integrate","integrated")]:
        assert counts("/"+mode)
        actual=call(group_path+"/pull",query(n))
        report=call(group_path+"/progress",token=judge)["combination"]
        assert report==combo(21)["combination"] and report["state"]==expected,(mode,report)
        if expected in ("different","integrated"):
            assert report["finalCommit"]==actual["mergedCommit"] and report["actualTree"]==actual["mergedTree"]
            assert (report["tree"]==report["actualTree"])==(expected=="integrated")
        else:assert report["actualTree"] is None
    if os.environ.get("DG_WORK_UI")=="1":
        subprocess.run(["node","ops/pull_queue_ux.cjs"],check=True,timeout=35,
            input=json.dumps(dict(port=port,key=judge,project=p[1:],integrated=report)).encode(),
            env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))
    for n in (23,21,22):call(group_path+"/pull",query(n))
    assert combo(21)["combination"]["state"]=="matched"
    print("PASS #88 real three-merge chain, partial, squash, wrong parent despite same tree, edited and verified tree")
    change_order(23,24)
    assert combo(21)["combination"]["state"]=="changed"
    changed=p+"/issues/"+combo(21)["issue"]+"/timeline"
    old=next(e for e in call(changed)["items"] if e["kind"]=="rechecked")
    assert "PR #23 → demo/test PR #21 → demo/test PR #22" in old["text"]
    print("PASS #88 original review order preserved after plan change")
    call(pull,query(4))
    assert row(4)["reason"]=="changed" and row(4)["evidence"]["digest"]==proof["digest"]
    call(pull,query(4),502)
    assert row(4)["reason"]=="unknown"
    call(pull,query(4))
    assert row(4)["reason"]=="matched"
    def fourth():
        return next(x for x in call(progress)["items"] if x["reference"]=="4")
    for expected,tree in [("unknown",None),("unknown",None),("different","9"*40),("same","e"*40)]:
        assert counts("/merge-four")
        observation=call(pull,query(4))
        assert observation["tree"] is None and observation["mergedTree"]==tree
        actual=fourth()
        assert actual["comparison"]==expected and actual["mergedTree"]==tree and actual["testedTree"]=="e"*40
        assert next(x for x in history(detail,judge) if x["pullHistory"]["mergedCommit"]==actual["mergedCommit"])["pullHistory"]["mergedTree"]==tree
        if expected=="different" and os.environ.get("DG_WORK_UI")=="1":
            subprocess.run(["node","ops/pull_queue_ux.cjs"],check=True,timeout=35,
                input=json.dumps(dict(port=port,key=judge,project=p[1:],difference=True)).encode(),
                env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))
    print("PASS #88 merged tree compared with single proof, permission loss, wrong commit, different content and identical content")
    call(detail+"/rechecks",dict(action="request",revision=4,sequence=1,entries=current["entries"]))
    assert fourth()["comparison"]=="noProof" and fourth()["testedTree"] is None
    call(pull,query(4))
    assert row(4)["reason"]=="noProof"
    from concurrent.futures import ThreadPoolExecutor
    call(git,dict(query(14),issue=ident))
    call(git,dict(query(14),issue=second))
    with ThreadPoolExecutor(1) as pool:
        first=pool.submit(call,pull,query(14),409)
        assert counts("/waiting")
        assert call(git+"/"+second+"/pull",query(14))["state"]=="open"
        first.result(timeout=8)
    same=[r for r in call(queue)["rows"] if r["link"]["reference"]=="14"]
    assert {r["issue"] for r in same}=={ident,second}
    assert all(r["observation"]["state"]=="open" and r["reason"]=="noProof" for r in same)
    print("PASS #88 late merged response rejected across two issues linked to one PR")
    print("PASS #88 queue, verified trees, parent checks, stale heads, preserved proof and unknown after failure")
    call(p+"/members/gitreader?revision=5",expect=204,method="DELETE")
    call(detail,expect=404,token=reader)
    call("/mcp",rpc,expect=401,token=ro)
    assert counts()["posts"]==2
    call(p+"/members/gitjudge",dict(roles=["write"],sensitive=[],revision=6),204,method="PUT")
    call(plan,edit(14,"order",rank=1),403,judge,method="PUT")
    call(plan,edit(14,"claim"),token=judge,method="PUT")
    call(plan,edit(14,"paths",paths=["other.cs"]),403,method="PUT")
    call(plan,edit(13,"paths",paths=["other.cs"]),403,judge,method="PUT")
    race=["src/同時.cs"]
    changes=[edit(n,"paths",paths=race) for n in (13,14)]
    def save_paths(i):
        return call(plan,changes[i],(200,409),token=(owner,judge)[i],method="PUT")==200
    with ThreadPoolExecutor(2) as pool:
        won=list(pool.map(save_paths,[0,1]))
    assert sum(won)==1
    winner=won.index(True)
    loser=1-winner
    assert row(13+winner)["plan"]["assigned"]["paths"]==race
    assert row(13+loser)["plan"]["assigned"]["paths"]!=race
    call(plan,dict(changes[loser],confirmed=overlaps(13+winner)),token=(owner,judge)[loser],method="PUT")
    call(plan,edit(14,"stop",clean=True),403,method="PUT")
    call(plan,edit(14,"stop",clean=True),token=judge,method="PUT")
    linked=history(p+"/issues/"+second,owner)
    assert [e["kind"] for e in linked if " PR #14 ／" in e["text"]]==["pullObserved","pullClaim","pullPaths","pullStop"]
    assert all(" PR #14 ／" in e["text"] for e in linked)
    call(plan,edit(13,"paths",paths=race),method="PUT")
    print("PASS #88 simultaneous path updates require loser acknowledgement and stopped plans are excluded")
    call(plan,edit(14,"claim"),method="PUT")
    call(p+"/members/gitjudge",dict(roles=["approve"],sensitive=[],revision=7),204,method="PUT")
    former=call(p+"/clients",dict(name="former",minutes=30,scopes=["govern"],model="demo-v1",issue=ident),token=judge)["token"]
    call("/api/integration/rechecks/get",dict(issue=ident),403,former)
    print("PASS #88 owner-only stop and former worker cannot review after role change")
    fixture=call(p+"/issues",dict(fields=dict(title="Partial fixture")))
    path=git+"/"+fixture["id"]
    def status():return call(path+"/progress")
    assert status()["state"]=="empty"
    for n in (7,25):call(git,dict(query(n),issue=fixture["id"]))
    assert status()["state"]=="unconfirmed" and status()["merged"]==1
    call(path+"/pull",query(25))
    assert status()["state"]=="partial"
    call(path+"/plan",edit(25,"claim"),method="PUT")
    call(path+"/pull",query(25))
    merged=status()
    assert merged["state"]=="merged" and merged["remaining"]==0 and any(x["stopPending"] for x in merged["items"])
    call(path+"/plan",edit(25,"stop",clean=True),method="PUT")
    assert not any(x["stopPending"] for x in status()["items"])
    call(path+"/pull",query(25),502)
    failed=status()
    assert failed["state"]=="unconfirmed" and failed["merged"]==failed["unconfirmed"]==1
    assert call(p+"/issues/"+fixture["id"])["item"]==fixture and counts()["posts"]==2
    print("PASS #88 partial integration, shared observation, stop pending, restricted and failed refresh without issue changes")
    if os.name=="nt":
        exercise_runner(call,compose,folder)
    print("PASS A11",ident,"zero automatic posts, one approved, one ambiguous without retry")
    print("PASS GitHub import, permissions, external ID, MCP, links, failures, posting controls and restart")

if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    # A cancelled child cannot remove its own Git and TLS fixtures.
    scoped="--scope" in sys.argv
    with (nullcontext(os.environ["DG_PULL_FIXTURE"]) if scoped else tempfile.TemporaryDirectory()) as tmp:
        folder=Path(tmp)
        if scoped and any(folder.iterdir()):
            raise RuntimeError("Expected an empty review workspace")
        setup(folder)
        fixture(folder)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        project="dgtest"+uuid.UUID(os.environ["DG_TEST_UUID"]).hex if scoped else "dggh"+uuid.uuid4().hex
        print("A11",project)
        def compose(*args):
            return subprocess.check_output(["docker","compose","-p",project,"-f","compose.yaml","-f",str(folder/"mock.yaml"),*args],
               text=True,env=dict(os.environ,DEMIGLACE_PORT=str(port))).strip()
        try:
            compose("up","--build","--wait")
            exercise(compose,port,folder)
        finally:
            compose("down","-v","--rmi","local")
    if scoped:
        print("PASS review scope 88")
