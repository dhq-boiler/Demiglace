def exercise_board(call, owner, guest, a, b):
    root = a + "/issues"
    feed = a + "/notifications"
    def inbox(user):
        return call(user, feed)
    def move(user, action, rev, reason=None, expect=200):
        return call(user, path+"/transition", "POST",
                    {"action":action,"revision":rev,"reason":reason}, expect)
    issue = call(owner, root, "POST", {"fields":{"title":"確認用"}})
    path = root+"/"+issue["id"]
    member = next(m for m in call(owner, root)["candidates"] if m["name"]=="guest")
    start = inbox(guest)["total"]
    fields = dict(title="連動確認", assignee=member["id"], priority="urgent")
    call(owner, path, "PUT", {"revision":1,"fields":fields})
    assert inbox(guest)["total"] == start+1
    assert inbox(guest)["items"][0]["notice"]["action"] == "assigned"
    call(guest,b+"/notifications",expect=404)
    move(guest,"start",2,expect=403)
    move(owner,"complete",2,"too soon",409)
    move(owner,"start",2)
    move(owner,"investigated",3)
    assert inbox(guest)["items"][0]["notice"]["action"] == "investigated"
    move(owner,"review",4)
    move(owner,"review",4,expect=409)
    move(guest,"return",5,"変更あり",403)
    move(owner,"return",5," ",400)
    move(owner,"return",5,"変更あり")
    latest = inbox(guest)
    assert [i["notice"]["action"] for i in latest["items"][:4]] == [
        "return","review","investigated","assigned"]
    assert latest["total"] == start+4
    move(owner,"review",6)
    call(guest,feed+"/read","POST",{"through":latest["total"]},204)
    call(guest,feed+"/read","POST",{"through":0},204)
    assert inbox(guest)["total"]-inbox(guest)["seen"] == 1
    call(guest,feed+"/read","POST",{"through":99999},400)
    move(owner,"complete",7,"手動テストで確認")
    assert call(owner,path)["item"]["resolution"] == "complete"
    move(owner,"reopen",8)
    for action in ["unneeded","duplicate","unreproducible"]:
        rev = call(owner,path)["item"]["revision"]
        move(owner,action,rev," ",400)
        closed = move(owner,action,rev,"確認記録")
        assert closed["resolution"] == action and closed["state"] == "done"
        assert move(owner,"reopen",rev+1)["reason"] is None
    summary = next(x for x in call(owner,root)["items"] if x["id"]==issue["id"])
    assert summary["state"] == "working" and summary["revision"] == 15
    assert summary["priority"] == "urgent" and summary["assigneeName"]=="guest"
    assert summary["title"] == "連動確認"
    print("PASS board workflow, stale revisions, closure reasons and private inbox",flush=True)
    def after_restart():
        assert call(owner,path)["item"]["state"] == "working"
        assert any(e["notice"]["issue"] == issue["id"] for e in inbox(owner)["items"])
        print("PASS board and inbox after restart",flush=True)
    return after_restart
