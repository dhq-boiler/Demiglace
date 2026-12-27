"""A05: build a pinned x64 copy in VS Exp and test the in-memory mixer."""
import ctypes
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import time
import xml.etree.ElementTree as ET
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"runner"))
import windows_probe as win
from visual_studio import Studio, require

COMMIT = "6d715117cd7141fbdda611848ec722101175454c"
CASES = ["StereoMixAndDisconnect", "TwoDeviceIns_ThroughMixer_OutputReceived",
         "TwoSources_ConstantValues_MixedToCorrectAverage"]


def stage(root):
    archive = root/"source.zip"
    subprocess.run(["git","-C",HERE.parents[1]/"VisualAudioRoutingApp","archive","--format=zip",
                    "--output",archive,COMMIT,"VisualAudioRoutingApp.sln","vara","vara.Shared",
                    "vara.ApiServer","vara.Tests","varaNativeLib"],check=True,timeout=60)
    with zipfile.ZipFile(archive) as source:
        source.extractall(root)
    solution = root/"VisualAudioRoutingApp.sln"
    text = solution.read_text(encoding="utf-8-sig")
    text = re.sub(r'^Project\(.*? = "Setup",.*?\nEndProject\n','',text,flags=re.M)
    text = re.sub(r'^.*404039CB-DA24-497E-A768-0C384B231007.*\n','',text,flags=re.M)
    solution.write_text(text,encoding="utf-8-sig")
    shutil.copyfile(HERE/"StreamLevels.cs",root/"vara.Tests/StreamLevels.cs")
    # v145 C++/CLI rejects the unused derived constexpr in the pinned revision (C2131).
    header = root/"varaNativeLib/Processors/Dynamics/NoiseSuppressionProcessor.h"
    data = header.read_bytes()
    expression = b"OVERLAP = FFT_SIZE - HOP_SIZE;"
    require(data.count(expression)==1 and b"FFT_SIZE = 512;" in data and b"HOP_SIZE = 128;" in data,
            "Unexpected FFT constants")
    header.write_bytes(data.replace(expression,b"OVERLAP = 512 - 128;"))
    return solution


def build(solution):
    vs = Studio(solution)
    try:
        vs.open()
        request = vs.http.open
        vs.http.open = lambda req,timeout: request(req,timeout=75)
        reply = vs.rpc("tools/call",dict(name="build_solution",arguments={}))
        message = reply["content"][0]["text"]
        print("Build",message[:800],flush=True)
        if reply.get("isError"):
            require("completion was not confirmed" in message or "timed out" in message,"VS build error: "+message)
            deadline = time.monotonic()+240
            while time.monotonic()<deadline:
                tail = vs.call("output_read",pane="Build",tail=12)["content"]
                if re.search(r"={3,} (ビルド|Build)[:：]",tail):
                    print(tail[-450:])
                    success = re.search(r"(失敗 0|failed 0|0 failed)[,、]",tail) is not None
                    break
                time.sleep(3)
            else:
                raise TimeoutError("Build completion not confirmed")
        else:
            import json
            success = json.loads(message)["success"]
        if not success:
            print(str(vs.call("output_read",pane="Build",pattern="error |エラー"))[:2400])
            raise RuntimeError("x64 build failed")
        vs.check("Design")
    finally:
        if hasattr(vs,"info"):
            vs.close()


def verify(root):
    process = subprocess.run(["dotnet","test","vara.Tests/vara.Tests.csproj","-c","Debug","-p:Platform=x64",
                    "--no-build","--filter","|".join("FullyQualifiedName~"+n for n in CASES),
                    "--logger","trx;LogFileName=stream.trx","--results-directory",root],
                   cwd=root,check=False,timeout=100)
    results = ET.parse(root/"stream.trx").findall(".//{*}UnitTestResult")
    for test in results:
        print(test.get("testName"),test.get("outcome"))
        for line in (test.findtext(".//{*}StdOut") or "").splitlines():
            if line.startswith("x64 "):
                print(line)
    process.check_returncode()
    require(sorted(t.get("testName") for t in results)==sorted(CASES) and
            all(t.get("outcome")=="Passed" for t in results),"Audio checks failed")


if __name__=="__main__":
    run = uuid.uuid4().hex
    print("A05",run,COMMIT)
    mutex = win.kernel.CreateMutexW(None,True,r"Local\Demiglace.Desktop")
    require(mutex and ctypes.get_last_error()!=183,"Desktop busy")
    try:
        with tempfile.TemporaryDirectory(prefix="dg-a05-") as tmp:
            root = Path(tmp)
            build(stage(root))
            verify(root)
    finally:
        win.kernel.ReleaseMutex(mutex)
        win.kernel.CloseHandle(mutex)
    print("PASS mock only",run)
