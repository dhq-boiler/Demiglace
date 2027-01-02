"""Exercises real HTTPS, Streamable HTTP MCP and the shared project transaction boundary."""
import json
import uuid
from urllib.error import HTTPError
from urllib.request import Request,urlopen


def exercise_integration(call,compose,owner,reader,auditor,other,port,tls):
    def uid():
        return str(uuid.uuid4())
    project="/"+call(owner,"","POST",dict(name="連携試験"))["id"]
    for name,user,role,rev in [("api_reader",reader,"read",1),("api_auditor",auditor,"audit",3)]:
        call(owner,project+"/members/"+name,"PUT",dict(roles=[role],sensitive=[],revision=rev),204)
        call(user,project+"/accept?revision="+str(rev+1),"POST",expect=204)
    issue=call(owner,project+"/issues","POST",dict(fields=dict(title="test",body="private issue body")))["id"]
    base=project+"/issues/"+issue+"/recipes"
    recipe=call(owner,base+"/fixture")
    recipe["secretRef"]="ref:private/path"
    call(owner,base+"/draft","PUT",dict(recipe=recipe,generation=0))
    version=call(owner,base+"/publish","POST",dict(generation=1))

    def key(user,scopes,expect=200,**extra):
        return call(user,project+"/clients","POST",dict(name="integration",minutes=30,scopes=scopes,**extra),expect)
    http,rpc,tool=integration_client(port,tls)

    key(auditor,["read"],403)
    key(reader,["read","run"],403)
    key(owner,["read","manage"],400)
    key(owner,["read","observe"],400)
    ro=key(reader,["read"])["token"]
    client=key(owner,["read","run","evidence"])
    token=client["token"]
    rpc(owner,"tools/list",expect=401)
    call(token,project+"/members",expect=401)
    init=rpc(token,"initialize",dict(protocolVersion="2025-06-18",capabilities={},clientInfo=dict(name="test",version="1")))
    assert "tools" in init["capabilities"]
    rpc(token,"notifications/initialized",expect=202)
    assert len(rpc(ro,"tools/list")["tools"])==5
    assert len(rpc(token,"tools/list")["tools"])==8
    tool(ro,"request_replay",{},403)
    tool(ro,"get_issue",dict(issue=issue,project=other),400)
    tool(token,"approve",{},404)
    assert http(ro,"/issues")==tool(ro,"list_issues",{})
    assert http(ro,"/issues/"+issue)==tool(ro,"get_issue",dict(issue=issue))
    foreign=call(owner,other+"/issues","POST",dict(fields=dict(title="other")))["id"]
    tool(ro,"get_issue",dict(issue=foreign),404)
    recipe_path="/issues/"+issue+"/recipes/1"
    snapshot=tool(token,"get_recipe",dict(issue=issue,version=1))
    assert snapshot["digest"]==version["digest"] and "private/path" not in json.dumps(snapshot)
    args=dict(issue=issue,version=1,requestId=uid(),digest=version["digest"])
    batch=tool(token,"request_replay",args)
    assert http(token,"/replays",args)==batch
    assert http(token,recipe_path+"/replays?requestId="+args["requestId"])["batch"]==batch
    tool(token,"request_replay",dict(args,count=2),409)
    assert http(token,"/replays/"+batch["id"]+"/cancel",{})["state"]=="cancelled"
    batch=http(token,"/replays",dict(args,requestId=uid()))
    run=failed_run(compose)
    link=dict(batch=batch["id"],run=run)
    key(reader,["observe"],404,batch=batch["id"],run=uid())
    ai=key(reader,["observe"],**link)["token"]
    assert [x["name"] for x in rpc(ai,"tools/list")["tools"]]==["get_observation"]
    observation=tool(ai,"get_observation",{})
    assert observation==http(ai,"/observation") and observation["id"]==run
    assert "private" not in json.dumps(observation)
    tool(ai,"get_observation",dict(run=uid()),400)
    tool(ai,"get_issue",dict(issue=issue),403)
    http(ai,"/issues",expect=403)
    marker="synthetic-secret-"+uid()
    evidence=dict(**link,text="Authorization: Bearer "+marker,requestId=uid())
    receipt=tool(token,"register_evidence",evidence)
    assert http(token,"/evidence",evidence)==receipt
    assert tool(ai,"get_observation",{})==observation
    for visible in [tool(ro,"get_issue",dict(issue=issue)),http(ro,"/issues/"+issue),
                    call(reader,project+"/issues/"+issue),call(reader,base+"/1/queue")]:
        assert marker not in json.dumps(visible)
    tool(token,"register_evidence",dict(evidence,text="changed"),409)
    tool(token,"register_evidence",dict(evidence,run=uid()),404)
    call(reader,project+"/attachments/"+receipt["file"],expect=403)
    assert not call(reader,project+"/issues/"+issue)["entries"]
    pick=call(reader,base+"/1/queue/history")["rows"][0]["pick"]
    assert not call(reader,base+"/1/queue/inspect","POST",pick)["logs"]
    active=tool(token,"request_replay",dict(args,requestId=uid()))
    call(owner,project+"/clients/"+client["client"]["id"],"DELETE",expect=204)
    rpc(token,"tools/list",expect=401)
    assert call(owner,base+"/1/queue")["batch"]["state"]=="revoked"
    call(owner,project+"/members/owner","PUT",dict(revision=5,roles=["read","write","run","approve","manage","environment"],sensitive=["log"]),204)
    logs=call(owner,base+"/1/queue/inspect","POST",pick)["logs"]
    assert [e["id"] for e in logs]==[receipt["file"]]
    call(owner,project+"/members/api_reader?revision=6","DELETE",expect=204)
    rpc(ai,"tools/list",expect=401)
    http(ro,"/issues",expect=401)
    data=call(auditor,project+"/journal/export","POST")
    assert all(x not in json.dumps(data) for x in [token,ai,marker,"private issue body"])
    actions={r["entry"]["action"] for r in data["rows"]}
    assert {"mcp.request_replay","rest.register_evidence","mcp.get_observation","client.revoke"}<=actions
    print("PASS REST and MCP scopes, replay, idempotent evidence, observation isolation, audit and revocation",flush=True)


