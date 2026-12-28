"""Run the real self-development command against a disposable Docker project, without owner credentials."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from aws_transfer_test import setup_project


FIXTURE = r"""
$dgProject = $env:PROJECT
function Get-SelfIssues { (Invoke-SelfProject 'issues?pages=25').items }
function Invoke-SelfProject($Route,$Data=$null) {
    [Console]::WriteLine((@{route=$Route; data=$Data} | ConvertTo-Json -Depth 10 -Compress))
    [Console]::ReadLine() | ConvertFrom-Json
}
"""


def exercise(folder, api, project, reader, compose):
    shutil.copyfile(Path(__file__).with_name("self-thread.ps1"), folder/"self-thread.ps1")
    (folder/"self-api.ps1").write_text(FIXTURE, encoding="utf8")
    subject = api(project+"/issues", "POST", dict(fields=dict(title="移行テスト")))
    path = project+"/issues/"+subject["id"]
    for revision, action in enumerate(["start", "review"], 1):
        api(path+"/transition", "POST", dict(revision=revision, action=action))
    for i in range(2, 103):
        ledger = api(project+"/issues", "POST", dict(fields=dict(title=f"issue {i}")))
        if i == 3:
            general = ledger["id"]
    assert ledger["number"] == 102
    before = api(path), api(path+"/rechecks"), api(project+"/issues/"+ledger["id"])
    env, parent = str(uuid4()), str(uuid4())
    child = f"thread:delegated-task:command%3Amcp%3A{uuid4()}%3Adelegate-task%3A{uuid4()}"
    uri = f"t3-thread://v2/{env}/{parent}"
    child_uri = f"t3-thread://v2/{env}/{child}"
    writes = []

    def run(action, number=None, link=None, reason=None, *, current=parent, failure=None):
        options = dict(Action=action)
        if number is not None:
            options["Number"] = number
        if link is not None:
            options["ThreadUri"] = link
        if reason is not None:
            options["Reason"] = reason
        command = """$ErrorActionPreference='Stop'
        $params=$env:PARAMS | ConvertFrom-Json -AsHashtable
        $rows=@(./self-thread.ps1 @params)
        [Console]::WriteLine((@{rows=$rows} | ConvertTo-Json -Depth 5 -Compress))"""
        with subprocess.Popen(["pwsh","-NoProfile","-NonInteractive","-Command",command],
                env=dict(os.environ,PROJECT=project[1:],T3CODE_THREAD_ID=current,PARAMS=json.dumps(options)),
                cwd=folder, text=True, encoding="utf8", stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
            result = None
            try:
                for line in proc.stdout:
                    message = json.loads(line)
                    if "rows" in message:
                        result = message["rows"]
                        break
                    route, data = message["route"], message["data"]
                    assert route == "issues?pages=25" or route.startswith("trace/")
                    if data is not None:
                        writes.append((route, data))
                    body = api(project+"/"+route, "POST" if data else "GET", data,
                               204 if route.endswith("/unlink") else 200)
                    proc.stdin.write(json.dumps(body)+"\n")
                    proc.stdin.flush()
                proc.wait(timeout=10)
            finally:
                if proc.poll() is None:
                    proc.kill()
            error = proc.stderr.read()
            if failure:
                assert proc.returncode and failure in error, error
            else:
                assert proc.returncode == 0 and result is not None, error
            return result

    run("Link", 1, failure="初回登録")
    run("Link", 1, uri+"?secret=none", failure="スレッド URI")
    run("Link", 1, child_uri, failure="一致しません")
    run("Link", 999, uri, failure="未登録")
    assert not writes and run("Issues", link=uri) == []
    print("PASS unknown, invalid, wrong-thread and absent references do not write")
    first, = run("Link", 1, uri)
    assert first["threadUri"] == uri and first["issueUrl"].endswith(f"{project}/issues/1")
    assert [r for r,_ in writes] == ["trace/documents", "trace/links"]
    pin, edge = [v for _, v in writes]
    assert pin["digest"] == hashlib.sha256(uri.encode()).hexdigest().upper()
    assert pin["issue"] == ledger["id"] and edge["to"]["id"] == subject["id"]
    api(project+"/trace/links", "POST", edge, 403, user=reader)
    api(project+"/trace/links", "POST", edge, 409)
    assert run("Link", 1) == run("Threads", 1) == run("Issues") == [first]
    assert len(writes) == 2
    print("PASS registration, digest, idempotent link, read-only and duplicate rejection")
    other, = run("Link", 2)
    delegated, = run("Link", 1, child_uri, current=child)
    assert delegated["threadUri"] == child_uri and len(writes) == 5
    assert run("Issues") == [other, first]
    assert run("Issues", current=child) == [delegated]
    assert run("Threads", 1) == [delegated, first]
    print("PASS multiple issues and delegated thread URI round-trip")
    run("Unlink", 1, reason=" ", failure="解除理由")
    assert len(writes) == 5
    assert run("Unlink", 1, reason="誤登録") == []
    assert run("Unlink", 1, reason="重複操作") == []
    assert len(writes) == 6
    assert api(path+"?withMinutes=true")["minutes"]["ids"] == [writes[4][1]["from"]["id"]]
    original = api(project+"/trace/links/"+first["linkId"])
    assert original["removed"] and original["reason"] == "誤登録"
    assert run("Issues") == [other] and run("Threads",1) == [delegated]
    again, = run("Link", 1)
    assert again["linkId"] != first["linkId"]
    print("PASS reasoned removal preserves other links and original audit record")
    compose("up","-d","--no-deps","--force-recreate","--wait","web")
    assert run("Threads",1) == [again, delegated] and run("Issues") == [again, other]
    assert before == (api(path), api(path+"/rechecks"), api(project+"/issues/"+ledger["id"]))
    print("PASS restart preserves links and leaves issue revision, comments and review state intact")
    alternate = f"t3-thread://v2/{uuid4()}/{parent}"
    second, = run("Link", 2, alternate)
    assert run("Issues", link=alternate) == [second]
    assert run("Issues", link=uri) == [again, other]
    run("Issues", failure="複数の環境")
    run("Unlink", 1, reason="誤った環境", failure="複数の環境")
    assert run("Threads",1) == [again, delegated]
    invalid = api(project+"/trace/documents", "POST", dict(pin, digest="0"*64))
    api(project+"/trace/links", "POST", dict(edge, **{"from":invalid}))
    run("Threads",1, failure="記録が一致しません")
    print("PASS ambiguous environments and malformed URI digests fail closed")
    first_level = api(project+"/trace/issue/"+subject["id"]+"?direction=in&depth=1")
    assert first_level["truncated"] and not first_level["directTruncated"]
    assert "minutes" not in api(path)
    assert api(path+"?withMinutes=true",user=reader)["minutes"] == dict(
        ids=[invalid["id"],pin["reference"]+"."+pin["digest"],writes[4][1]["from"]["id"]],partial=False)
    ordinary = api(project+"/trace/documents","POST",dict(pin, reference="weekly-review"))
    api(project+"/trace/links","POST",dict(edge,**{"from":ordinary,"to":{"type":"issue","id":general}}))
    assert api(project+"/issues/"+general+"?withMinutes=true")["minutes"]["ids"] == [ordinary["id"]]
    assert "minutes" not in api(project+"/issues/"+ledger["id"]+"?withMinutes=true")
    print("PASS optional minute references exclude removed links and preserve unrelated documents")
    if os.environ.get("DG_WORK_UI") == "1":
        root = Path(__file__).resolve().parents[1]
        subprocess.run(["node","ops/self_thread_ux.cjs"], cwd=root,
                       input=json.dumps(dict(base="https://"+compose("port","silverhamu","8443"),
                                             project=project,reader=reader,uri=uri,child=child_uri)).encode(),
                       env=dict(os.environ,NODE_PATH=str(root/"artifacts/ui/node_modules")),
                       check=True,timeout=75)
        assert before == (api(path), api(path+"/rechecks"), api(project+"/issues/"+ledger["id"]))
        print("PASS browser navigation leaves the tracked issue and checks untouched")

    for i in range(200):
        api(project+"/trace/documents", "POST", dict(pin, reference=f"minutes-{i}"))
    catalog = api(project+"/trace/issue/"+ledger["id"]+"?direction=out&depth=1")
    assert catalog["truncated"] and catalog["directTruncated"] and len(catalog["nodes"]) == 200
    write_count = len(writes)
    run("Link", 1, uri, failure="追跡結果の上限")
    assert len(writes) == write_count
    print("PASS partial direct results cannot be mistaken for missing registrations")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    name = "dgthread"+uuid4().hex

    def compose(*args):
        return subprocess.check_output(["docker","compose","-p",name,*args],
            cwd=Path(__file__).resolve().parents[1], env=dict(os.environ,DEMIGLACE_PORT="0"),
            encoding="utf8").strip()

    with TemporaryDirectory() as scratch:
        try:
            compose("up","--build","--wait","--wait-timeout","90")
            folder = Path(scratch)
            _,_,web,api,project,reader,_ = setup_project(compose,folder)
            with web:
                exercise(folder,api,project,reader,compose)
        finally:
            compose("down","-v","--rmi","local")
