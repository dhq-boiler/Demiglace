"""Read-only Git export and the document decision workflow, using an isolated repository and Docker stack."""
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import ssl
import subprocess as sp
import tempfile
import uuid
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from access_test import project_api
from git_documents import KINDS, git, publish, snapshot


def create_repository(repo):
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "config", "user.name", "Synthetic Test")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "config", "core.hooksPath", str(repo/"no-hooks"))

    def save(message, files):
        for name, body in files.items():
            path = repo/name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(body.encode())
        git(repo, "add", "--all")
        git(repo, "commit", "-qm", message)
        return git(repo, "rev-parse", "HEAD").decode().strip()

    save("初版", {
        "docs/requirements/README.md": "# 注文の受付\n\n### 要求 R-001\n- 要求：まとめて注文を送る\n- 要件：上限は10件\n",
        "docs/requirements/limits.md": "# 件数の上限\n\n11件目は追加できません。\n",
        "docs/basic.md": "# 注文画面\n\n### 要求 R-001\n- 設計：件数を表示\n",
        "docs/design/処理.md": "# 登録処理\n\n### 要求 R-001\n- 検証方法：11件を送る\n- 期待結果：受付を拒否\n",
        "docs/design/file.txt": "not-disclosed", "outside.md": "not-disclosed",
        "docs/design/a.md": "書"*47999, "docs/design/b.md": "字"*48000})
    return save


def check_export(repo, directory, save):
    config = dict(project=str(uuid.uuid4()), repository=str(repo), label="注文サービス", target="main",
                  paths=dict(requirements="docs/requirements", basic="docs/basic.md", detailed="docs/design"))
    original = snapshot(config)
    assert len(original["trees"][0]["files"]) == 6 and "not-disclosed" not in str(original)
    save("制限を超えた章", {"docs/design/b.md":"字"*48001})
    for c in [config, dict(config, paths=dict(config["paths"], basic="../outside.md")), dict(config, target="-V")]:
        try:
            snapshot(c)
        except ValueError:
            continue
        raise AssertionError("invalid snapshot")
    save("境界の章を保存", {"docs/design/b.md":"字"*48000})
    (repo/"docs/basic.md").write_text("not-disclosed", encoding="utf8")
    assert "not-disclosed" not in str(snapshot(config))
    git(repo, "restore", "docs/basic.md")
    git(repo, "remote", "add", "origin", repo.as_uri())
    config.update(remote="origin")
    remote = snapshot(config)
    assert remote["trees"] == snapshot({k:v for k,v in config.items() if k!="remote"})["trees"]
    assert remote["trees"] is snapshot(config,remote)["trees"]
    assert not (repo/".git/FETCH_HEAD").exists()
    print("PASS G1 local and remote fetch, committed Markdown only, 47999/48000/48001, invalid paths and refs")
    return config


