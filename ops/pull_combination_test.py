import hashlib
import json
import subprocess
import sys
from pathlib import Path
from pull_combination import git


def fixture(folder):
    root=folder/"origin"
    root.mkdir()
    git(root,"init","--bare","--template=","--object-format=sha1","-b","main")
    files=[]
    for f in sorted(Path("experiments/governance").iterdir()):
        if f.is_file():
            obj=git(root,"hash-object","-w","--stdin",data=f.read_bytes())
            files.append(f"100644 blob {obj}\t{f.name}\n")
    gov=git(root,"mktree",data="".join(files).encode())
    exp=git(root,"mktree",data=f"040000 tree {gov}\tgovernance\n".encode())
    entry=f"040000 tree {exp}\texperiments\n"
    base=git(root,"commit-tree",git(root,"mktree",data=entry.encode()),"-m","base")
    git(root,"update-ref","refs/heads/main",base)
    responses={}
    for n in [21,22,23,24]:
        blob=git(root,"hash-object","-w","--stdin",data=str(n).encode())
        tree=git(root,"mktree",data=(entry+f"100644 blob {blob}\tpart{n}\n").encode())
        head=git(root,"commit-tree",tree,"-p",base,"-m",str(n))
        git(root,"update-ref",f"refs/heads/p{n}",head)
        merge=git(root,"commit-tree",tree,"-p",base,"-p",head,"-m","preview")
        responses[f"/repos/demo/test/pulls/{n}"]=dict(id=n,number=n,state="open",merged=False,
            draft=False,html_url=f"https://github.com/demo/test/pull/{n}",mergeable=True,merge_commit_sha=merge,
            base=dict(repo=dict(full_name="demo/test"),ref="main",sha=base),
            head=dict(repo=dict(full_name="demo/test"),ref=f"p{n}",sha=head))
        responses[f"/repos/demo/test/git/commits/{merge}"]=dict(sha=merge,tree=dict(sha=tree),
            parents=[dict(sha=base),dict(sha=head)])
    previous=base
    for n in (23,21,22):
        path=f"/repos/demo/test/pulls/{n}"
        pr=responses[path]
        head=pr["head"]["sha"]
        tree=git(root,"merge-tree","--write-tree",previous,head)
        def merged(mode,content,parents):
            args=[arg for parent in parents for arg in ("-p",parent)]
            sha=git(root,"commit-tree",content,*args,"-m",mode)
            responses[f"/repos/demo/test/git/commits/{sha}"]=dict(sha=sha,tree=dict(sha=content),
                parents=[dict(sha=x) for x in parents])
            responses[mode+path]=dict(pr,merged=True,state="closed",merge_commit_sha=sha,base=dict(pr["base"],sha=sha))
            return sha
        if n==22:
            merged("squash",tree,[previous])
            merged("wrongbase",tree,[base,head])
            merged("edited",git(root,"rev-parse",head+"^{tree}"),[previous,head])
        previous=merged("integrate",tree,[previous,head])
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
    report=next(e for e in call(detail+"/timeline")["items"] if e["kind"]=="rechecked")
    assert "PR #23 → demo/test PR #21 → demo/test PR #22" in report["text"]
    assert latest["combinedTree"] in report["text"] and report["sequence"]==1
    print("PASS #88 real Git three-PR candidate, unchanged refs, order pin even for identical trees, separate proof")
    return row,order


