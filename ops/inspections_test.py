"""Isolated inspection of a synthetic, already approved three-document specification."""
from pathlib import Path
import json
import os
import subprocess
from uuid import uuid4


def screen(port,project,number,owner,mode):
    if os.environ.get("DG_WORK_UI")=="1":
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve()))
        subprocess.run(["node","ops/issue_tools_ux.cjs"],env=env,check=True,text=True,
            input=json.dumps(dict(port=port,project=project[1:],number=number,owner=owner,mode=mode)))


def exercise_inspections(call,external,project,other,owner,member,analyst,aid,read,port):
    agents=project+"/issue-agents"
    fields=dict(title="画像の破棄",body="画像を破棄したら消す。10件を超えても登録する。",expected="画面から消える")
    item=call(owner,project+"/issues","POST",dict(fields=fields))
    path=project+"/issues/"+item["id"]
    url=path+"/inspections"
    blocked=call(owner,url)
    assert blocked["status"]=="unknown" and "未設定" in blocked["block"] and blocked["run"] is None
    bare=call(owner,other+"/issues","POST",dict(fields=fields))
    empty_url=other+"/issues/"+bare["id"]+"/inspections"
    empty=call(owner,empty_url)
    assert empty["status"]=="unknown" and "承認済み文書" in empty["block"]
    call(owner,empty_url,"POST",dict(revision=bare["revision"],latest=0,digest=empty["digest"],sources=["issue","d1"]),409)
    call(member,url.replace(project,other),expect=404)
    register=dict(owner=aid,name="inspect-bot",permissions=["inspect"],revision=call(owner,agents)["revision"])
    call(owner,agents,"PUT",dict(register,permissions=["inspect","read"]),400)
    call(owner,agents,"PUT",register)
    creds=dict(name="inspect-bot",agentName="inspect-bot",minutes=10,scopes=["inspect"])
    token=call(analyst,project+"/clients","POST",creds)["token"]
    def ask():
        data=call(owner,url)
        q=dict(revision=item["revision"],digest=data["digest"],latest=data["latest"],sources=[t["id"] for t in data["texts"]])
        assert call(member,url)["write"] is False
        call(member,url,"POST",q,403)
        assert call(owner,url)["latest"]==data["latest"]
        call(owner,url,"POST",dict(q,digest="stale"),409)
        job=call(owner,url,"POST",q)["run"]
        call(owner,url,"POST",q,409)
        return dict(issue=item["id"],requestId=job["id"])
    def post(q,expect=200,key=token):
        return external(key,q,expect,"/api/integration/inspection/"+("answer" if "findings" in q else "get"))
    q=ask()
    post(q,401,read)
    readonly=call(member,project+"/clients","POST",dict(name="inspect-reader",minutes=5,scopes=["read"]))["token"]
    post(q,403,readonly)
    post(dict(q,requestId=str(uuid4())),409)
    sources=post(q)["sources"]
    assert [s["kind"] for s in sources]==["issue","requirements","basic","detailed"]
    assert all(s["revision"]>0 and s["chapter"] for s in sources)
    assert fields["expected"] in sources[0]["text"]
    print("PASS I1 issue acceptance text, 3 document versions, chapter and access scope")
    row=dict(category="ambiguous",source="issue",quote="画像を破棄したら消す。",test="破棄後に非表示でも、登録前に送信した場合は不合格か",question="送信禁止はいつからか")
    ref=sources[2]
    quote=ref["text"][:60]
    answer=dict(row,category="conflict",quote="10件を超えても登録する。",answerSource=ref["id"],answerQuote=quote,
                question="件数の上限を統一するか",test="11件目を登録できるか")
    missing=dict(row,category="missing",question="既存の上限規定はあるか",test="上限到達時を確認")
    for bad in (dict(row,quote="非表示の引用"),dict(row,source="other"),dict(answer,answerQuote="ない原文"),dict(row,test=""),dict(row,category="ok")):
        post(dict(q,findings=[bad]),400)
    from inspection_agent import inspect
    from unittest.mock import patch
    def synthetic(args,**settings):
        assert "shell_tool" in args and "read-only" in args and b"requestId" not in settings["input"]
        Path(args[args.index("-o")+1]).write_text(json.dumps(dict(findings=[
            dict(answerSource=None,answerQuote=None,**row),answer,dict(answerSource=None,answerQuote=None,**missing)])),encoding="utf8")
    with patch("inspection_agent.subprocess.run",side_effect=synthetic):
        reply=inspect(post(q),"model")
    assert post(reply)["received"]
    post(reply,409)
    assert call(owner,url)["run"]["findings"][1]==answer
    print("PASS I2 three categories, exact quotes, alternate tests, decision and cited answer, forged quotes rejected")
    def vote(index,choice,reason,status=200,who=owner):
        return call(who,url+"/decisions","POST",dict(requestId=q["requestId"],index=index,choice=choice,reason=reason),status)
    vote(0,"adopt","",400)
    vote(0,"adopt","閲覧者",403,member)
    vote(0,"hold","調査中")
    vote(0,"adopt","登録前の送信禁止を追記")
    vote(0,"dismiss","変更",409)
    vote(1,"hold","上限の確認待ち")
    done=vote(2,"dismiss","上限規定は既存の文書にあり誤検出")
    assert [done["run"]["choices"][str(i)]["choice"] for i in range(3)]==["adopt","hold","dismiss"]
    screen(port,project,item["number"],owner,"inspection")
    assert call(owner,url)["revision"]==item["revision"]
    print("PASS I3 adopt, defer, dismiss false positive, proposal draft and original issue unchanged")
    q=ask()
    post(dict(q,findings=[],failed=True))
    failed=call(owner,url)
    assert failed["status"]=="unknown" and failed["run"]["failure"]=="分析失敗" and failed["run"]["findings"] is None
    assert call(owner,url+"?number=1")["status"]=="stale"
    screen(port,project,item["number"],owner,"inspectionFailed")
    q=ask()
    call(owner,path+"/transition","POST",dict(revision=item["revision"],action="start"))
    post(q,409)
    assert call(owner,url)["status"]=="stale"
    print("PASS I4 missing inspector, permission failure, analysis failure and superseded versions")
    def saved():
        assert call(owner,url+"?number=1")["run"]==done["run"]
    return saved
