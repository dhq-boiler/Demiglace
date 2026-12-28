import hashlib
import json
import subprocess
import sys
from pull_combination import git


def fixture(folder):
    root=folder/"origin"
    root.mkdir()
    git(root,"init","--bare","--template=","--object-format=sha1","-b","main")
    base=git(root,"commit-tree",git(root,"mktree"),"-m","base")
    git(root,"update-ref","refs/heads/main",base)
    responses={}
    for n in [21,22,23]:
        blob=git(root,"hash-object","-w","--stdin",data=str(n).encode())
        tree=git(root,"mktree",data=f"100644 blob {blob}\tpart{n}\n".encode())
        head=git(root,"commit-tree",tree,"-p",base,"-m",str(n))
        git(root,"update-ref",f"refs/heads/p{n}",head)
        merge=git(root,"commit-tree",tree,"-p",base,"-p",head,"-m","preview")
        responses[f"/repos/demo/test/pulls/{n}"]=dict(id=n,number=n,state="open",merged=False,
            draft=False,html_url=f"https://github.com/demo/test/pull/{n}",mergeable=True,merge_commit_sha=merge,
            base=dict(repo=dict(full_name="demo/test"),ref="main",sha=base),
            head=dict(repo=dict(full_name="demo/test"),ref=f"p{n}",sha=head))
        responses[f"/repos/demo/test/git/commits/{merge}"]=dict(sha=merge,tree=dict(sha=tree),
            parents=[dict(sha=base),dict(sha=head)])
    (folder/"tls"/"combination.json").write_text(json.dumps(responses))


def exercise_combination(call,p,judge,folder):
    issue=call(p+"/issues",dict(fields=dict(title="Combined")))["id"]
    detail=p+"/issues/"+issue
    path=p+"/github"
    def row(n):
        return next(x for x in call(path+"/queue")["rows"] if x["link"]["reference"]==str(n))
    def order(n,rank):
        r=row(n)
        call(path+"/"+issue+"/plan",dict(action="order",url=r["link"]["url"],poll=r["poll"],
            revision=(r["plan"] or {}).get("revision",0),rank=rank),method="PUT")
    for n in (23,21,22):
        url=f"https://github.com/demo/test/pull/{n}"
        call(path,dict(issue=issue,url=url))
        call(path+"/"+issue+"/pull",dict(url=url))
        order(n,n)
    for rev,action in enumerate(("start","review"),1):
        call(detail+"/transition",dict(revision=rev,action=action))
    call(detail+"/rechecks",dict(action="request",revision=3,sequence=0,entries=0))
    reviewer=call(p+"/clients",dict(name="combined",minutes=30,scopes=["govern"],model="demo-v1",issue=issue),token=judge)["token"]
    def get():
        return call("/api/integration/rechecks/get",dict(issue=issue),token=reviewer)
    def candidate(request,name):
        root=folder/"origin"
        before=git(root,"show-ref")
        dest=folder/name
        proc=subprocess.run([sys.executable,"ops/pull_combination.py",root,dest],input=json.dumps(request).encode(),
            capture_output=True,check=True,timeout=30)
        proof=json.loads(proc.stdout)
        assert before==git(root,"show-ref")
        assert git(dest,"rev-parse","HEAD^{tree}")==proof["combinedTree"]
        assert [git(dest,"show",f"HEAD:part{n}") for n in range(21,24)]==["21","22","23"]
        return proof
    req=get()
    assert [x["rank"] for x in req["combination"]["parts"]]==[21,22,23]
    bad=json.loads(json.dumps(req))
    bad["combination"]["parts"].reverse()
    rejected=subprocess.run([sys.executable,"ops/pull_combination.py",folder/"origin",folder/"tampered"],
        input=json.dumps(bad).encode(),capture_output=True,timeout=10)
    assert rejected.returncode and b"manifest mismatch" in rejected.stderr and not (folder/"tampered").exists()
    original=candidate(req,"first")
    answer=dict(issue=issue,requestId=req["id"],outcome="pass",report="Three fixture files checked",
        artifact=hashlib.sha256(b"212223").hexdigest(),
        findings=[dict(key=c["key"],status="pass",evidence="21,22,23") for c in req["criteria"]])
    submit="/api/integration/rechecks/answer"
    call(submit,dict(answer,**original,tree="a"*40),400,reviewer)
    call(submit,dict(answer,combinationId=original["combinationId"]),400,reviewer)
    order(23,20)
    call(submit,dict(answer,**original),409,reviewer)
    latest=candidate(get(),"second")
    assert original["combinedTree"]==latest["combinedTree"] and original["combinationId"]!=latest["combinationId"]
    rpc=dict(jsonrpc="2.0",id=1,method="tools/call",params=dict(name="answer_recheck",arguments=dict(answer,**latest)))
    receipt=json.loads(call("/mcp",rpc,token=reviewer)["result"]["content"][0]["text"])
    call(submit,dict(answer,**latest),409,reviewer)
    for n in (21,22,23):
        r=row(n)
        assert r["reason"]=="noProof" and r["combination"]["state"]=="matched"
        assert r["combination"]["digest"]==receipt["digest"]
    assert call(detail)["item"]["state"]=="review"
    print("PASS #88 real Git three-PR candidate, unchanged refs, order pin even for identical trees, separate proof")
    return row,order
