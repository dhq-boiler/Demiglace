"""A published handoff connects its sources. A private draft or restricted audit edge cannot extend the visible graph."""
import json
from uuid import uuid4

from unfinished_test import run_fixture, browser_test
from handoffs_test import thread


def exercise(compose, override, url, key, call):
    owner, reader = key("owner"), key("viewer")
    project = call(owner, "", "POST", {"name":"Artifact map"})["id"]
    call(owner, "/" + project + "/workspace-display", "PUT", dict(revision=0, level=2, extras=[]))
    other = call(owner, "", "POST", {"name":"Independent"})["id"]

    def api(path, method="GET", data=None, code=200, actor=owner):
        return call(actor, "/" + project + path, method, data, code)

    rev = api("/members")["revision"]
    api("/members/viewer","PUT",dict(revision=rev, roles=["read"], sensitive=[]),204)
    api("/accept?revision="+str(rev+1),"POST",code=204,actor=reader)
    uid = next(c["id"] for c in api("/issues")["candidates"] if c["name"]=="owner")
    charter = api("/constitution")
    api("/constitution","PUT",dict(revision=charter["latest"],principles="## Sync\nOnly one note\n## Omitted\nPRIVATE-BODY",
        reason="Notes",quorum=2,requiredYes=1,separateAuthor=True,policyRevision=charter["policy"]["revision"],
        mandatory=charter["policy"]["mandatory"]))
    book = api("/constitution")["latest"]
    def issue(title):
        return api("/issues","POST",dict(fields=dict(title=title)))
    first, second, hidden, isolated = [issue(t) for t in ("Keep one note", "Use shared serializer", "Not connected", "Only behind audit")]
    wrong = call(owner,"/"+other+"/issues","POST",dict(fields=dict(title="OTHER-PROJECT")))
    def path(i):
        return "/issues/"+i["id"]
    route = path(first)
    anchor = api(route+"/handoffs/sections?filter=Sync")["items"][0]["key"]
    a, _ = thread(api, first["id"])
    b, _ = thread(api, first["id"])
    c, _ = thread(api, first["id"])
    commit = "8e" * 20
    def decision(title, prior=None):
        body = dict(requestId=str(uuid4()),revision=1,category="architecture",title=title,context="Transport",
                    options=[],answer="PRIVATE-REPLY",summary="Store by request ID",consequences="Sync",
                    proposer="test",decider=uid,source="manual",sourceId=str(uuid4()),recordedBy="test",
                    related=[],documents=[dict(kind="charter",revision=book)],commits=[commit],
                    tests=["offline integration"],supersedes=prior)
        return api(route+"/decision-records","POST",body)["number"]
    one = decision("Retry once")
    two = decision("Check duplicate writes",one)
    def note(i, version=commit, draft=False, **attrs):
        item=dict(revision=1,achieved="Saved one row",artifact="notes/storage.cs",version=version,
                  outcome="pass",test="A repeated request leaves one row",remaining="Queue size",next="Run reconnect")
        address=path(i)+"/handoffs"
        v=api(address).get("draft")
        return api(address+("/draft" if draft else ""),"PUT" if draft else "POST",
                   dict(requestId=str(uuid4()),draftVersion=v["version"] if v else 0,note={**item,**attrs}))
    note(first,decision=two,section=anchor,**{"from":a["id"],"to":b["id"]})
    note(first,"r2",previous=1,**{"from":b["id"],"to":c["id"]})
    note(second)
    note(hidden,"r3")
    note(first,"PRIVATE-DRAFT",draft=True)
    end=route+"/artifacts"
    result=api(end,actor=reader)
    def node(kind, **patterns):
        hit, = [n for n in result["nodes"] if n["kind"]==kind and all(n.get(k)==v for k,v in patterns.items())]
        return hit["key"]
    root=node("issue",issue=first["number"])
    target=node("artifact",version=commit)
    adr=node("decision",record=two)
    section=node("section")
    ref=node("commit")
    latest=node("artifact",version="r2")
    h1=node("handoff",handoff=1,issue=first["number"])
    h2=node("handoff",handoff=2,issue=first["number"])
    parent=node("handoff",handoff=1,issue=second["number"])
    assert result["root"]==root and not result["limited"]
    assert len({x["key"] for x in result["nodes"]})==len(result["nodes"])
    assert len([x for x in result["nodes"] if x["kind"]=="thread"])==3
    assert "Only one note" in json.dumps(result)
    edges={(l["from"],l["relation"],l["to"]) for l in result["links"]}
    assert { (root,"produces",h1), (h1,"produces",target), (section,"defines",target), (ref,"produces",target),
             (target,"verified",node("test",handoff=1,issue=first["number"])) } <= edges
    print("PASS G1 issue, document chapter, handoff, ADR, commit, reported tests and thread map with exact artifact version")
    assert {(adr,"implements",target), (adr,"implements",ref), (node("decision",record=one),"corrected",adr),
            (node("document"),"contains",section), (node("document"),"informs",adr)} <= edges
    assert (node("thread",thread=b["id"]),"handsOff",h2) in edges
    assert (h1,"continues",node("thread",thread=b["id"])) in edges
    assert (h1,"continues",h2) in edges and (h2,"produces",latest) in edges
    print("PASS G2 directed links from decisions to effects, revisions, references and handoff predecessors")
    assert (parent,"produces",target) in edges
    assert not any(x in json.dumps(result) for x in ("Not connected","PRIVATE-REPLY","PRIVATE-DRAFT","PRIVATE-BODY","OTHER-PROJECT"))
    assert len(api(path(hidden)+"/artifacts")["links"])==3
    isolated_map=api(path(isolated)+"/artifacts",actor=reader)
    assert len(isolated_map["nodes"])==1 and not isolated_map["links"]
    assert api(end,actor=reader)==result
    print("PASS G3 same artifact shared across issues, separate versions, cycles and repeated visits remain stable")
    trace=api("/trace/"+a["type"]+"/"+a["id"]+"?direction=both&depth=1")
    restricted=next(n for n in trace["nodes"] if n["type"]=="audit_ref")
    assert restricted["availability"]=="restricted"
    api("/trace/links","POST",{"from":dict(type="audit_ref",id=restricted["id"]),
                                "to":dict(type="issue",id=isolated["id"]),"relation":"related"})
    assert api(end,actor=reader)==result and api(path(isolated)+"/artifacts",actor=reader)==isolated_map
    assert all(n["kind"]!="audit_ref" for n in result["nodes"])
    api(path(wrong)+"/artifacts",code=404)
    call(owner,"/"+other+end,expect=404)
    assert not any(n["kind"]=="issue" and n.get("issue")==isolated["number"] for n in result["nodes"])
    browser_test("artifact_map_ux.cjs", url=url,key=reader,project=project,issue=first["number"],
                 focus=target,decision=adr,thread=node("thread",thread=a["id"]),source=h1)
    newer=api("/constitution")
    api("/constitution","PUT",dict(revision=newer["latest"],principles="## Sync\nDo not substitute this paragraph",
        reason="New edition",quorum=2,requiredYes=1,separateAuthor=True,policyRevision=newer["policy"]["revision"],
        mandatory=newer["policy"]["mandatory"]))
    after=api(end,actor=reader)
    prior=next(n for n in after["nodes"] if n["key"]==section)
    assert not prior["document"]["current"] and prior["document"]["revision"]==book
    assert not prior["description"] and "Do not substitute" not in json.dumps(after)
    api("/members/viewer?revision="+str(api("/members")["revision"]),"DELETE",code=204)
    api(end,actor=reader,code=404)
    print("PASS G5 hidden audit neighbor does not change visible nodes, edges or count, no draft, revocation and other project denied")


if __name__=="__main__":
    run_fixture(exercise)
