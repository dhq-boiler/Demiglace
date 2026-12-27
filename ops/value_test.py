"""Replay pinned historical regressions using disposable source snapshots."""
import argparse
import base64
import hashlib
import os
import uuid
import requests
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
KATA = {
    "7594e06": ["LongFunctionDispatchTableTests"],
    "197fb7f": ["DataClassDetectorExemptionTests"],
    "dcb5dfb": ["GlobalDataDetectorEnumTests"],
    "126d925": ["LongFunctionDetectorHresultChainTests"],
    "45a091b": ["DuplicatedCodeDetectorCppOverloadTests"],
    "8114811": ["LongParameterListDetectorExemptionTests", "LargeClassDetectorExemptionTests"],
}
STREAM = "VisualAudioRoutingApp"


def git(repo, *args, encoding="utf8"):
    return subprocess.check_output(["git", "-C", ROOT.parent / repo, *args]).decode(encoding).strip()


def extract(folder, revision, *paths, repo='ClassDesign'):
    archive = folder / "source.zip"
    git(repo, "archive", "--format=zip", "--output", archive, revision, *paths)
    with zipfile.ZipFile(archive) as source:
        source.extractall(folder)


def kata(revision, classes):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        extract(folder, revision, "src/Kata.Core")
        extract(folder, "8114811", *["tests/Kata.Tests/" + name + ".cs"
                                     for name in [*classes, "VaraFeedbackDetectorTestSupport"]])
        tests = folder / "tests/Kata.Tests"
        (tests / "Kata.Tests.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup><TargetFramework>net10.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>
<Nullable>enable</Nullable></PropertyGroup>
<ItemGroup><ProjectReference Include="../../src/Kata.Core/Kata.Core.csproj"/>
<PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.14.1"/>
<PackageReference Include="xunit" Version="2.9.3"/>
<PackageReference Include="xunit.runner.visualstudio" Version="3.1.4"/>
<Using Include="Xunit"/></ItemGroup></Project>""")
        p = subprocess.run(["dotnet", "test", "-c", "Release", "-p:NuGetAudit=false",
                            "--logger", "trx;LogFileName=result.trx"], cwd=tests,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        report = tests / "TestResults/result.trx"
        if p.returncode not in (0, 1) or not report.exists():
            raise RuntimeError(p.stdout.decode("utf8", "replace")[-1400:])
        results = ET.parse(report).findall(".//{*}UnitTestResult")
        failures = {name: [] for name in classes}
        counts = dict.fromkeys(classes, 0)
        for test in results:
            title = test.attrib["testName"]
            name, = [c for c in classes if "." + c + "." in title]
            counts[name] += 1
            if test.attrib["outcome"] != "Passed":
                msg = test.findtext(".//{*}Message", "")
                if test.attrib["outcome"] != "Failed" or "Assert." not in msg:
                    raise RuntimeError((title, msg[:200]))
                failures[name].append(title)
        if not all(counts.values()) or bool(p.returncode) != any(failures.values()):
            raise RuntimeError("Incomplete test run")
        return {c: dict(total=counts[c], failed=sorted(failures[c])) for c in classes}


def save(rev):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        extract(folder, rev, "src/Kudaki.App", repo="Kudaki")
        extract(folder, "78ad735", "tests/Kudaki.SaveRegression", repo="Kudaki")
        proc = subprocess.run(["dotnet", "run", "-p:NuGetAudit=false"], cwd=folder / "tests/Kudaki.SaveRegression",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        log = proc.stdout.decode("utf8", "replace")
        if proc.returncode == 1 and "InvalidOperationException: BUG-SAVE-1:" in log:
            return dict(total=1, failed=["BUG-SAVE-1"])
        if proc.returncode == 0 and "PASS: BUG-SAVE-1" in log:
            return dict(total=1, failed=[])
        raise RuntimeError(log[-800:])


def scroll(rev):
    root = ET.fromstring(git("Kudaki", "show", rev + ":src/Kudaki.App/Themes/ControlStyles.xaml"))
    keys = [s.get("TargetType") for s in root.findall("{*}Style")
            if s.get("TargetType") in ("ScrollBar", "{x:Type ScrollBar}")
            and "{http://schemas.microsoft.com/winfx/2006/xaml}Key" not in s.attrib]
    if len(keys) not in (1, 2):
        raise RuntimeError(keys)
    return dict(total=1, failed=["duplicate ScrollBar"] if len(keys)==2 else [], keys=keys)


def theme(rev):
    labels = {}
    for target in ("FileIn", "FileOut"):
        path = "vara/Resources/DesignerItems/" + target + "DesignerItemDataTemplate.xaml"
        root = ET.fromstring(git(STREAM, "show", rev + ":" + path))
        label, = [s for s in root.findall(".//{*}Label") if s.get("Content")=="{Binding FileName.Value}"]
        labels[target] = label.get("Foreground")
    return dict(total=2, failed=[k for k,v in labels.items() if v!="{DynamicResource ControlDefaultForeground}"],
                foreground=labels)


def tools(rev):
    source = git(STREAM, "show", rev + ":vara/Services/AiAgent/AiToolExecutor.cs")
    checks = ["Name = SanitizeForLlm(t.Name),", "return name.Replace('.', '_');",
              "_sanitizedToOriginal.TryGetValue(toolName, out var originalName)",
              "_toolMap.TryGetValue(originalName, out reg)"]
    if "Name = t.Name," not in source and checks[0] not in source:
        raise RuntimeError("Unknown registration")
    return dict(total=len(checks), failed=[x for x in checks if x not in source])


def rate(rev):
    source = git(STREAM, "show", rev + ":varaNativeLib/varaNativeLib.cpp",encoding="cp932")
    init = source.split("void ProcessAudioCapture::InitializeAudioClient(int processId)")[1]
    value = init.split("UINT32 sampleRate = ")[1].split(";")[0]
    if value not in ("44100","48000"):
        raise RuntimeError(value)
    return dict(total=1, failed=[] if value=="44100" else ["historical sample rate"], hz=int(value))


def output(rev):
    source = git(STREAM,"show",rev+":vara/ViewModels/ConnectorViewModel.cs")
    block = source.split("var hostPipeline = GetHostPipeline(source);")[1].split("if (source is FileInDesignerItemViewModel fileIn3)")[0]
    if "DeviceAudioSource" not in block or "ProcessAudioSource" not in block:
        raise RuntimeError("Unknown source branch")
    capture = block.split("audioPipeline.Source.StartCapture(false);")[1]
    started = "DeviceAudioDestination dest" in capture and "dest.StartOutput(false, audioPipeline.IsHost);" in capture
    return dict(total=1, failed=[] if started else ["missing output start"], started=started)


def samples():
    for repo, sha, probe in [("Kudaki","78ad735",save), ("Kudaki","932717e",scroll),
                             (STREAM,"2d4cd3f",rate), (STREAM,"ac2aa5c",output),
                             (STREAM,"84c0fd4",theme), (STREAM,"3004366",tools),
                             *(("ClassDesign",sha,None) for sha in KATA)]:
        versions = [git(repo, "rev-parse", sha + suffix) for suffix in ("^","")]
        rows = [{probe.__name__:probe(v)} if probe else kata(v,KATA[sha]) for v in versions]
        for name, old in rows[0].items():
            new = rows[1][name]
            if not old["failed"] or new["failed"] or old["total"]!=new["total"]:
                raise RuntimeError((name,old,new))
            yield dict(case=name, repo=repo, versions=versions, old=old, new=new)


def compare(api, row, *, controls=False):
    name = row["case"]
    issue = "/issues/" + api("/issues", dict(fields=dict(title=name)))["id"]
    book = issue + "/recipes"
    reviews = book + "/comparisons"
    env = dict(configuration="history", fixtureHash=hashlib.sha256(name.encode()).hexdigest(),
               os="Windows", language="ja-JP", dpi=96, devices="none", tools="offline probe",
               ai="none", machine="sandbox", process=row["repo"], window="none", recording=False)
    step = dict(action="observe", selector="name", target=name, ready="complete", expected="PASS",
                symptom="FAIL", timeoutSeconds=60, evidenceRequired=True)
    for idx, version in enumerate(row["versions"]):
        recipe = dict(environment=dict(env,buildHash=version), restore="git archive", capabilities="offline",
                      timeoutSeconds=60, minTrials=1, maxReproductions=0, steps=[step])
        draft = api(book+"/draft", dict(generation=idx*2,recipe=recipe), "PUT")
        api(book+"/publish", dict(generation=draft["generation"]))
    for revision, action in enumerate(("start","review"),1):
        api(issue+"/transition", dict(action=action,revision=revision))

    def record(v, result, verdict, control=False, missing=False, *, restored=True, dpi=96, reason=None):
        evidence = None
        if not missing:
            data = json.dumps(dict(case=name,version=row["versions"][v-1],control=control,result=result))
            evidence = api(issue+"/attachments",dict(name="result.txt",kind="normal",
                           data=base64.b64encode(data.encode()).decode()))["id"]
        obs = dict(step=1, start="2026-01-01T00:00:00Z", end="2026-01-01T00:00:01Z",
                   actual="FAIL" if result["failed"] else "PASS", matches=1, ready=True, evidence=evidence)
        posted = api(book+f"/{v}/manual",dict(status="completed",restored=restored,
                     environment=dict(env,buildHash=row["versions"][v-1],dpi=dpi), observations=[obs]))
        pick = api(reviews+f"/choices?version={v}")["items"][0]["pick"]
        if pick["id"]!=posted["id"] or posted["result"]["verdict"]!=verdict:
            raise RuntimeError((name,posted))
        if reason and not any(reason in text for text in posted["result"]["reasons"]):
            raise RuntimeError((name,reason,posted["result"]))
        return pick

    before = record(1,row["old"],"reproduced")
    ids = {"before":before["id"]}
    for key, verdict in [("recurrence","reproduced"), ("missing","inconclusive"), ("fixed","notReproduced")]:
        after = record(2,row["old" if key=="recurrence" else "new"],verdict,key!="fixed",key=="missing")
        preview = api(reviews+"/preview",dict(before=before,after=after))
        if bool(preview["blocks"]) != (key!="fixed"):
            raise RuntimeError((name,key,preview["blocks"]))
        if key!="fixed":
            action = dict(pair=dict(before=before,after=after),revision=3,action="approve",reason="負例の拒否試験")
            api(reviews,action,expected=409)
        ids[key] = after["id"]
    if controls:
        # A previously valid pick must become ineligible when a later trial fails.
        saved=after
        def rejected(label,pick,reason):
            pair=dict(before=before,after=pick)
            blocks=api(reviews+"/preview",pair)["blocks"]
            if not any(reason in block for block in blocks):
                raise RuntimeError((name,label,blocks))
            api(reviews,dict(pair=pair,revision=3,action="approve",reason="負例の拒否試験"),expected=409)
            current=api(issue)["item"]
            if current["state"]!="review" or current["revision"]!=3:
                raise RuntimeError((name,label,"unexpected transition"))
            ids[label]=pick["id"]

        unverified=record(2,row["new"],"inconclusive",True,restored=False,reason="初期状態の復元未確認")
        rejected("notRestored",unverified,"判定不能")
        mismatch=record(2,row["new"],"inconclusive",True,dpi=144,reason="固定条件と不一致")
        rejected("wrongDpi",mismatch,"条件不一致")
        latest=record(2,row["old"],"reproduced",True)
        rejected("lateRecurrence",latest,"再現数")
        rejected("staleSuccess",saved,"最新の試行")
        fresh=record(2,row["new"],"notReproduced")
        pair=dict(before=before,after=fresh)
        if api(reviews+"/preview",pair)["blocks"]:
            raise RuntimeError((name,"fresh success blocked"))
        review=api(reviews,dict(pair=pair,revision=3,action="approve",reason="隔離環境の正例"))
        current=api(issue)["item"]
        if review["pair"]!=pair or current["state"]!="done" or current["resolution"]!="verified":
            raise RuntimeError((name,"missing approval"))
        ids["freshSuccess"]=fresh["id"]
    return ids


def saved_cases():
    source=ROOT/"docs/acceptance-value.jsonl"
    rows=[json.loads(line) for line in source.read_text(encoding="utf8").splitlines()]
    if len(rows)!=13 or len({r["case"] for r in rows})!=13:
        raise ValueError("Expected 13 distinct regressions")
    for row in rows:
        old,new=row["old"],row["new"]
        if not old["failed"] or new["failed"] or old["total"]!=new["total"] or len(set(row["versions"]))!=2:
            raise ValueError(row["case"])
    print("Saved input SHA256",hashlib.sha256(source.read_bytes()).hexdigest(),flush=True)
    return rows


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--saved-controls",action="store_true",help="Replay existing results in an isolated project without launching the three products")
    controls=parser.parse_args().saved_controls
    rows=saved_cases() if controls else list(samples())
    project = "dgvalue"+uuid.uuid4().hex

    def compose(*args):
        return subprocess.check_output(["docker","compose","-p",project,*args], cwd=ROOT,
                                       env=dict(os.environ,DEMIGLACE_PORT="0")).decode().strip()
    try:
        compose("up","--build","--wait","--wait-timeout","90")
        port = compose("port","silverhamu","8443").rsplit(":",1)[1]
        with tempfile.TemporaryDirectory() as tmp, requests.Session() as s:
            cert = Path(tmp)/"server.pem"
            cert.write_text(compose("exec","-T","web","cat","/vault/server.pem")+"\n",encoding="ascii")
            s.trust_env = False
            s.verify = str(cert)
            token = compose("exec","-T","web","dotnet","Demiglace.dll","user","create-admin","tester")
            s.headers.update(Authorization="Bearer "+token)
            url = f"https://127.0.0.1:{port}/api/projects"

            def api(path, body=None, method=None, expected=200):
                r = s.request(method or ("GET" if body is None else "POST"),url+path,json=body,timeout=20)
                if r.status_code!=expected:
                    raise RuntimeError((path, r.status_code,expected))
                if expected==409:
                    return
                return r.json() if r.content else None

            url += "/" + api("",dict(name="過去不具合の比較"))["id"]
            for row in rows:
                row["runs"] = compare(api,row,controls=controls)
                print(json.dumps(row),flush=True)
            if controls:
                print(f"PASS {len(rows)} fresh approvals, {6*len(rows)} rejected approvals, no human timing",flush=True)
    finally:
        compose("down","-v","--rmi","local")


if __name__ == "__main__":
    main()
