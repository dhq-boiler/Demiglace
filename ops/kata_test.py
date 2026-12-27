"""A04: compare a synthetic C# solution and a separate review candidate."""
import difflib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid
import zipfile

HERE = Path(__file__).resolve().parent
COMMIT = "b7600673f5c309f1025dc19afa721f0bbd627cc9"
PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup>
  <TargetFramework>net10.0</TargetFramework>
  <OutputType>Exe</OutputType>
  <Nullable>enable</Nullable>
  <ImplicitUsings>enable</ImplicitUsings>
</PropertyGroup>
{references}
</Project>
"""
SOURCE = """namespace A04;
internal static class Invoice
{
    public static int Total(int price, int tax, int shipping, int insurance, int discount, int credit)
        => price + tax + shipping + insurance - discount - credit;
}
"""
CALLER = """namespace A04;
internal static class Program
{
    static int Main()
    {
        return Invoice.Total(100, 10, 5, 3, 20, 1) == 97 && Invoice.Total(8, 0, 0, 0, 0, 0) == 8 ? 0 : 1;
    }
}
"""
TARGET = "A04.Invoice"


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file() and not {"bin","obj"}.intersection(p.relative_to(folder).parts)}


def write(folder, name, text):
    (folder/name).write_bytes(text.encode())


def stage(root):
    archive = root/"source.zip"
    parts = ["Core", "Roslyn", "Mcp", "Cpp", "Razor", "WebForms"]
    subprocess.run(["git","-C",HERE.parents[1]/"ClassDesign","archive","--format=zip",
                    "--output",archive,COMMIT,*["src/Kata."+p for p in parts]],check=True,timeout=60)
    with zipfile.ZipFile(archive) as source:
        source.extractall(root)
    probe = root/"probe"
    probe.mkdir()
    write(probe,"Probe.csproj",PROJECT.format(references=
          '<ItemGroup><ProjectReference Include="../src/Kata.Mcp/Kata.Mcp.csproj" /></ItemGroup>'))
    shutil.copyfile(HERE/"KataInspect.cs",probe/"Program.cs")
    original = root/"before"
    original.mkdir()
    write(original,"Sample.slnx",'<Solution><Project Path="Sample.csproj" /></Solution>')
    write(original,"Sample.csproj",PROJECT.format(references=""))
    write(original,"Invoice.cs",SOURCE)
    write(original,"Program.cs",CALLER)
    return original


def inspect(folder):
    root = folder.parent
    env = os.environ.copy()
    env.pop("KATA_ALLOW_HEADLESS_APPLY",None)
    def run(project,*args):
        out = subprocess.run(["dotnet","run","--project",project,"-p:NuGetAudit=false",*args],
                             env=env,cwd=root,stdout=subprocess.PIPE,encoding="utf-8",timeout=180)
        if out.returncode:
            print(out.stdout)
            out.check_returncode()
        return out.stdout
    run(folder/"Sample.csproj")
    log = run(root/"probe/Probe.csproj","--",folder/"Sample.slnx",folder.name)
    result = json.loads(next(line[4:] for line in log.splitlines() if line.startswith("A04 ")))
    print(folder.name, result["findings"])
    assert Path(result["loaded"]["path"]) == folder/"Sample.slnx"
    assert result["loaded"]["projectCount"] == 1
    assert sorted(t["fullName"] for t in result["types"]) == [TARGET,"A04.Program"]
    assert result["pending"] == []
    return result


def exercise(root):
    original = stage(root)
    initial = snapshot(original)
    print(initial)
    try:
        result = inspect(original)
    finally:
        assert initial == snapshot(original), "Original modified"
    finding, = result["findings"]
    assert finding["message"] == "6 parameters (>5)" and finding["severity"] == "Warning"
    assert finding["category"] == "LongParameterList" and finding["typeFullName"] == TARGET
    context = result["context"]
    assert context["memberName"] == "Total" and context["memberSignature"] == finding["memberSignature"]
    assert Path(context["sourceFilePath"]) == original/"Invoice.cs"
    assert context["sourceText"].strip() == SOURCE.split("{",1)[1].rsplit("}",1)[0].strip()
    for key,feature in [("proposal","propose_introduce_parameter_object"),("apply","apply_change_set")]:
        assert result[key]["proRequired"] is True and result[key]["featureId"] == feature
    print("PASS: A04 detection, denied proposal and apply, no pending changes")

    candidate = root/"candidate"
    candidate.mkdir()
    for name in initial:
        shutil.copyfile(original/name, candidate/name)
    method = context["sourceText"]
    replacement = method.replace("int shipping, int insurance","(int shipping, int insurance) delivery")
    replacement = replacement.replace("shipping + insurance","delivery.shipping + delivery.insurance")
    write(candidate,"Invoice.cs",SOURCE.replace(method,replacement))
    calls = CALLER.replace("10, 5, 3, 20","10, (5, 3), 20").replace("8, 0, 0, 0, 0, 0","8, 0, (0, 0), 0, 0")
    write(candidate,"Program.cs",calls)
    proposed = snapshot(candidate)
    assert initial.keys() == proposed.keys()
    changed = sorted(name for name in initial if initial[name] != proposed[name])
    assert changed == ["Invoice.cs","Program.cs"]
    delta = "".join(line for name in changed for line in difflib.unified_diff(
        (original/name).read_text().splitlines(True), (candidate/name).read_text().splitlines(True),
        "a/"+name,"b/"+name,n=0))
    assert delta == (HERE/"kata-expected.diff").read_text(encoding="utf-8"), delta
    try:
        assert inspect(candidate)["findings"] == []
    finally:
        assert initial == snapshot(original) and proposed == snapshot(candidate)
    print("PASS: exact two-file diff, both examples on both versions, no LongParameterList, hashes unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    run_id = uuid.uuid4().hex
    print("A04",run_id,COMMIT)
    with tempfile.TemporaryDirectory(prefix="dg-a04-") as folder:
        exercise(Path(folder))
    print("PASS: A04 cleanup",run_id)
