"""Build an ordered candidate in a fresh bare repository, without checkout or fetch."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def git(root, *args, data=b""):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="",
               GIT_AUTHOR_NAME="Demiglace", GIT_AUTHOR_EMAIL="trial@example.invalid",
               GIT_COMMITTER_NAME="Demiglace", GIT_COMMITTER_EMAIL="trial@example.invalid")
    result = subprocess.run(["git", *args], cwd=root, env=env, input=data, capture_output=True, timeout=60,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        if args[0]=="cat-file":
            raise ValueError("commit unavailable")
        if args[0]=="merge-tree" and result.returncode==1 and result.stdout:
            raise ValueError("merge conflict")
        raise ValueError("Git failed: "+args[0])
    return result.stdout.decode().strip()


def oid(value):
    if not isinstance(value,str) or not re.fullmatch("[0-9a-f]{40}",value):
        raise ValueError("invalid Git ID")
    return value


def build(source, destination, request, active=lambda:True, *, single=False):
    basis=request["combination"]
    raw=basis["manifest"].encode()
    manifest=json.loads(raw)
    parts=manifest["parts"]
    if (hashlib.sha256(raw).hexdigest()!=basis["id"] or manifest["id"]!=request["id"]
            or manifest["revision"]!=request["revision"] or manifest["entries"]!=request["entries"]
            or parts!=basis["parts"]):
        raise ValueError("candidate manifest mismatch")
    if not re.fullmatch("[0-9a-f]{64}",basis["id"]) or not (len(parts)==1 if single else 2<=len(parts)<=16):
        raise ValueError("invalid combination")
    objects=Path(git(source,"rev-parse","--path-format=absolute","--git-path","objects")).resolve(strict=True)
    if any(c in str(objects) for c in "\r\n"):
        raise ValueError("invalid object directory")
    destination.mkdir()
    git(destination,"init","--bare","--object-format=sha1","--template=","-b","candidate")
    (destination/"objects/info/alternates").write_bytes((objects.as_posix()+"\n").encode())
    base=parent=oid(parts[0]["pin"]["target"]["sha"])
    for commit in [base,*(oid(part["pin"]["head"]["sha"]) for part in parts)]:
        if git(destination,"cat-file","-t",commit)!="commit":
            raise ValueError("commit unavailable")
    last=git(destination,"rev-parse",base+"^{tree}")
    seen=set()
    for part in parts:
        if not active():
            raise InterruptedError()
        pin=part["pin"]
        head=oid(pin["head"]["sha"])
        if pin["target"]!=parts[0]["pin"]["target"] or pin["url"] in seen or (
                part.get("after") and part["after"] not in seen):
            raise ValueError("invalid target or order")
        seen.add(pin["url"])
        single=git(destination,"merge-tree","--write-tree",base,head)
        if single!=oid(pin["tree"]):
            raise ValueError("individual candidate differs")
        tree=oid(git(destination,"merge-tree","--write-tree",parent,head))
        if tree==last:
            raise ValueError("no change")
        parent=git(destination,"commit-tree",tree,"-p",parent,"-p",head,"-m","local candidate")
        last=tree
    git(destination,"update-ref","refs/heads/candidate",parent,"0"*40)
    return dict(combinationId=basis["id"],combinedTree=last)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(build(args.source,args.destination,json.load(sys.stdin))))
    except (ValueError,KeyError,IndexError,TypeError,AttributeError,OSError,subprocess.TimeoutExpired) as error:
        sys.exit(str(error) if type(error) is ValueError else "candidate unavailable")
