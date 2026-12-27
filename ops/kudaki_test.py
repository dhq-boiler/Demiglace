"""A03 local acceptance, outside the resident Kudaki process."""
from pathlib import Path
import ctypes
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"runner"))
import windows_probe as win

COMMIT="55e82bb1d3f5b125532600b7cd11937892553abe"


def check_conflict():
    try:
        port=win.free_port("kudaki")
    except OSError as exc:
        if exc.winerror not in (10013,10048):
            raise
        port=False
    process=win.unused("kudaki")
    print("Kudaki preflight: port free",port,"process absent",process)
    if port or process:
        raise RuntimeError("A03 requires a resident Kudaki with its MCP port in use")
    print("PASS: process and port conflicts detected")


def exercise(root):
    archive=root/"source.zip"
    subprocess.run(["git","-C",HERE.parents[1]/"Kudaki","archive","--format=zip","--output",archive,
                    COMMIT,"src/Kudaki.App","tests/Kudaki.SaveRegression"],check=True,timeout=60)
    with zipfile.ZipFile(archive) as source:
        source.extractall(root)
    tests=root/"tests/Kudaki.SaveRegression"
    focus=tests/"FocusRegression.cs"
    text=focus.read_text(encoding="utf-8-sig")
    anchor="var vm = (MainViewModel)window.DataContext;"
    if text.count(anchor)!=1:
        raise RuntimeError("Unexpected test harness")
    assertion="Require(Keyboard.FocusedElement is TextBox box"
    if text.count(assertion)!=1:
        raise RuntimeError("Unexpected focus assertion")
    text=text.replace(assertion,'Console.WriteLine($"F2 row={i} active={window.IsActive} focus={FocusName()} editing={added.IsEditing.Value} selected={ReferenceEquals(doc.SelectedTask.Value, added)}");\n                '+assertion)
    focus.write_text(text.replace("static class FocusRegression","static partial class FocusRegression")
        .replace(anchor,anchor+'\n            if (Environment.GetCommandLineArgs().Contains("--reject")) { await RejectAsync(window, vm); return; }'),
        encoding="utf-8")
    shutil.copyfile(HERE/"KudakiReject.cs",tests/"KudakiReject.cs")
    subprocess.run(["dotnet","run","--project",tests,"-p:NuGetAudit=false"],cwd=root,check=True,timeout=150)
    failures=[]
    for trial in range(6):
        args=["--focus","--reject"] if trial==0 else ["--focus"]
        print("reject" if trial==0 else f"focus {trial}/5",flush=True)
        if not win.desktop():
            raise RuntimeError("Desktop unavailable")
        result=subprocess.run([tests/"bin/Debug/net10.0-windows/Kudaki.SaveRegression.exe",*args],
                              cwd=root,timeout=45)
        if result.returncode:
            failures.append(trial)
            if trial==0 or result.returncode!=1:
                result.check_returncode()
    return failures


if __name__=="__main__":
    run=uuid.uuid4().hex
    print("A03",run,COMMIT)
    checks=win.inspect("kudaki")
    if not {"session","desktop","workspace"} <= set(checks) or {"port","process"}.intersection(checks):
        raise RuntimeError(f"Unexpected runner preflight: {checks}")
    print("PASS: runner preflight",checks)
    mutex=win.kernel.CreateMutexW(None,True,r"Local\Demiglace.Desktop")
    if not mutex or ctypes.get_last_error()==183:
        if mutex:
            win.kernel.CloseHandle(mutex)
        raise RuntimeError("Desktop busy")
    try:
        check_conflict()
        with tempfile.TemporaryDirectory(prefix="dg-a03-") as folder:
            failures=exercise(Path(folder))
        check_conflict()
        print("PASS: A03 cleanup",run)
        if failures:
            raise SystemExit(f"Failed focus trials: {failures}")
    finally:
        win.kernel.ReleaseMutex(mutex)
        win.kernel.CloseHandle(mutex)
