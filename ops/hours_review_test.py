"""Review only synthetic issues and a temporary migration fixture."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import shutil
import subprocess
from uuid import UUID


def verify_versions(compose, project, issue):
    stack="dgtest"+UUID(os.environ["DG_TEST_UUID"]).hex
    db=compose("ps","-q","silverhamu")
    label=subprocess.check_output(["docker","inspect","--format",
        '{{index .Config.Labels "com.docker.compose.project"}}',db],text=True).strip()
    if stack!=label:
        raise RuntimeError("Expected isolated review database")
    # Historical issue fields aren't exposed by the current-version export API.
    probe="""
import json,socket,sys
from pathlib import Path
with socket.create_connection(("127.0.0.1",7400),timeout=5) as sock, sock.makefile("rb") as reader:
    def request(**params):
        data=json.dumps(params).encode()
        sock.sendall(len(data).to_bytes(4,"big")+data)
        result=json.loads(reader.read(int.from_bytes(reader.read(4),"big")))
        assert result["ok"]
        return result.get("value")
    request(op="auth",version=1,token=Path("/keys/token").read_text().strip())
    request(op="begin_read")
    for rev,(estimate,left) in enumerate([(None,0),(12.5,0),(12.5,3.25),(12.5,0)],1):
        path=f"demiglace/v1/versions/{sys.argv[1]}/{sys.argv[2]}/{rev}"
        item=json.loads(bytes.fromhex(request(op="get",key=path.encode().hex())))["item"]
        assert item["Id"]==sys.argv[2] and item["Revision"]==rev
        fields=item["Fields"]
        assert (fields["EstimateHours"],fields["RemainingHours"])==(estimate,left)
    request(op="rollback")
"""
    subprocess.run(["docker","run","--rm","--pull=never","--user=1654","--read-only",
        "--network","container:"+db,"--mount",f"type=volume,source={stack}_credentials,target=/keys,readonly",
        "python:3.12-slim-bookworm","python","-I","-c",probe,project,issue],check=True,timeout=30)
    print("PASS hours versions 1 through 4 after restart")


def exercise_hours(compose, call, owner, reader, port):
    project="/"+call(owner,"","POST",dict(name="工数"))["id"]
    call(owner,project+"/members/hours_reader","PUT",dict(revision=1,roles=["read"],sensitive=[]),204)
    call(reader,project+"/accept?revision=2","POST",expect=204)
    root=project+"/issues"
    initial=call(owner,root,"POST",dict(fields=dict(title="工数検証",body="本文",remainingHours=0)))
    path=root+"/"+initial["id"]
    assert initial["fields"]["estimateHours"] is None and initial["fields"]["remainingHours"]==0
    assert initial["revision"]==1 and call(reader,path)["item"]==initial
    print("PASS hours creation, POST issue and reader GET revision 1, estimate null, remaining 0")
    subprocess.run(["node","ops/hours_review.cjs"],check=True,timeout=100,
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
        input=json.dumps(dict(port=port,key=owner)).encode())
    edited=call(reader,path)["item"]
    assert edited["revision"]==3 and edited["fields"]["remainingHours"]==3.25
    assert edited["fields"]["estimateHours"]==12.5 and edited["fields"]["body"]=="本文"
    progress=dict(revision=3,text="測定済み",remainingHours=0)
    call(reader,path+"/progress","POST",progress,403)
    for bad in (-1,0.001,100001,None):
        call(owner,path+"/progress","POST",dict(progress,remainingHours=bad),400)
    updated=call(owner,path+"/progress","POST",progress)
    call(owner,path+"/progress","POST",progress,409)
    assert updated["revision"]==4 and updated["fields"]==dict(edited["fields"],remainingHours=0)
    print("PASS hours progress, permissions, limits and revision conflict")
    with TemporaryDirectory() as folder:
        work=Path(folder)
        (work/"ops").mkdir()
        (work/"artifacts").mkdir()
        shutil.copyfile("ops/self-hours.ps1",work/"ops/self-hours.ps1")
        shutil.copyfile("ops/hours_fixture.ps1",work/"ops/self-api.ps1")
        subprocess.run(["pwsh","-NoProfile","-NonInteractive","-File","ops/self-api.ps1","-ExerciseFixture"],
                       cwd=work,check=True,timeout=45)

    def persisted():
        verify_versions(compose,project[1:],initial["id"])
        detail=call(reader,path)
        assert detail["item"]==updated and [e["text"] for e in detail["entries"]]==["測定済み"]
        row,=call(reader,root)["items"]
        assert row["remainingHours"]==0 and row["estimateHours"]==12.5
        assert call(reader,path+"/export/json?revision=4")["item"]==updated
        print("PASS hours restart, list, export and single progress entry")
    return persisted
