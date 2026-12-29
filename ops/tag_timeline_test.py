"""Tag timelines for members and anonymous visitors in a disposable Compose project."""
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


def upgrade(compose,override,call,owner,old,url):
    project="/"+call(owner,"","POST",dict(name="Legacy tag fixture"))["id"]
    def api(path,method="GET",body=None):
        return call(owner,project+path,method,body)
    names=["feature","security","ai","testing"]
    colors=["#1144aa","#997700","#228833","#dd4477"]
    for n,label in enumerate(names):
        catalog=api("/tags","POST",dict(revision=n,label=label,color=colors[n]))
    ids=[t["id"] for t in catalog["items"]]
    fields=dict(title="Legacy four tags",tags=ids)
    override.write_text(json.dumps(dict(services=dict(web=dict(image=old)))))
    try:
        compose("up","--no-deps","--no-build","--pull","never","--wait","web")
        path="/issues/"+api("/issues","POST",dict(fields=fields))["id"]
        api(path,"PUT",dict(revision=1,tagRevision=0,fields=dict(fields,title="Edited",tags=ids[1:])))
        api(path+"/tags","PUT",dict(revision=2,tagRevision=0,catalogRevision=4,tags=ids[2:]))
        assert api(path)["tagRevision"]==1
    finally:
        override.unlink()
    compose("up","--no-deps","--no-build","--wait","web")
    def timeline():
        return [e["tagDelta"] for e in api(path+"/timeline")["items"] if e["kind"]=="tags"]
    original=timeline()
    assert len(original)==3 and original[0]==dict(added=names,removed=[],
        palette=dict(added=colors,removed=[],recovered=True))
    assert original[1]["removed"]==["feature"] and original[1]["palette"]["recovered"]
    assert original[2]["removed"]==["security"] and not original[2]["palette"]["recovered"]
    api("/tags","POST",dict(revision=4,id=ids[2],label="renamed",color="#123456"))
    api("/tags","POST",dict(revision=5,id=ids[0],remove=True))
    api("/tags","POST",dict(revision=6,label="feature",color="#abcdef"))
    assert timeline()==original and api(path)["item"]["revision"]==2
    print("PASS legacy issue creation, edit and tag-only removal survive rename, deletion and name reuse",flush=True)
    subprocess.run(["node","ops/tag_timeline_ux.cjs"],check=True,timeout=90,
        input=json.dumps(dict(url=url,owner=owner,project=project[1:],legacy=names)).encode(),
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))


