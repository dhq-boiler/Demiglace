"""Isolated project tag API and browser regression."""
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

def labels(event):
    change=event["tagDelta"]
    palette=change["palette"]
    assert not palette["recovered"]
    for key in ("added","removed"):
        assert len(change[key])==len(palette[key]) and all(palette[key])
    return {k:change[k] for k in ("added","removed")}

def exercise_classification(api,owner,writer,issues,catalog):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    member=next(m["id"] for m in api(issues)["candidates"] if m["name"]=="reader")
    tags=[t["id"] for t in catalog["items"]]
    assert len(tags)==2
    fields=dict(title="並行分類",assignee=member,estimateHours=5,remainingHours=3)
    issue=api(issues,"POST",dict(fields=fields))
    path=issues+"/"+issue["id"]
    api(path+"/comments","POST",dict(text="保持するコメント"))
    before=api(path)
    assert before["entries"] and before["item"]["fields"]["assignee"]==member
    edit=dict(revision=issue["revision"],tagRevision=0,catalogRevision=catalog["revision"])
    barrier=Barrier(2)

    def compete(pair):
        user,tag=pair
        barrier.wait(timeout=5)
        try:
            return api(path+"/tags","PUT",dict(edit,tags=[tag]),user=user)
        except AssertionError as error:
            if error.args!=(("PUT",path+"/tags",409,200),):
                raise
            return None

    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(compete,zip((owner,writer),tags)))
    winner,=[x for x in results if x]
    assert winner["tagRevision"]==1 and api(path)["item"]["fields"]["tags"]==winner["tags"]
    winning_label=next(t["label"] for t in catalog["items"] if t["id"]==winner["tags"][0])
    assert [labels(e) for e in api(path+"/timeline")["items"] if e["kind"]=="tags"]==[
        dict(added=[winning_label],removed=[])]
    api(path,"PUT",dict(revision=issue["revision"],tagRevision=0,fields=dict(fields,tags=[])),409)
    print("PASS #100 tag concurrency: 同じタグ版で同時に更新し1件のみ成功、他方と古い版からのタグ上書きは409",flush=True)

    rows=api(issues)["items"]
    assert any(not r.get("tags") for r in rows) and any(r["tags"] for r in rows)
    for row in rows:
        url=issues+"/"+row["id"]
        old=api(url)
        expected=[t for t in tags if t==tags[0] or t in row.get("tags",[])]
        api(url+"/tags","PUT",dict(edit,revision=row["revision"],tagRevision=old["tagRevision"],tags=expected))
        after=api(url)
        original=old["item"]
        assert after["item"]==dict(original,fields=dict(original["fields"],tags=expected))
        assert after["entries"]==old["entries"]
    assigned=api(path)
    assert assigned["entries"]==before["entries"]
    assert assigned["item"]["fields"]==dict(before["item"]["fields"],tags=assigned["item"]["fields"]["tags"])
    assert all(r["tags"] for r in api(issues)["items"])
    print("PASS #100 tag coverage: 合成案件の未分類を0件にし、既存タグと担当者、見積5時間・残3時間、コメント、課題版を保持",flush=True)


