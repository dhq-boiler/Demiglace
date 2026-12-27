from concurrent.futures import ThreadPoolExecutor


def exercise_issues(call, owner, guest, a, b):
    root = a + "/issues"
    first = call(owner, root, "POST", {"fields":{"title":"却下後の差分"}})
    assert first["number"] == 1 and first["fields"]["type"] == "bug"
    path = root + "/" + first["id"]
    assert call(guest, path)["item"] == first
    assert call(guest, root+"?pages=25") == call(guest, root)
    for query in ("pages=0","pages=26","page=-1&pages=25","page=1&pages=2"):
        call(guest,root+"?"+query,expect=400)
    call(guest,b+"/issues?pages=25",expect=404)
    call(guest, root, "POST", {"fields":{"title":"blocked"}}, 403)
    call(guest, path+"/comments", "POST", {"text":"blocked"}, 403)
    call(guest, path+"/attachments", "POST", {"name":"x","kind":"normal","data":"YQ=="},403)
    call(guest, b+"/issues", expect=404)
    call(owner, b+"/issues/"+first["id"], expect=404)
    call(owner, root, "POST", {"fields":{"title":"  "}},400)
    outsider = call(owner, b+"/issues", "POST", {"fields":{"title":"外部"}})
    assert outsider["number"] == 1
    call(owner, root, "POST", {"fields":{"title":"越境","parent":outsider["id"]}},404)
    call(owner, root, "POST", {"fields":{"title":"越境","dependencies":[outsider["id"]]}},404)
    member = next(m for m in call(owner, root)["candidates"] if m["name"]=="guest")
    call(owner, b+"/issues", "POST", {"fields":{"title":"越境","assignee":member["id"]}},422)
    prev = first
    for n, kind in enumerate(["feature","task","improvement"], 2):
        prev = call(owner, root, "POST", {"fields":{"title":kind,"type":kind,
                    "parent":prev["id"],"dependencies":[prev["id"]]}})
        assert prev["number"] == n
    for target in (prev, first):
        for edge in ({"parent":target["id"]},{"dependencies":[target["id"]]}):
            call(owner, path, "PUT", {"revision":1,"fields":{"title":"循環",**edge}},422)
    fields = dict(title="却下後の差分",body="詳細",type="bug",priority="high",
                  assignee=member["id"],due="2027-01-31",foundVersion="1.1",targetVersion="1.2",
                  milestone="冬",environment="Windows",expected="変更なし",actual="差分あり",
                  frequency="1/3",steps="提案する\n却下する",dependencies=[],parent=None,
                  estimateHours=1.25,remainingHours=0)
    edit = dict(revision=1,fields=fields)
    assert call(owner, path, "PUT",edit)["fields"] == fields
    call(owner, path, "PUT", edit,409)
    call(owner, path+"/comments", "POST", {"text":"追記"})
    for kind in ["normal","log"]:
        call(owner, path+"/attachments", "POST", {"name":kind+".txt","kind":kind,"data":"YWJj"})
    entries = call(guest, path)["entries"]
    assert [e["text"] for e in entries] == ["追記","normal.txt"]
    assert call(guest,a+"/attachments/"+entries[1]["id"]) == b"abc"
    assert not call(guest,root)["candidates"]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda i: call(owner, root, "POST", {"fields":{"title":str(i)}}), range(2)))
    assert sorted(x["number"] for x in results) == [5,6]
    for value in (-1,100001,0.001):
        for key in ("estimateHours","remainingHours"):
            call(owner,root,"POST",dict(fields={"title":"invalid",key:value}),400)
    hours=b+"/issues/"+outsider["id"]
    progress=dict(revision=1,remainingHours=2.75,text="進捗メモ")
    call(guest,path+"/progress","POST",progress,403)
    call(owner,hours+"/progress","POST",dict(progress,remainingHours=-1),400)
    assert call(owner,hours+"/progress","POST",progress)["fields"]["remainingHours"]==2.75
    call(owner,hours+"/progress","POST",progress,409)
    assert [e["text"] for e in call(owner,hours)["entries"]]==["進捗メモ"]
    assert call(owner,b+"/issues")["items"][0]["remainingHours"]==2.75
    legacy=call(owner,hours,"PUT",dict(revision=2,fields=dict(title="外部")))
    assert legacy["fields"]["remainingHours"]==2.75
    clear=call(owner,hours,"PUT",dict(revision=3,replaceHours=True,fields=dict(title="外部")))
    assert clear["fields"]["remainingHours"] is None
    print("PASS numeric issue hours, atomic progress, permission, revision, limits and clearing",flush=True)
    print("PASS partial issue, roles, four types, numbering, cycles, comments and attachment visibility",flush=True)

    def persisted():
        rev = call(owner, a+"/members")["revision"]
        call(owner, a+"/members/owner", "PUT", dict(revision=rev,
             roles=["read","write","manage"], sensitive=["log"]), 204)
        detail = call(owner, path)
        assert detail["item"]["fields"] == fields and detail["item"]["revision"] == 2
        assert [e["text"] for e in detail["entries"]] == ["追記","normal.txt","log.txt"]
        assert detail["assigneeName"] is None
        print("PASS issues and entries after restart",flush=True)
    return persisted