def exercise(compose, override):
    compose("up", "--build", "--wait", "web")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    tls = ssl.create_default_context(cadata=compose("exec","-T","web","cat","/vault/server.pem"))
    url = f"https://127.0.0.1:{port}"
    key, call = project_api(compose, port, tls)
    owner, po = key("owner"), key("tagguardian")
    if old:=os.environ.get("DG_LEGACY_TAG_IMAGE"):
        upgrade(compose,override,call,owner,old,url)
    project = "/" + call(owner,"","POST",dict(name="Tag timeline fixture"))["id"]
    other = "/" + call(owner,"","POST",dict(name="Separate project"))["id"]
    revision = call(owner,project+"/members")["revision"]
    call(owner,project+"/members/tagguardian","PUT",dict(revision=revision,roles=["po","read","write"],sensitive=[]),204)
    call(po,project+f"/accept?revision={revision+1}","POST",expect=204)
    person = next(m["id"] for m in call(owner,project+"/issues")["candidates"] if m["name"]=="tagguardian")

    def api(path, method="GET", body=None, status=200, user=owner):
        return call(user,project+path,method,body,status)

    catalog = dict(revision=0)
    def tag(label=None, id=None, remove=False):
        nonlocal catalog
        catalog = api("/tags","POST",dict(revision=catalog["revision"],label=label,color="#447766",id=id,remove=remove))
        return next((t["id"] for t in catalog["items"] if t["label"]==label),None)

    past = tag("以前の分類")
    a,b = tag("操作画面"),tag("長い分類名"*8)
    bad = tag("https://example.test/private")
    member = tag("tagguardian")
    hidden = tag("非公開課題の目印")
    foreign = call(owner,other+"/tags","POST",dict(revision=0,label="別案件の目印",color="#445566"))["items"][0]["id"]
    call(owner,other+"/issues","POST",dict(fields=dict(title="別案件",tags=[foreign])))
    listed = api("/issues","POST",dict(fields=dict(title="Timeline fixture",body="公開する本文",tags=[past])))
    path = "/issues/"+listed["id"]
    other_issue = api("/issues","POST",dict(fields=dict(title="Hidden fixture",tags=[hidden])))

    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(DG_PUBLIC_DOGFOODING_PROJECT=project[1:]))))))
    compose("up","--no-build","--no-deps","--wait","web")

    def data(html):
        return json.loads(re.search(r'<script id="guest-data" type="application/json">(.*?)</script>',html,re.S)[1])

    def public():
        with urlopen(url+"/public/dogfooding",context=tls,timeout=10) as response:
            return data(response.read().decode())["items"]

    def publish(history):
        state = api("/guest",user=po)
        plan = dict(revision=state["revision"],publishers=[person],items=[
            dict(id=i["id"],revision=i["revision"],listed=i["id"]!=other_issue["id"],
                 body=i["id"]!=other_issue["id"],history=history and i["id"]!=other_issue["id"],comments=[],ai=False)
            for i in state["items"]])
        preview = api("/guest/preview","POST",plan,user=po)
        api("/guest/publish","POST",dict(revision=state["revision"],preview=preview["id"]),user=po)
        assert public()==data(preview["html"])["items"]

    def changes(events):
        return [e["tagDelta"] for e in events if e["kind"]=="tags"]

    def guest_events(number=1):
        return next(i["events"] for i in public() if i["number"]==number)

    def delta(added=(),removed=()):
        return dict(added=list(added),removed=list(removed),palette=dict(
            added=["#447766"]*len(added),removed=["#447766"]*len(removed),recovered=False))

    publish(False)
    assert guest_events()==[]
    baseline = api("/guest",user=po)["revision"]
    update = dict(revision=1,tagRevision=0,catalogRevision=catalog["revision"])
    api(path+"/tags","PUT",dict(update,tags=[a,b,bad,member]),user=po)
    api(path+"/tags","PUT",dict(update,tags=[b]),409,user=po)
    api(path+"/tags","PUT",dict(update,tagRevision=1,tags=[member,bad,b,a]),user=po)
    live = delta(["操作画面","長い分類名"*8],["以前の分類"])
    assert changes(guest_events())==[live]
    assert api("/guest",user=po)["revision"]==baseline
    assert api(path)["item"]["revision"]==1 and api(path)["tagRevision"]==1

    edited = api(path,"PUT",dict(revision=1,tagRevision=1,guestRevision=baseline,audience="public",
        fields=dict(title="Timeline fixture",body="本文も更新",tags=[b])),user=po)
    assert edited["revision"]==2 and api(path)["tagRevision"]==1
    assert changes(guest_events())==[live,delta(removed=["操作画面"])]
    api(path,"PUT",dict(revision=2,tagRevision=1,fields=dict(title="Timeline fixture",body="本文も更新",tags=[b])),user=po)
    assert len(changes(guest_events()))==2
    tag("画面",id=a)
    tag(id=a,remove=True)

    new = api("/issues","POST",dict(guestRevision=api("/guest",user=po)["revision"],audience="public",
        fields=dict(title="New public fixture",tags=[b])),user=po)
    assert changes(guest_events(2))==[delta(["長い分類名"*8])]
    assert new["revision"]==1
    print("PASS public creation, standalone change, simultaneous content edit, no-op order and rejection",flush=True)

    publish(False)
    assert changes(guest_events())==[live,delta(removed=["操作画面"])]
    publish(True)
    full=[delta(["以前の分類"]),live,delta(removed=["操作画面"])]
    assert changes(guest_events())==full
    publish(True)
    assert changes(guest_events())==full
    assert changes(guest_events(2))==[delta(["長い分類名"*8])]
    publish(False)
    assert changes(guest_events())==full[1:]
    api("/guest/stop","POST",dict(revision=api("/guest",user=po)["revision"]),user=po)
    api(path+"/tags","PUT",dict(revision=3,tagRevision=1,catalogRevision=catalog["revision"],tags=[past,b]),user=po)
    publish(False)
    assert changes(guest_events())==full[1:]
    publish(True)
    public_dump=json.dumps(public(),ensure_ascii=False)
    for forbidden in [project[1:], other[1:],listed["id"], other_issue["id"], person, a, b, bad, hidden,
                      "tagguardian","example.test","Hidden fixture","非公開課題の目印","別案件の目印"]:
        assert forbidden not in public_dump,forbidden
    assert all(set(e)=={"time","kind","before","after","text","tagDelta"}
               for e in guest_events() if e["kind"]=="tags")
    timeline=api(path+"/timeline")["items"]
    assert changes(timeline)==[full[0],delta(["操作画面","長い分類名"*8,"https://example.test/private","tagguardian"],["以前の分類"]),
        delta(removed=["操作画面","https://example.test/private","tagguardian"]),delta(["以前の分類"])]
    assert [e["at"] for e in timeline]==sorted(e["at"] for e in timeline)
    assert all(c["field"]!="tags" for e in timeline for c in e["changes"] or [])
    assert [e["time"] for e in guest_events()]==sorted(e["time"] for e in guest_events())
    print("PASS historical labels, publication scope, safe DTO, old-first order and repeated approval",flush=True)

    snapshot=public()
    compose("restart","web")
    compose("up","--no-build","--wait","web")
    assert public()==snapshot and api(path+"/timeline")["items"]==timeline
    print("PASS Docker restart preserves member and public timelines",flush=True)
    subprocess.run(["node","ops/tag_timeline_ux.cjs"],check=True,timeout=90,
        input=json.dumps(dict(url=url,owner=owner,project=project[1:])).encode(),
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))


    subprocess.run(['node','ops/live_list_ux.cjs'],check=True,timeout=90,
        input=json.dumps(dict(url=url,owner=owner,po=po,project=project[1:],other=other[1:],person=person,
                              tag=b,catalogRevision=catalog['revision'])).encode(),
        env=dict(os.environ,NODE_PATH=str(Path('artifacts/ui/node_modules').resolve())))


if __name__=="__main__":
    name="dgtest"+UUID(os.environ["DG_TEST_UUID"]).hex if "DG_TEST_UUID" in os.environ else "dgtags"+uuid4().hex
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
