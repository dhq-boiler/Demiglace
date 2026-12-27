"""Local Windows checks. No commands or file paths are supplied by the server."""
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess as sp
import tempfile
import zipfile
import psutil

LOCAL = Path(os.environ["LOCALAPPDATA"])
PORTS = {"kudaki":27650, "kata":7345, "vara":58632}
kernel = c.WinDLL("kernel32", use_last_error=True)
user = c.WinDLL("user32", use_last_error=True)
kernel.CreateMutexW.restype = kernel.OpenMutexW.restype = user.OpenInputDesktop.restype = w.HANDLE
kernel.CloseHandle.argtypes = user.CloseDesktop.argtypes = [w.HANDLE]
kernel.ReleaseMutex.argtypes = [w.HANDLE]


def protect(data, decrypt=False):
    class Blob(c.Structure):
        _fields_ = [("size",w.DWORD),("data",c.c_void_p)]
    src = Blob(len(data),c.cast(c.c_char_p(data), c.c_void_p))
    dst = Blob()
    api = c.WinDLL("crypt32",use_last_error=True)
    func = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not func(c.byref(src),None,None,None,None,1,c.byref(dst)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(dst.data,dst.size)
    finally:
        kernel.LocalFree(c.c_void_p(dst.data))


def desktop_problem(*, foreground=True):
    c.set_last_error(0)
    handle = user.OpenInputDesktop(0,False,1)
    if not handle:
        return f"入力デスクトップを開けません（Windows エラー {c.get_last_error()}）。"
    try:
        name = c.create_unicode_buffer(256)
        if not user.GetUserObjectInformationW(w.HANDLE(handle),2,name,c.sizeof(name),c.byref(w.DWORD())):
            return f"入力デスクトップ名を取得できません（Windows エラー {c.get_last_error()}）。"
        if name.value.lower()!="default":
            return "入力先が通常のデスクトップと異なります。"
        sid = w.DWORD()
        if not kernel.ProcessIdToSessionId(os.getpid(),c.byref(sid)):
            return f"セッション番号を取得できません（Windows エラー {c.get_last_error()}）。"
        if not sid.value:
            return "Session 0 では画面を操作できません。"
        if foreground and not user.GetForegroundWindow():
            return f"セッション {sid.value} の前面ウィンドウを取得できません。"
        return None
    finally:
        user.CloseDesktop(handle)


def input_unlocked():
    return desktop_problem(foreground=False) is None


def desktop():
    return desktop_problem() is None


def unused(product):
    if product=="kudaki":
        handle=kernel.OpenMutexW(0x100000,False,r"Local\Kudaki.SingleInstance")
        if handle:
            kernel.CloseHandle(handle)
            return False
        if c.get_last_error()!=2:
            return False
    names={product+".exe",product+".app.exe"}
    if product=="vara":
        names.add("stream director.exe")
    return all((p.info["name"] or "").lower() not in names for p in psutil.process_iter(["name"]))


def free_port(product):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        sock.bind(("127.0.0.1",PORTS[product]))
    return True


def sdk():
    dotnet=Path(os.environ["ProgramFiles"])/"dotnet/dotnet.exe"
    return any(line.startswith("10.") for line in sp.check_output(
        [dotnet,"--list-sdks"],text=True,timeout=5).splitlines())


def mcp():
    proxy=LOCAL/"VsMcp/bin/VsMcp.StdioProxy.exe"
    messages=[
        dict(id=1,method="initialize",params=dict(protocolVersion="2025-06-18",
             capabilities={},clientInfo=dict(name="Demiglace",version="1"))),
        dict(method="notifications/initialized"),
        dict(id=2,method="tools/list",params={}),
        dict(id=3,method="tools/call",params=dict(name="get_status",arguments={}))]
    data="".join(json.dumps(dict(jsonrpc="2.0",**x))+"\n" for x in messages)
    output=sp.run([proxy],input=data,encoding="utf-8",capture_output=True,
                  timeout=10,creationflags=sp.CREATE_NO_WINDOW,check=True)
    replies={r.get("id"):r.get("result",{}) for r in map(json.loads,output.stdout.splitlines())}
    tools={t["name"] for t in replies.get(2,{}).get("tools",[])}
    status=replies.get(3,{})
    return ({"ui_capture_window","ui_find_elements","debug_start","get_status"}<=tools
            and bool(status.get("content")) and not status.get("isError"))


def hardware():
    device,context=c.c_void_p(),c.c_void_p()
    level=w.DWORD()
    result=c.WinDLL("d3d11").D3D11CreateDevice(None,1,None,0,None,0,7,c.byref(device),
                                             c.byref(level),c.byref(context))
    for obj in (context,device):
        if obj.value:
            table=c.cast(obj,c.POINTER(c.POINTER(c.c_void_p)))[0]
            c.WINFUNCTYPE(w.ULONG,c.c_void_p)(table[2])(obj)
    return result==0


def audio():
    mm=c.WinDLL("winmm")
    return mm.waveInGetNumDevs()>0 and mm.waveOutGetNumDevs()>0


def stage(root,job,repo,fixture,checks):
    for name in ("profile","source","data"):
        (root/name).mkdir()
    checks.append("workspace")
    if not job:
        return
    if fixture and fixture.is_file():
        data=fixture.read_bytes()
        if hashlib.sha256(data).hexdigest()==job["fixtureHash"]:
            (root/"data/input").write_bytes(data)
            checks.append("fixture")
    if not repo or not repo.is_dir():
        return
    git=["git","-C",str(repo)]
    sha=sp.check_output(git+["rev-parse","HEAD"],text=True,timeout=10).strip()
    if sha!=job["buildHash"]:
        return
    # Copy a trusted local commit only. No checkout hooks or writes to the user's index.
    archive=root/"commit.zip"
    sp.run(git+["archive","--format=zip","--output",str(archive),sha],timeout=60,check=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(root/"source")
    checks.append("source")


def inspect(product,job=None,repo=None,fixture=None):
    checks=[]
    vs=Path(os.environ["ProgramFiles"])/"Microsoft Visual Studio/18/Community/Common7/IDE/devenv.exe"
    mutex=kernel.CreateMutexW(None,True,r"Local\Demiglace.Desktop")
    if not mutex or c.get_last_error()==183:
        if mutex:
            kernel.CloseHandle(mutex)
        return checks
    try:
        checks.append("session")
        for name,test in [("sdk",sdk),("vs",vs.is_file),("mcp",mcp),("desktop",desktop),
                          ("port",lambda:free_port(product)),("process",lambda:unused(product)),
                          ("audio",audio),("gpu",hardware)]:
            try:
                if test():
                    checks.append(name)
            except (OSError,ValueError,sp.SubprocessError):
                pass
        with tempfile.TemporaryDirectory(prefix="demiglace-") as folder:
            stage(Path(folder),job,repo,fixture,checks)
    finally:
        kernel.ReleaseMutex(mutex)
        kernel.CloseHandle(mutex)
    return checks