def integration_client(port,tls):
    def http(token,path,body=None,expect=200):
        mcp=path=="/mcp"
        headers={"Content-Type":"application/json","Authorization":"Bearer "+token,
                 "Accept":"application/json, text/event-stream"}
        if mcp:
            headers["MCP-Protocol-Version"]="2025-06-18"
        url=f"https://127.0.0.1:{port}"+("" if mcp else "/api/integration")+path
        req=Request(url,json.dumps(body).encode() if body is not None else None,headers)
        try:
            response=urlopen(req,context=tls,timeout=10)
        except HTTPError as e:
            response=e
        with response:
            assert response.status==expect,(path,response.status,expect)
            data=response.read().decode()
            if data:
                return json.loads(next((s[6:] for s in data.splitlines() if s.startswith("data: ")),data))

    def rpc(token,method,params=None,expect=200):
        msg=dict(jsonrpc="2.0",method=method,params=params or {})
        if not method.startswith("notifications/"):
            msg["id"]=1
        reply=http(token,"/mcp",msg,expect)
        return reply["result"] if expect==200 else None

    def tool(token,name,arguments,expect=200):
        reply=rpc(token,"tools/call",dict(name=name,arguments=arguments))
        result=json.loads(reply["content"][0]["text"])
        assert bool(reply.get("isError"))==(expect!=200),(name,reply.get("isError"))
        if expect!=200:
            assert result["status"]==expect
        return result

    return http,rpc,tool


def failed_run(compose):
    lease=str(uuid.uuid4())
    def dispatch(action,**args):
        command=dict(action=action,lease=lease,**args)
        raw=compose("exec","-T","web","dotnet","Demiglace.dll","dispatch",
                    stdin=json.dumps(command)).splitlines()
        assert raw[0]=="200"
        return json.loads(raw[1])
    run=dispatch("claim")["run"]["id"]
    dispatch("failed",run=run,sequence=1)
    dispatch("released",run=run,sequence=2)
    return run
