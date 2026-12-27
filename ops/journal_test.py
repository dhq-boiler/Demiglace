import json


def exercise_journal(call,owner,reviewer,project,other):
    base=project+"/journal"
    member=project+"/members/reviewer"
    def invite(roles,sensitive,expected):
        call(owner,member,"PUT",dict(roles=roles,sensitive=sensitive,revision=1),expected)
    invite(["audit","run"],[],400)
    invite(["audit"],["log"],400)
    invite(["audit"],[],204)
    call(reviewer,base,expect=404)
    call(reviewer,project+"/accept?revision=2","POST",expect=204)
    call(owner,base,expect=403)
    call(reviewer,other+"/journal",expect=404)
    for role in ["read","run","write","manage","environment","approve"]:
        call(reviewer,project+"/permissions/"+role,expect=403)
    call(reviewer,project+"/issues",expect=403)
    call(reviewer,project+"/issues","POST",dict(fields=dict(title="blocked")),403)
    issue=call(owner,project+"/issues","POST",dict(fields=dict(title="confidential")))
    for n in range(41):
        call(owner,project+"/issues/"+issue["id"]+"/comments","POST",dict(text="sensitive-secret"))
    page=call(reviewer,base)
    assert len(page["rows"])==40 and len(page["grants"])==3
    older=call(reviewer,base+"?before="+str(page["next"]))
    assert page["rows"][-1]["entry"]["previous"]==older["rows"][0]["digest"]
    export=call(reviewer,base+"/export","POST")
    assert any(x["entry"]["action"]=="access.denied" for x in export["rows"])
    assert export["rows"]==page["rows"]+older["rows"]
    assert "sensitive-secret" not in json.dumps(export) and "confidential" not in json.dumps(export)
    assert call(reviewer,base)["rows"][0]["entry"]["action"]=="audit.export"
    call(owner,member+"?revision=3","DELETE",expect=204)
    call(reviewer,base,expect=404)
    print("PASS independent audit role, grant history, pagination, export and revocation",flush=True)
