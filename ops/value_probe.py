"""Execute five historical probes without launching resident applications."""
import json
import os
import subprocess
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

from value_test import ROOT, STREAM, git


def run(folder, *args):
    proc = subprocess.run(args, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if proc.returncode:
        raise RuntimeError(proc.stdout.decode("utf8", "replace")[:1500])
    return proc.stdout.decode("utf8", "replace").strip().splitlines()[-1]


def format_probe(folder, source):
    vc = Path(os.environ["ProgramFiles"]) / "Microsoft Visual Studio/18/Community/VC/Tools/MSVC"
    kits = Path(r"C:\Windows Kits\10")
    sdk = max(p.name for p in (kits/"Include").iterdir() if (kits/"Lib"/p.name/"um/x64").exists())
    compiler = max(p for p in vc.iterdir() if (p/"bin/Hostx64/x64/cl.exe").exists())
    code = source.split("void ProcessAudioCapture::InitializeAudioClient(int processId)")[1]
    code = code[code.index("UINT32 sampleRate"):code.index("AUDIOCLIENT_ACTIVATION_PARAMS audioclient")]
    (folder/"format.cpp").write_text("""#include <windows.h>
#include <mmreg.h>
#include <ks.h>
#include <ksmedia.h>
#include <cstdio>
int main() {
    WAVEFORMATEX* m_waveFormat = nullptr;
""" + code + """
    printf("%lu %u %lu",wfex.Format.nSamplesPerSec,wfex.Format.nBlockAlign,wfex.Format.nAvgBytesPerSec);
}
""", encoding="utf8")
    run(folder, compiler/"bin/Hostx64/x64/cl.exe", "/utf-8", "/MT", "/I"+str(compiler/"include"),
        *["/I"+str(kits/"Include"/sdk/d) for d in ("um","ucrt","shared")], "format.cpp",
        "/link", "/LIBPATH:"+str(compiler/"lib/x64"), "ole32.lib", "ksuser.lib",
        *["/LIBPATH:"+str(kits/"Lib"/sdk/d/"x64") for d in ("um","ucrt")])
    return list(map(int, run(folder, folder/"format.exe").split()))


def exercise(versions):
    def read(case, file, encoding="utf8"):
        repo = "Kudaki" if case=="scroll" else STREAM
        return git(repo, "show", versions[case]+":"+file, encoding=encoding)

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        def write(name, value):
            (folder/name).write_text(value,encoding="utf8")

        rate = format_probe(folder,read("rate","varaNativeLib/varaNativeLib.cpp","cp932"))
        write("Probe.csproj", """<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup><TargetFramework>net10.0-windows</TargetFramework><UseWPF>true</UseWPF>
<OutputType>Exe</OutputType><ImplicitUsings>enable</ImplicitUsings></PropertyGroup></Project>""")
        write("styles.txt",read("scroll","src/Kudaki.App/Themes/ControlStyles.xaml"))
        ET.register_namespace("", "http://schemas.microsoft.com/winfx/2006/xaml/presentation")
        for target in ("FileIn","FileOut"):
            doc = ET.fromstring(read("theme",f"vara/Resources/DesignerItems/{target}DesignerItemDataTemplate.xaml"))
            label, = [x for x in doc.findall(".//{*}Label") if x.get("Content")=="{Binding FileName.Value}"]
            write(target+".txt",ET.tostring(label,encoding="unicode"))
        write("Executor.cs",read("tools","vara/Services/AiAgent/AiToolExecutor.cs"))
        connector = read("output","vara/ViewModels/ConnectorViewModel.cs")
        branch = connector.split("var hostPipeline = GetHostPipeline(source);")[1].split(
            "if (source is FileInDesignerItemViewModel fileIn3)")[0]
        template = Path(__file__).with_name("ValueProbe.cs").read_text(encoding="utf8")
        write("Program.cs",template.replace("// HISTORICAL_BRANCH",branch))
        result = json.loads(run(folder,"dotnet","run","-p:NuGetAudit=false"))
        return dict(result,rate=rate)


if __name__=="__main__":
    manifest = (ROOT/"docs/acceptance-value.jsonl").read_text(encoding="utf8").splitlines()
    cases = {r["case"]:r["versions"] for r in map(json.loads,manifest) if r["repo"]!="ClassDesign" and r["case"]!="save"}
    for idx in (0,1):
        versions = {key:pair[idx] for key,pair in cases.items()}
        actual = exercise(versions)
        expected = dict(scroll=["duplicate","loaded"][idx],theme=[bool(idx)]*2,output=[bool(idx)]*2,
                        tools=dict(name=["connections.createByName","connections_createByName"][idx],routed=bool(idx)),
                        rate=[[48000,4,192000],[44100,4,176400]][idx])
        if actual!=expected:
            raise RuntimeError(actual)
        print(json.dumps(dict(versions=versions,observed=actual)))
