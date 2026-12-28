"""Run one server-approved, commit-pinned Git procedure in the local work sandbox."""
import argparse
from datetime import datetime,timezone,timedelta
from getpass import getpass
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import ssl
import subprocess
import time
from uuid import UUID
from work_sandbox import run_work,WorkRejected


def unique(pairs):
    result=dict(pairs)
    if len(result)!=len(pairs):
        raise ValueError("duplicate field")
    return result


def blob(repo,sha,path):
    if not re.fullmatch("[0-9a-f]{40}",sha) or not re.fullmatch(r"[a-zA-Z0-9_./-]{1,180}",path) or any(
            s in ("",".","..") for s in path.split("/")):
        raise ValueError("invalid Git path or commit")
    def git(*args):
        return subprocess.run(["git","--no-replace-objects","--no-lazy-fetch",*args],cwd=repo,check=True,timeout=10,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL).stdout
    ref=sha+":"+path
    if git("cat-file","-t",sha)!=b"commit\n" or int(git("cat-file","-s",ref))>512000:
        raise ValueError("invalid source")
    return git("cat-file","blob",ref).decode("utf8")


def verify(repo,run,cancelled):
    pin=run["pin"]
    proc=pin["procedure"]
    doc=json.loads(blob(repo,proc,".demiglace/verification.json"),object_pairs_hook=unique)
    if (set(doc)!={"project","image","files","checks","cleanup","evidence","fixture","test"} or
            doc["project"]!=run["project"] or not re.fullmatch("sha256:[0-9a-f]{64}",doc["image"]) or
            doc["cleanup"]!="discard" or doc["evidence"]!="observed.json" or
            not isinstance(doc["files"],list) or not 1<=len(doc["files"])<=64 or
            not isinstance(doc["checks"],list) or not 1<=len(doc["checks"])<=64 or
            any(set(c)!={"key","label","expected"} or type(c["expected"])!=str or not 0<len(c["expected"])<=120
                for c in doc["checks"]) or
            [dict(key=c["key"],label=c["label"]) for c in doc["checks"]]!=run["checks"]):
        raise ValueError("unmapped procedure")
    files={"product/"+name:blob(repo,pin["target"],name) for name in doc["files"]}
    files["fixture.json"]=blob(repo,proc,doc["fixture"])
    files["verify.py"]=blob(repo,proc,doc["test"])
    order=dict(id=run["id"],deadline=(datetime.now(timezone.utc)+timedelta(seconds=45)).isoformat(),
               state="active",allowed=[*files,"observed.json"],denied=[])
    changes=run_work(order,files,["python","-B","verify.py"],cancelled,expected_image=doc["image"])
    if len(changes)!=1 or changes[0]["path"]!="observed.json":
        raise ValueError("missing evidence or source changed")
    results=json.loads(changes[0]["content"],object_pairs_hook=unique)
    if not isinstance(results,dict) or set(results)!={c["key"] for c in doc["checks"]}:
        raise ValueError("invalid result set")
    rows=[]
    for check in doc["checks"]:
        key,expected=check["key"],check["expected"]
        actual=results[key]
        if type(actual)!=str or not 0<len(actual)<=120:
            raise ValueError("invalid observation")
        rows.append(dict(key=key,status="pass" if expected==actual else "fail",
                         evidence=f"期待「{expected}」 実測「{actual}」"))
    return dict(outcome="pass" if all(r["status"]=="pass" for r in rows) else "fail",findings=rows)


def execute(repo,project,issue,request,api):
    run=api("claim")
    if (run["project"],run["issue"],run["id"],run["state"])!=(project,issue,request,"running"):
        raise ValueError("invalid claim")
    until=0
    def cancelled():
        nonlocal until
        if time.monotonic()<until:
            return False
        state=api("view")
        until=time.monotonic()+0.5
        return not state["live"] or state["history"][-1]!=run
    try:
        reply=verify(repo,run,cancelled)
    except (WorkRejected,subprocess.SubprocessError,OSError,KeyError,ValueError,TypeError,RecursionError):
        reply=dict(outcome="inconclusive",reason="固定コミット・製品ID・受入条件・合成データ・ローカル画像と証跡を照合し、修正後に再承認してください。")
    return api("report",reply)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("repo",type=Path)
    parser.add_argument("host",help="HTTPS host[:port]")
    parser.add_argument("--ca",type=str)
    for name in ("project","issue","request"):
        parser.add_argument(name,type=lambda x:str(UUID(x)))
    args=parser.parse_args()
    context=ssl.create_default_context(cafile=args.ca)
    path=f"/api/projects/{args.project}/issues/{args.issue}/procedures"
    token=getpass("Demiglace access key: ")
    def call(action,body=None):
        client=HTTPSConnection(args.host,context=context,timeout=10)
        try:
            view=action=="view"
            client.request("GET" if view else "POST",path if view else path+"/"+args.request+"/"+action,
                           None if view else json.dumps(body or {}).encode(),
                           {"Authorization":"Bearer "+token,"Content-Type":"application/json"})
            resp=client.getresponse()
            if resp.status!=200:
                raise RuntimeError("Check approval, issue revision and emergency stop before retry")
            return json.load(resp)
        finally:
            client.close()
    print(execute(args.repo,args.project,args.issue,args.request,call)["report"]["outcome"])
