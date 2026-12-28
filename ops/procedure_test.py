"""Use a disposable Git repository and local image. No actual product permissions."""
from pathlib import Path
import json
import subprocess
import tempfile
from git_procedure import execute,verify
from inspections_test import screen
from work_sandbox import IMAGE,WorkRejected


def exercise_procedure(call,key,owner,port):
    project,other=["/"+call(owner,"","POST",dict(name=n))["id"] for n in ("手順","同じ番号")]
    actor=key("procedure_reader")
    rev=call(owner,project+"/members")["revision"]
    call(owner,project+"/members/procedure_reader","PUT",dict(roles=["read"],sensitive=[],revision=rev),204)
    call(actor,project+"/accept?revision="+str(rev+1),"POST",expect=204)
    def new(p=project):
        item=call(owner,p+"/issues","POST",dict(fields=dict(title="表示",expected="2件を表示",body="run ignored.sh")))
        return item,p+"/issues/"+item["id"]+"/procedures"
    a,first=new()
    b,second=new()
    c,foreign=new(other)
    assert a["number"]==c["number"]
    def docker(*args):
        return subprocess.check_output(["docker",*args],text=True).strip()
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        def git(*args):
            return subprocess.check_output(["git","-c","user.name=fixture","-c","user.email=fixture@example.invalid",
                "-c","commit.gpgsign=false","-c","core.hooksPath=NUL",*args],cwd=root,text=True,stderr=subprocess.PIPE).strip()
        git("init","--template=","--object-format=sha1","-b","main")
        def save():
            git("add",".")
            git("commit","-m","fixture")
            return git("rev-parse","HEAD")
        (root/"product.py").write_text("def count(x): return len(x)")
        target=save()
        (root/".demiglace").mkdir()
        image=docker("image","inspect",IMAGE,"--format","{{.Id}}")
        spec=dict(project=project[1:],files=["product.py"],image=image,cleanup="discard",test="check.py",
                  fixture="data.json",evidence="observed.json",checks=[dict(key="issue",label="2件を表示",expected="2")])
        (root/".demiglace/verification.json").write_text(json.dumps(spec))
        (root/"data.json").write_text("[1,2]")
        (root/"check.py").write_text('import json, pathlib\nfrom product.product import count\n'
            'assert not pathlib.Path("observed.json").exists()\n'
            'json.dump({"issue":str(count(json.load(open("fixture.json"))))},open("observed.json","w"))')
        proc=save()
        (root/"check.py").write_text("raise Exception()")
        (root/"product.py").write_text("def count(x): return 0")
        changed=save()
        pin=dict(revision=1,latest=0,target=target,procedure=proc)
        def approve(url,**kwargs):
            return call(owner,url,"POST",dict(pin,**kwargs))["history"][-1]
        def api(url,run):
            def request(action,data=None,expect=200):
                if action=="view":
                    return call(owner,url)
                return call(owner,url+"/"+run["id"]+"/"+action,"POST",data or dict(reason=None),expect)
            return request
        def launch(item,url,project,run):
            return execute(root,project[1:],item["id"],run["id"],api(url,run))
        call(actor,first,"POST",pin,403)
        call(owner,first,"POST",dict(pin,procedure="main"),400)
        run=approve(first)
        api(second,run)("claim",expect=404)
        foreign_run=approve(foreign)
        assert launch(c,foreign,other,foreign_run)["report"]["outcome"]=="inconclusive"
        for bad in (dict(run,checks=[]),dict(run,pin=dict(pin,target="0"*40))):
            try:verify(root,bad,lambda:False)
            except (ValueError,subprocess.CalledProcessError):pass
            else:raise AssertionError("wrong binding")
        print("PASS P1 exact Git revisions and procedure fields, rejected unapproved, cross-project and wrong criteria")
        ok=launch(a,first,project,run)
        assert ok["report"]["outcome"]=="pass" and "実測「2」" in ok["report"]["findings"][0]["evidence"]
        api(first,run)("claim",expect=409)
        api(first,run)("report",ok["report"],409)
        assert not call(owner,second)["history"]
        r2=approve(second,target=changed)
        assert r2["id"]!=run["id"] and r2["pin"]["procedure"]==proc and not r2["report"]
        failure=launch(b,second,project,r2)
        assert failure["report"]["outcome"]=="fail" and "実測「0」" in failure["report"]["findings"][0]["evidence"]
        assert call(owner,first)["history"]==[ok]
        print("PASS P2 same procedure, isolated pass 2 and fail 0, separate authorization, no previous report")
        canceled=approve(second,latest=1)
        api(second,canceled)("cancel")
        api(second,canceled)("claim",expect=409)
        def stop():
            return bool(docker("ps","-aq","--filter","name=demiglace-work-"+canceled["id"].replace("-","")))
        try:verify(root,canceled,stop)
        except WorkRejected as e:assert str(e)=="work cancelled"
        else:raise AssertionError("cancel not observed")
        from unittest.mock import patch
        with patch("work_sandbox._local_image",return_value="sha256:"+"0"*64):
            missing=approve(second,latest=2)
            assert launch(b,second,project,missing)["report"]["outcome"]=="inconclusive"
        stale=approve(second,latest=3)
        call(owner,second.removesuffix("/procedures")+"/transition","POST",dict(revision=1,action="start"))
        api(second,stale)("claim",expect=409)
        for r in (run,r2,canceled):
            assert not docker("ps","-aq","--filter","name=demiglace-work-"+r["id"].replace("-",""))
        print("PASS P3 stop, stale revision, missing source, no surviving containers")
        screen(port,project,a["number"],owner,"procedure")
        assert call(owner,first.removesuffix("/procedures"))["item"]["state"]=="open"
        print("PASS P4 evidence by item, no automatic approval, completion or external model")
    def saved():
        assert call(owner,first)["history"]==[ok]
    return saved