def exercise(compose, repo, directory, save, config):
    compose("up", "--build", "--wait", "web")
    port=compose("port", "silverhamu", "8443").rsplit(":",1)[1]
    tls=ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))
    key,call=project_api(compose,port,tls)
    owner=key("owner")
    project=call(owner,"","POST",dict(name="注文サービス"))["id"]
    base="/"+project
    call(owner,base+"/workspace-display","PUT",dict(revision=0,level=0,extras=["documents"]))
    doc=base+"/documents"
    config["project"]=project
    file=directory/(project+".json")

    def setup(name,roles):
        token=key(name)
        revision=call(owner,base+"/members")["revision"]
        call(owner,base+"/members/"+name,"PUT",dict(roles=roles,sensitive=[],revision=revision),204)
        call(token,base+"/accept?revision="+str(revision+1),"POST",expect=204)
        return token
    member=setup("editor",["write"])
    both=setup("both",["pm","po"])
    audit=setup("auditor",["audit"])
    analyst=setup("analyst",["read"])
    roster=call(owner,base+"/issue-agents")
    aid=next(x["id"] for x in roster["owners"] if x["account"]=="analyst")
    call(owner,base+"/issue-agents","PUT",dict(owner=aid,name="impact-bot",permissions=["impact"],revision=roster["revision"]))
    token=call(analyst,base+"/clients","POST",dict(name="impact-bot",agentName="impact-bot",minutes=15,scopes=["impact"]))["token"]

    def external(change=None,expect=200):
        items=[dict(kind=k,impact="affected",evidence="章を確認",recommendation="上限を確認") for k in KINDS]
        req=Request(f"https://127.0.0.1:{port}/api/integration/document-impact",
                    json.dumps(dict(requestId=change["id"],impacts=items)).encode() if change else None,
                    {"Authorization":"Bearer "+token,"Content-Type":"application/json"})
        try:
            res=urlopen(req,timeout=10,context=tls)
        except HTTPError as e:
            res=e
        with res:
            assert res.status==expect,(res.status,expect)
            if expect==200:
                return json.load(res)

    def ui(mode):
        if os.environ.get("DG_WORK_UI")!="1":
            return False
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve()))
        sp.run(["node","ops/git_documents_ux.cjs"],input=json.dumps(dict(mode=mode,project=project,
            owner=owner,member=member,port=port)),text=True,env=env,check=True)
        return True

    def proposal(which=0,previous=None):
        data=call(owner,doc)
        f=data["git"]["feed"]
        assert f["fresh"]
        return dict(latest=data["latest"],branch=f["trees"][which]["branch"],commit=f["trees"][which]["commit"],
                    paths=f["paths"],target=f["target"],repository=f["repository"],reason="変更の根拠",
                    replace=previous and previous["id"])

    def submit(who,request):
        preview=call(who,doc+"/git/preview","POST",request)
        return call(who,doc+"/git","POST",dict(request,digests=preview["pin"]["digests"]))["change"]

    def vote(change,role,expect=200):
        return call(both,doc+"/decisions","POST",dict(requestId=change["id"],action="approve",role=role),expect)

    def integrate(change,sha,who=member,expect=200):
        return call(who,doc+"/decisions","POST",dict(requestId=change["id"],action="publish",integratedCommit=sha),expect)

    assert call(owner,doc)["git"] is None
    first_sha=publish(config,directory)["trees"][0]["commit"]
    assert call(member,doc)["git"] is None
    request=proposal()
    for who in (audit,member):
        call(who,doc+"/git/preview","POST",request,403)
    call(owner,doc+"/git/preview","POST",dict(request,paths=["../","a","b"]),400)
    call(owner,doc+"/git","POST",dict(request,digests=["a"]*3),409)
    call(owner,doc+"/git/preview","POST",dict(request,commit="1"*40),409)
    if ui("setup"):
        first=call(owner,doc)["change"]
    else:
        first=submit(owner,request)
    assert first["git"]["commit"]==first_sha and first["status"]=="pending"
    assert call(both,doc)["git"]["feed"]["fresh"]
    legacy=dict(origin="basic",reason="内部の変更",changes=[dict(kind="basic",body="書き換え")],latest=1)
    call(owner,doc,"POST",dict(legacy,replace=first["id"]),409)
    assert not call(member,doc)["current"][0]["revision"]
    vote(first,"pm",409)
    job=external()
    assert job["requestId"]==first["id"] and job["changes"]==first["changes"] and "not-disclosed" not in str(job)
    external(first)
    vote(first,"pm")
    integrate(first,first_sha,expect=409)
    published=vote(first,"po")
    assert published["git"]["current"]["integratedCommit"]==first_sha
    old=published["current"]
    assert [len(x["chapters"]) for x in old]==[2,1,3]
    call(member,doc,"POST",legacy,409)
    call(member,doc+"/git/preview","POST",dict(proposal(),paths=["docs/requirements/limits.md","docs/basic.md","docs/design"]),403)
    call(member,doc+"/git/preview","POST",proposal(),400)
    print("PASS G2 manager-only link, project source and preview binding, legacy writes blocked, initial gated approval")
    if ui("read"):
        print("PASS G5 initial settings and preview, three views, trace, mobile, desktop and reduced motion")

    git(repo,"switch","-qc","topic")
    config.update(proposal="topic")
    save("上限を20件へ",{"docs/requirements/limits.md":"# 件数の上限\n\n21件目は追加できません。"})
    publish(config,directory)
    second=submit(member,proposal(1))
    assert [c["kind"] for c in second["changes"]]==["requirements"]
    external(second)
    vote(second,"pm")
    waiting=vote(second,"po")
    assert waiting["change"]["status"]=="pending" and waiting["current"]==old
    assert call(both,doc+"/notifications")["task"]["stage"]=="integration"
    integrate(second,first_sha,expect=409)
    save("上限を30件へ",{"docs/requirements/limits.md":"# 件数の上限\n\n31件目は追加できません。"})
    publish(config,directory)
    assert not call(owner,doc)["git"]["match"]["valid"]
    assert not call(both,doc+"/pending")["git"]["valid"]
    assert call(both,doc+"/notifications")["task"]["stage"]=="gitCheck"
    third=submit(member,proposal(1,second))
    notices=call(both,doc+"/notifications")
    assert notices["results"][-1]["stage"]=="superseded" and notices["task"]["stage"]=="analysis"
    assert third["analysis"] is None and not third["approvals"]
    assert call(audit,doc+"?number=2")["change"]["status"]=="superseded"
    external(second,409)
    external(third)
    vote(third,"pm")
    vote(third,"po")
    git(repo,"switch","-q","main")
    save("別章の先行変更",{"docs/basic.md":"# 別の画面"})
    git(repo,"merge","--no-ff","-qm","統合","topic")
    different=publish(config,directory)["trees"][0]["commit"]
    integrate(third,different,expect=409)
    assert call(member,doc)["current"]==old
    save("未承認の別章を元に戻す",{"docs/basic.md":old[1]["chapters"][0]["body"]})
    git(repo,"branch","-d","topic")
    merged=publish(config,directory)["trees"][0]["commit"]
    assert merged!=third["git"]["commit"]
    integrate(third,different,expect=409)
    integrate(third,merged,audit,403)
    assert call(both,doc+"/notifications")["task"]["stage"]=="publish"
    if ui("publish"):
        accepted=call(member,doc)
    else:
        accepted=integrate(third,merged)
    integrate(third,merged,expect=409)
    assert [x["revision"] for x in accepted["current"]]==[2,1,1]
    assert accepted["git"]["current"]["integratedCommit"]==merged
    assert accepted["change"]["before"]==old
    notices=call(both,doc+"/notifications")
    assert not notices["task"] and notices["results"][-1]["stage"]=="approved"
    print("PASS G2 #180 Git integration, stale reference, replacement, publish and approval notifications")
    print("PASS G3 re-review on moved HEAD, both approvals, no partial integration, merged contents across all chapters, branch deletion")
    save("直接変更",{"docs/basic.md":"# 新しい画面"})
    publish(config,directory)
    assert call(member,doc)["git"]["feed"]["trees"][0]["changed"]
    fourth=submit(member,proposal())
    save("再変更",{"docs/basic.md":"# 別案"})
    publish(config,directory)
    external(fourth,409)
    assert not external()["pending"]
    assert call(member,doc)["current"]==accepted["current"]
    call(member,doc+"/decisions","POST",dict(requestId=fourth["id"],action="withdraw"))
    data=json.loads(file.read_text(encoding="utf8"))
    data["fetchedAt"]=(datetime.now(timezone.utc)-timedelta(minutes=16)).isoformat()
    file.write_text(json.dumps(data),encoding="utf8")
    assert not call(owner,doc)["git"]["feed"]["fresh"]
    data["project"]=str(uuid.uuid4())
    data["fetchedAt"]=datetime.now(timezone.utc).isoformat()
    file.write_text(json.dumps(data),encoding="utf8")
    assert call(owner,doc)["git"]["feed"] is None
    file.write_text("{",encoding="utf8")
    assert call(owner,doc)["current"]==accepted["current"]
    try:
        publish(dict(config,remote="missing"),directory)
        raise AssertionError("missing remote")
    except ValueError:
        pass
    compose("up","--force-recreate","--no-deps","--wait","web")
    offline=call(member,doc)
    assert offline["git"]["feed"] is None and offline["current"]==accepted["current"]
    assert call(audit,doc+"?number=1")["change"]["git"]["integratedCommit"]==first_sha
    ui("offline")
    publish(config,directory)
    assert call(member,doc)["git"]["feed"]["fresh"]
    print("PASS G4 stale, cross-project, corrupt and failed export, direct Git edit, stale AI report, offline restart and recovery")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as root:
        repo=Path(root)/"repository"
        directory=Path(root)/"snapshots"
        repo.mkdir()
        directory.mkdir()
        save=create_repository(repo)
        config=check_export(repo,directory,save)
        name="dgtest"+uuid.UUID(os.environ["DG_TEST_UUID"]).hex if "DG_TEST_UUID" in os.environ else "dggitdocs"+uuid.uuid4().hex
        def compose(*args,failure=False,stdin=None):
            proc=sp.run(["docker","compose","-p",name,"-f","compose.yaml","-f","compose.git-documents.yaml",*args],
                text=True,env=dict(os.environ,DEMIGLACE_PORT="0",DEMIGLACE_GIT_DOCUMENTS=str(directory.resolve())),
                input=stdin,stdout=sp.PIPE)
            assert (proc.returncode!=0)==failure
            return proc.stdout.strip()
        try:
            exercise(compose,repo,directory,save,config)
        finally:
            compose("down","-v","--rmi","local")