def exercise_tags(call,key,owner,port):
    reader=key("reader")
    url=f"https://127.0.0.1:{port}"
    def api(path,method="GET",body=None,expect=200,user=owner):
        return call(user,path,method,body,expect)
    project="/"+api("","POST",dict(name="タグの受入試験"))["id"]
    api(project+"/members/reader","PUT",dict(roles=["read"],sensitive=[],revision=1),204)
    api(project+"/accept?revision=2","POST",expect=204,user=reader)
    tags, issues = project+"/tags", project+"/issues"
    base = dict(revision=0, label=" UI ", color="#AABBCC")
    api(tags,"POST",base,403,user=reader)
    for bad in [dict(color="#12345g"),dict(label="  "),dict(label="x"*41)]:
        api(tags,"POST",base|bad,400)
    first = api(tags,"POST",base)
    api(tags,"POST",base,409)
    api(tags,"POST",base|dict(revision=1,label="ui"),422)
    a = first["items"][0]
    assert a["color"]=="#aabbcc" and a["label"]=="UI"
    assert api(issues,user=reader)["tags"]==first
    item = dict(fields=dict(title="sample",tags=[a["id"]]))
    api(issues,"POST",item,403,user=reader)
    api(issues,"POST",dict(fields=dict(title="duplicate",tags=[a["id"]]*2)),400)
    row = api(issues,"POST",item)
    path = issues+"/"+row["id"]
    initial=api(path+"/timeline")["items"]
    assert [e["kind"] for e in initial]==["created","tags"]
    assert labels(initial[1])==dict(added=["UI"],removed=[])
    update = dict(revision=1,tagRevision=0,catalogRevision=1,tags=[])
    api(path+"/tags","PUT",update,403,user=reader)
    api(path+"/tags","PUT",dict(update,fields=dict(title="changed")),400)
    api(path+"/tags","PUT",dict(update,tags=[a["id"]]*2),400)
    api(path+"/tags","PUT",dict(update,catalogRevision=0),409)
    api(path+"/tags","PUT",dict(update,revision=2),409)
    assert api(path+"/tags","PUT",dict(update,tags=[a["id"]]))["tagRevision"]==0
    api(tags,"POST",dict(revision=1,id=a["id"],remove=True),422)
    updated = api(path,"PUT",dict(revision=1,fields=dict(title="legacy")))
    assert updated["fields"]["tags"]==[a["id"]]
    api(path,"PUT",dict(revision=2,fields=dict(title="legacy",tags=[])))
    assert not api(issues)["items"][0]["tags"]
    print("PASS permissions, duplicate, stale, in use, legacy edit and removal",flush=True)
    api(tags,"GET",expect=403,user=reader)
    assert api(tags)==first
    api(tags,"POST",dict(revision=1,id=a["id"],remove=True))
    subprocess.run(["node","ops/tags_ux.cjs"],check=True,
        input=json.dumps(dict(url=url,owner=owner,reader=reader)).encode(),
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())))
    current=api(tags)
    ui=next(t for t in current["items"] if t["label"]=="UI")
    assert any(t["label"]=="確認対象" and t["color"]=="#cc5500" for t in current["items"])
    item["fields"]["tags"]=[ui["id"]]
    revision=api(project+"/members")["revision"]
    api(project+"/members/reader","PUT",dict(roles=["write"],sensitive=[],revision=revision),204)
    api(tags,"POST",base|dict(revision=current["revision"],label="writer"),403,user=reader)
    assigned=api(path,"PUT",dict(revision=3,**item),user=reader)
    assert assigned["fields"]["tags"]==[ui["id"]]
    print("PASS writer assigns tags without catalog management")
    other="/"+api("","POST",dict(name="別プロジェクト"))["id"]
    assert not api(other+"/issues")["tags"]["items"]
    api(other+"/issues","POST",item,422)
    api(other+"/tags","POST",base|dict(id=ui["id"]),404)
    second=api(other+"/tags","POST",base)
    other_ui=second["items"][0]
    assert other_ui["label"]==ui["label"]=="UI" and other_ui["id"]!=ui["id"]
    assert other_ui["color"]=="#aabbcc" and ui["color"]=="#168574"
    assert api(tags)==current
    update=dict(revision=4,tagRevision=0,catalogRevision=current["revision"],tags=[])
    api(path+"/tags","PUT",dict(update,tags=[other_ui["id"]]),422)
    api(other+"/issues/"+row["id"]+"/tags","PUT",update,404)
    assert api(path+"/tags","PUT",update,user=reader)["tagRevision"]==1
    api(path+"/tags","PUT",dict(update,tags=[ui["id"]]),409)
    api(path,"PUT",dict(revision=4,**item),409)
    assert api(path)["item"]==dict(assigned,fields=dict(assigned["fields"],tags=[]))
    assert api(path+"/rechecks")["entries"]==0
    assert api(path+"/tags","PUT",dict(update,tagRevision=1,tags=[ui["id"]]))["tagRevision"]==2
    assert api(path)["item"]==assigned
    api(path+"/tags","PUT",update,409)
    assert api(path+"/tags","PUT",dict(update,tagRevision=2))["tagRevision"]==3
    assert api(path,"PUT",dict(revision=4,fields=dict(title="legacy 2")))["fields"]["tags"]==[]
    log=api(path+"/timeline")["items"]
    changes=[e for e in log if e["kind"]=="tags"]
    assert [labels(e) for e in changes]==[
        dict(added=["UI"],removed=[]),dict(added=[],removed=["UI"]),dict(added=["UI"],removed=[]),
        dict(added=[],removed=["UI"]),dict(added=["UI"],removed=[]),dict(added=[],removed=["UI"])]
    assert changes[3]["actor"]=="reader" and "解除「UI」" in changes[3]["text"]
    assert [e["at"] for e in log]==sorted(e["at"] for e in log)
    assert all(c["field"]!="tags" for e in log for c in (e["changes"] or []))
    assert [c["field"] for c in log[-1]["changes"]]==["title"]
    assert api(path)["tagRevision"]==3
    print("CHECK tag-only writes preserve the issue, reject stale changes and keep a separate history",flush=True)
    print("PASS separate catalogs: same UI label in two projects kept independent colors #168574 and #aabbcc, foreign tag assignment 422",flush=True)
    removed=api(other+"/tags","POST",dict(revision=1,id=api(other+"/issues")["tags"]["items"][0]["id"],remove=True))
    assert not removed["items"]
    assert len(api(issues)["items"][-1]["tags"])==2
    scoped=os.getenv("DG_PROJECT_REVIEW")=="100"
    if scoped:
        print("PASS #100 tag rights: 閲覧者の更新403、本文混入と重複400、古い課題版・台帳版409。変更なしはタグ更新0回",flush=True)
        print("PASS #100 tag isolation: 別案件タグ422・別案件課題404、編集者の台帳変更403・自案件タグ着脱成功",flush=True)
        exercise_classification(api,owner,reader,issues,current)
        log=api(path+"/timeline")["items"]
    before=api(issues)
    counter=api(path)["tagRevision"]
    def persisted():
        assert api(issues)==before
        assert counter==(4 if scoped else 3)
        assert api(path)["tagRevision"]==counter and api(path+"/timeline")["items"]==log
        if scoped:
            print("PASS #100 tag history: 再起動後もタグ更新4回、変更者と付与・解除の履歴、課題一覧の分類と版が一致",flush=True)
        assert api(tags)==current
        print("PASS project isolation, deletion and restart",flush=True)
    return persisted


if __name__=="__main__":
    import sys
    os.environ["DG_TEST_UUID"]=uuid4().hex
    sys.argv=[sys.argv[0],"67"]
    import justice_scope
