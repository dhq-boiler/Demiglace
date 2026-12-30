"""Public cards, human aliases and the preview memory limit in a disposable Compose project."""
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
from urllib.request import urlopen
from uuid import UUID, uuid4

from access_test import project_api


def exercise(compose, override):
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))
    url = f"https://127.0.0.1:{port}"
    key, call = project_api(compose, port, tls)
    owner, po = key("owner"), key("tagguardian")
    project = "/" + call(owner,"","POST",dict(name="Public card fixture"))["id"]
    revision = call(owner,project+"/members")["revision"]
    call(owner,project+"/members/tagguardian","PUT",dict(revision=revision,roles=["po","read","write"],sensitive=[]),204)
    call(po,project+f"/accept?revision={revision+1}","POST",expect=204)
    person = next(m["id"] for m in call(owner,project+"/issues")["candidates"] if m["name"]=="tagguardian")

    def api(path, method="GET", body=None, status=200, user=owner):
        return call(user,project+path,method,body,status)

    uid = api("/issue-agents")["owners"][0]["id"]
    for revision,name in enumerate(("demiglace-builder","demiglace-pmo")):
        api("/issue-agents","PUT",dict(revision=revision,owner=uid,name=name,permissions=[]))
    pmo=dict(owner=uid,name="demiglace-pmo")
    api("/assignment-routes","PUT",dict(revision=0,directory=2,pmo=pmo,targets={}))
    catalog=api("/tags","POST",dict(revision=0,label="Frontend",color="#23a799"))
    tag=catalog["items"][0]["id"]
    internal=api("/tags","POST",dict(revision=1,label="Restricted",color="#ff7755"))["items"][-1]["id"]
    hidden=api("/issues","POST",dict(fields=dict(title="Invisible",tags=[internal])))
    api("/issues","POST",dict(fields=dict(title="Waiting for assignment",type="task")))
    api("/issues","POST",dict(fields=dict(title="Keyboard navigation",assignee=person,type="bug",priority="urgent",tags=[tag])))
    flow=api("/assignee-flow")
    builder="ai:"+uid+":demiglace-builder"
    edges=[dict(type="feature",state=state,**{"from":src,"to":dst}) for state,src,dst in [
        ("open","",builder),("working",builder,"ai:"+uid+":demiglace-pmo")]]
    edges.extend([dict(type="feature",state=state,**{"from":src,"to":dst}) for state,src,dst in [
        ("open","",person),("working",person,"ai:"+uid+":demiglace-pmo")]])
    policy=api("/assignee-flow","PUT",dict(revision=flow["current"]["revision"],flowRevision=flow["flowRevision"],
        directory=flow["directory"],reviewHandoff=True,startReview=False,edges=edges))["current"]
    for title,assignee,agent in [("Review feature",uid,"demiglace-builder"),("Manual review",person,None)]:
        assigned=api("/issues","POST",dict(handoffRevision=policy["revision"],fields=dict(title=title,
            assignee=assignee,agentName=agent,type="feature",priority="high",body="- [ ] Check")))
        for action in ("start","review"):
            assigned=api("/issues/"+assigned["id"]+"/transition","POST",dict(revision=assigned["revision"],action=action,reason="Test"))
        assert assigned["reviewTransfer"]["implementerAgent"]==agent
        assert assigned["reviewTransfer"]["implementer"]==assignee
    override.write_text(json.dumps(dict(services=dict(web=dict(mem_limit="192m",
        environment=dict(DG_PUBLIC_DOGFOODING_PROJECT=project[1:]))))))
    compose("up","--no-build","--no-deps","--wait","web")

    def plan(aliases):
        state=api("/guest",user=po)
        return dict(revision=state["revision"],aliases=aliases,publishers=[person],items=[
            dict(id=i["id"],revision=i["revision"],listed=i["id"]!=hidden["id"],
                 body=i["id"]!=hidden["id"],history=False,comments=[],ai=False)
            for i in state["items"]])

    def data(html):
        raw=re.search(r'<script id="guest-data" type="application/json">(.*?)</script>',html,re.S)[1]
        for private in [person,project[1:],uid,tag,hidden["id"],"tagguardian","Invisible","Restricted","assigneeName","implementerName"]:
            assert private not in raw,private
        return json.loads(raw)["items"]

    def public():
        with urlopen(url+"/public/dogfooding",context=tls,timeout=15) as response:
            return data(response.read().decode())

    def publish(aliases):
        request=plan(aliases)
        result=api("/guest/preview","POST",request,user=po)
        api("/guest/publish","POST",dict(revision=request["revision"],preview=result["id"]),user=po)
        assert public()==data(result["html"])
        return public()

    for alias in ["tagguardian",person,"invalid@example.test"," "]:
        api("/guest/preview","POST",plan({person:alias}),422,po)
    api("/guest/preview","POST",plan({str(uuid4()):"Foreign"}),403,po)
    api("/guest/preview","POST",plan({person:"Sky"}),403,owner)
    anonymous=publish({})
    assert [x["number"] for x in anonymous]==[4,3,2,1]
    assert [x["state"] for x in anonymous]==["review","review","open","open"]
    transferred,ai,manual,unassigned=[x["card"] for x in anonymous]
    assert unassigned["assigned"] is None and unassigned["implementation"] is None
    assert transferred["implementation"]==dict(agent=None,alias=None)
    assert transferred["assigned"]==ai["assigned"]
    assert ai["assigned"]==dict(agent="demiglace-pmo",alias=None)
    assert ai["implementation"]==dict(agent="demiglace-builder",alias=None)
    assert manual==dict(priority="urgent",tags=[dict(label="Frontend",color="#23a799")],
                        assigned=dict(agent=None,alias=None),implementation=None)
    print("PASS G1 public roles, tags, priority and assignment with no personal identifiers")
    api("/name","PUT",dict(revision=0,name="Internal new name"))
    aliases={person:"Sky",uid:"River"}
    unchanged=api("/guest/preview","POST",plan(aliases),user=po)
    assert "Internal new name" not in unchanged["html"] and "Public card fixture" in unchanged["html"]
    renamed=api("/guest/preview","POST",dict(plan(aliases),updateName=True),user=po)
    assert "Internal new name" in renamed["html"]
    print("PASS G2 preserve the approved public name unless the PO previews a rename")
    original=plan(aliases)
    stale=api("/guest/preview","POST",original,user=po)
    api("/tags","POST",dict(revision=2,id=tag,label="Frontend",color="#332277"))
    api("/guest/publish","POST",dict(revision=original["revision"],preview=stale["id"]),409,po)
    assert public()[2]["card"]["assigned"]["alias"] is None
    print("PASS G2 PO-only, invalid names, unlisted issues and stale preview rejected")
    subprocess.run(["node","ops/guest_cards_ux.cjs"],check=True,timeout=90,
        input=json.dumps(dict(url=url,project=project[1:],po=po)).encode(),
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))
    rows=publish(aliases)
    assert api("/guest",user=po)["publicName"]=="Public card fixture"
    assert rows[2]["card"]["assigned"]["alias"]=="Sky"
    assert rows[0]["card"]["implementation"]["alias"]=="Sky"
    assert rows[0]["card"]["assigned"]["alias"]=="River"
    for key in ("assigned","implementation"):
        assert rows[1]["card"][key]["alias"]=="River"
    for row in publish({}):
        for role in ("assigned","implementation"):
            assert not (row["card"][role] or {}).get("alias")
    print("PASS G4 public names follow reviewed aliases, withdrawal takes effect immediately")
    for i in range(71):
        api("/issues","POST",dict(fields=dict(title="Pressure "+str(i),body="合成表示"*1980+"🧭")))
    large=publish({})
    assert len(large)==75 and large[0]["body"].endswith("🧭")
    assert sum(len(r["body"] or "") for r in large)>560000
    print("PASS G5 192 MiB preview, publish and reread with over 3.3 MB public data")


if __name__=="__main__":
    name="dgtest"+UUID(os.environ["DG_TEST_UUID"]).hex if "DG_TEST_UUID" in os.environ else "dgcards"+uuid4().hex
    env=dict(os.environ,DEMIGLACE_PORT="0")
    with tempfile.TemporaryDirectory() as folder:
        override=Path(folder)/"public.json"
        def compose(*args,failure=False):
            files=["-f","compose.yaml"]
            if override.exists(): files.extend(["-f",str(override)])
            result=subprocess.run(["docker","compose","-p",name,*files,*args],env=env,stdout=subprocess.PIPE,text=True)
            assert (result.returncode!=0)==failure,args
            return result.stdout.strip()
        try:
            exercise(compose,override)
        finally:
            compose("down","-v","--rmi","local")