def exercise_runner(call,compose,folder):
    import secrets
    import shutil
    import uuid
    from unittest.mock import patch
    from justice_runner import once, fingerprint

    p="/"+call("",dict(name="Automatic"))["id"]
    (folder/"config"/(p[1:]+".json")).write_text(json.dumps(dict(repositories=["demo/test"],token="fixture")))
    token="dj1."+secrets.token_hex(32)
    mock=folder/"mock.yaml"
    env=dict(DG_JUDGE_PROJECT=p[1:],DG_JUDGE_DIGEST=hashlib.sha256(token.encode()).hexdigest(),
             DG_JUDGE_ACTOR=str(uuid.uuid4()))
    marker="      SSL_CERT_FILE:"
    mock.write_text(mock.read_text().replace(marker,"".join(f"      {k}: {v}\n" for k,v in env.items())+marker))
    compose("up","-d","--no-deps","--no-build","--wait","web")
    def post(body):
        return call(p+"/review-runner",body,token=token)
    assert not post(dict(action="claim"))["available"]
    other=call(p+"/issues",dict(fields=dict(title="Other")))["id"]
    issue=call(p+"/issues",dict(fields=dict(title="Offline 2")))["id"]
    detail=p+"/issues/"+issue
    path=p+"/github"
    def order(n,rank):
        r=next(x for x in call(path+"/queue")["rows"] if x["link"]["reference"]==str(n))
        call(path+"/"+issue+"/plan",dict(action="order",url=r["link"]["url"],poll=r["poll"],
             revision=(r["plan"] or {}).get("revision",0),rank=rank),method="PUT")
    for n in (21,22,23):
        url=f"https://github.com/demo/test/pull/{n}"
        call(path,dict(issue=issue,url=url))
        call(path+"/"+issue+"/pull",dict(url=url))
        order(n,n)
    for revision,action in enumerate(("start","review"),1):
        call(detail+"/transition",dict(revision=revision,action=action))
    reviews=detail+"/rechecks"
    def request(seq):
        assert call(reviews,dict(action="request",revision=3,sequence=seq,entries=0))["automatic"]
    work=folder/"auto"/"suite"
    shutil.copytree("experiments/governance",work/"experiments/governance",ignore=shutil.ignore_patterns("__pycache__"))
    tree=git(folder/"second","rev-parse","HEAD^{tree}")
    config=dict(versions={issue:[2,3]},sha256=fingerprint(work))
    with patch("justice_ai.codex",return_value=dict(outcome="pass",summary="simulation")) as model:
        request(0)
        assert once(post,work,config)=="inconclusive"
        pin=dict(repository="demo/test",source=str(folder/"origin"),tree="0"*40,suite=config["sha256"])
        config["combinations"]={issue:pin}
        request(1)
        assert once(post,work,config)=="inconclusive"
        model.assert_not_called()
        pin["tree"]=tree
        request(2)
        assert once(post,work,config)=="pass"
        model.assert_called_once()
        result=call(reviews)["request"]["response"]
        assert result["combination"]["tree"]==tree and "26件成功" in result["report"]
        assert all(r["combination"]["state"]=="matched" for r in call(path+"/queue")["rows"])
        print("PASS #88 approved Git tree and pinned offline suite, missing and wrong pins skip AI")
        request(3)
        def reorder(body):
            if body["action"]=="answer":
                order(23,20)
            return post(body)
        assert once(reorder,work,config)=="inconclusive"
        result=call(reviews)["request"]["response"]
        assert not result.get("combination") and all(f["status"]=="inconclusive" for f in result["findings"])
        request(4)
        job=post(dict(action="claim"))
        receipt=post(dict(action="answer",issue=issue,requestId=job["requestId"],outcome="pass",
                          artifact=config["sha256"],report="legacy runner"))
        assert receipt["outcome"]=="inconclusive"
        print("PASS #88 automatic result held on order change or missing legacy receipt")

        issue=call(p+"/issues",dict(fields=dict(title="Single PR")))["id"]
        detail=p+"/issues/"+issue
        reviews=detail+"/rechecks"
        first="https://github.com/demo/test/pull/24"
        call(path,dict(issue=other,url=first))
        call(path,dict(issue=issue,url=first))
        call(path+"/"+issue+"/pull",dict(url=first))
        assert all(not r["plan"] or not r["plan"].get("rank")
                   for r in call(path+"/queue")["rows"] if r["link"]["url"]==first)
        for revision,action in enumerate(("start","review"),1):
            call(detail+"/transition",dict(revision=revision,action=action))
        config["versions"][issue]=[3,3]
        single_tree=git(folder/"origin","rev-parse","p24^{tree}")
        config["combinations"][issue]=dict(pin,tree=single_tree)
        model.reset_mock()
        request(0)
        valid=config["combinations"].pop(issue)
        assert once(post,work,config)=="inconclusive"
        model.assert_not_called()
        config["combinations"][issue]=valid
        request(1)
        assert once(post,work,config)=="pass"
        model.assert_called_once()
        result=call(reviews)["request"]["response"]
        assert not result.get("combination") and result["pull"]["tree"]==single_tree
        assert result["pull"]["url"]==first
        rows=[r for r in call(path+"/queue")["rows"] if r["link"]["url"]==first]
        assert len(rows)==2 and sorted(r["reason"] for r in rows)==["matched","noProof"]
        print("PASS #88 single PR automatic proof without explicit rank, same URL on other issue unaffected")

        request(2)
        job=post(dict(action="claim"))
        assert job["single"] and not job["multiple"]
        body=dict(action="answer",issue=issue,requestId=job["requestId"],outcome="pass",
                  artifact=config["sha256"],report="legacy runner")
        call(p+"/review-runner",dict(body,combined=dict(combinationId=job["combination"]["id"],
             combinedTree="f"*40)),409,token=token)
        assert post(body)["outcome"]=="inconclusive"
        request(3)
        def add_second(body):
            if body["action"]=="answer":
                call(path,dict(issue=issue,url="https://github.com/demo/test/pull/22"))
            return post(body)
        assert once(add_second,work,config)=="inconclusive"
        result=call(reviews)["request"]["response"]
        assert not result.get("pull") and not result.get("combination")
        assert all(f["status"]=="inconclusive" for f in result["findings"])
        print("PASS #88 wrong single tree rejected, missing proof and second PR during review held")
