"""Run the pinned WPF save fixture in a dedicated VS 2026 Exp desktop."""
import ctypes as c
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes as w
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess as sp
import tempfile
import time
from urllib.request import Request,build_opener,ProxyHandler
import uuid
import psutil
import windows_probe as win

ROOT=Path(__file__).resolve().parents[1]
SCRIPTS=ROOT.parent/"Unofficial-VS-MCP/scripts"
FILES={
    "Fixture.slnx":"90fe7c3ec3e3844e9640f3b7c65a263d7851dfd555f4ef35d02c8771e502ec51",
    "Fixture/Fixture.csproj":"c9742651d337b090489a46635899738ab870e60a0602d77aa832cb93377ba9ef",
    "Fixture/Program.cs":"cf0db4ff4db9d9c057f35d92754c98f4594c0ece91bad1f6f9b1a402a85b8296"}
TITLE="Demiglace · 保存テスト"
SAVE="Demiglace.Fixture.Program.SaveDraft"


def require(value,reason):
    if not value:
        raise RuntimeError(reason)


def utc():
    return datetime.now(timezone.utc).isoformat()


FIXED="f4885cd9d113c9c9079b2f0c4b412f5bd21ac906db6fa7e8f1b651d22865f98a"
RECURRENCE="8e83de89246b8e89c5c31ecf4c1ff58fdfb5e988d24893f80721539e7be38450"
ORIGINAL=FILES["Fixture/Program.cs"]
VARIANTS={FIXED:"variants/fixed.cs",RECURRENCE:"variants/recurrence.cs"}


def stage(root,build=ORIGINAL):
    require(build==ORIGINAL or build in VARIANTS,"未登録のビルド")
    for name,digest in FILES.items():
        source=name
        if name=="Fixture/Program.cs":
            source=VARIANTS.get(build,name)
            digest=build
        data=(ROOT/"experiments/agent-poc"/source).read_bytes()
        require(hashlib.sha256(data).hexdigest()==digest,"サンプルの固定ハッシュが不一致")
        path=root/name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    return root/"Fixture.slnx"


def target_window(desktop,pid):
    u=win.user
    u.OpenDesktopW.restype=w.HANDLE
    handle=u.OpenDesktopW(desktop,0,False,0x41)
    require(handle,"専用デスクトップを開けません")
    hits=[]
    @c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    def visit(hwnd,_):
        owner=w.DWORD()
        window=w.HWND(hwnd)
        thread=u.GetWindowThreadProcessId(window,c.byref(owner))
        if owner.value==pid and u.IsWindowVisible(window):
            buf=c.create_unicode_buffer(256)
            u.GetWindowTextW(window,buf,len(buf))
            hits.append((hwnd,buf.value,bool(u.IsWindowEnabled(window)),u.GetDpiForWindow(window),thread))
        return True
    try:
        u.EnumDesktopWindows(w.HANDLE(handle),visit,0)
    finally:
        u.CloseDesktop(handle)
    require(len(hits)==1 and hits[0][1:4]==(TITLE,True,96),"対象ウィンドウ、状態またはDPIが不一致")
    # Keep the runner on the input desktop so it can detect a workstation lock.
    def active():
        if not u.SetThreadDesktop(w.HANDLE(handle)):
            return False
        info=(c.c_int*18)()
        info[0]=c.sizeof(info)
        ok=u.GetGUIThreadInfo(hits[0][4],c.byref(info))
        return ok and info[2]==hits[0][0] and info[4]==hits[0][0]
    handle=u.OpenDesktopW(desktop,0,False,0xC1)
    require(handle,"専用デスクトップを再確認できません")
    try:
        with ThreadPoolExecutor(1) as pool:
            require(pool.submit(active).result(),"対象ウィンドウが非アクティブ")
    finally:
        u.CloseDesktop(w.HANDLE(handle))
    return hits[0][0]


def trace(stack,frame):
    frames=[f["functionName"] for f in stack["frames"] if f["functionName"] in
            (SAVE,"Demiglace.Fixture.Program.Main.AnonymousMethod__0_0","Demiglace.Fixture.Program.Main")][:3]
    require(frames and frames[0]==SAVE and frame["frame"]["functionName"]==SAVE,"停止位置が不一致")
    allowed={v["name"]:v for v in frame["locals"] if v["name"] in ("title","$exception")}
    exc=allowed["$exception"]
    require(exc["type"]=="System.InvalidOperationException" and allowed["title"]["value"]=='""',
            "例外または空タイトルを確認できません")
    source=next(m["value"] for m in exc["members"] if m["name"]=="StackTrace")
    line=re.search(r"Program\.cs\)?:\s*(?:行|line)\s*(\d+)",source)
    require(line and line[1]=="28","ソース行を照合できません")
    return dict(line=int(line[1]),frames=frames,emptyTitle=True)


def require_desktop():
    problem=win.desktop_problem()
    if problem:
        raise RuntimeError(problem+"操作できる状態で再実行してください。")


def check_output(path):
    import win32file
    import win32con
    import pywintypes
    try:
        handle=win32file.CreateFile(str(path),win32con.GENERIC_WRITE,0,None,win32con.OPEN_EXISTING,0,None)
    except pywintypes.error as error:
        if error.winerror in (2,3):
            return
        if error.winerror in (32,33):
            raise RuntimeError(f"ファイルロック: {path}。使用中のアプリを閉じ、解放を確認して再実行してください") from None
        raise RuntimeError(f"出力先に書き込めません: {path}。アクセス権を確認してください") from None
    handle.Close()


class Studio:
    def __init__(self,solution):
        self.solution=solution
        self.process=None
        self.started=False
        self.http=build_opener(ProxyHandler({}))
        self.seq=0

    def open(self):
        cmd="& $env:DG_LAUNCH -SolutionPath $env:DG_SOLUTION -TimeoutSeconds 60 | ConvertTo-Json -Compress"
        env=dict(win.os.environ,DG_LAUNCH=str(SCRIPTS/"Start-IsolatedVs.ps1"),DG_SOLUTION=str(self.solution))
        text=sp.check_output(["pwsh","-NoProfile","-Command",cmd],env=env,encoding="utf8",timeout=80)
        self.info=json.loads(text)
        require(re.fullmatch(r"http://localhost:\d+/mcp",self.info["McpUrl"]),"VS 接続先が不正")
        self.vs=psutil.Process(self.info["ProcessId"])
        self.rpc("initialize",dict(protocolVersion="2025-06-18",capabilities={},
                                    clientInfo=dict(name="Demiglace",version="1")))
        self.rpc("notifications/initialized",{})
        self.check("Design")

    def rpc(self,method,params):
        self.seq+=1
        msg=dict(jsonrpc="2.0",method=method,params=params)
        if not method.startswith("notifications/"):
            msg["id"]=self.seq
        req=Request(self.info["McpUrl"],json.dumps(msg).encode(),{"Content-Type":"application/json"})
        with self.http.open(req,timeout=18) as res:
            if "id" in msg:
                return json.load(res)["result"]

    def call(self,name,**args):
        r=self.rpc("tools/call",dict(name=name,arguments=args))
        require(not r.get("isError"),name+" failed")
        item=r["content"][0]
        if item["type"]=="image":
            return bool(item["data"])
        text=item["text"]
        return json.loads(text) if text.lstrip().startswith("{") else text

    def check(self,mode):
        require(self.vs.is_running(),"VS プロセスの変更")
        status=self.call("get_status")
        require(Path(status["solution"]["path"])==self.solution and status["debuggerMode"]==mode
                and status["vsVersion"].startswith("18.") and status["vsEdition"]=="Community",
                "VS ソリューションまたはデバッグ状態が不一致")

    def wait(self,mode,limit):
        while time.monotonic()<limit:
            if self.call("debug_get_mode")["mode"]==mode:
                return
            time.sleep(.2)
        raise TimeoutError(mode)

    def launch(self,guard):
        require_desktop()
        self.exe=self.solution.parent/"Fixture/bin/Debug/net10.0-windows/Fixture.exe"
        outputs=[self.exe.with_suffix(s) for s in (".exe",".dll",".pdb")]
        for path in outputs:
            check_output(path)
        result=self.call("build_solution")
        if not result.get("success"):
            for path in outputs:
                check_output(path)
            raise RuntimeError(f"ビルド失敗。自動再試行なし。{self.exe} のロックとVSの出力を確認して再実行してください")
        self.check("Design")
        guard()
        require_desktop()
        require(self.exe.exists() and not self.targets(),"専用実行ファイルを確認できません")
        self.started=True
        self.call("debug_start")
        limit=time.monotonic()+15
        self.wait("Running",limit)
        while time.monotonic()<limit:
            procs=self.targets()
            if len(procs)==1:
                self.process=procs[0]
                require_desktop()
                result=self.call("ui_find_elements",automationId="SaveFixture")
                if result["count"]:
                    self.validate(result)
                    self.window=target_window(self.info["DesktopName"],self.process.pid)
                    return
            time.sleep(.25)
        raise TimeoutError("保存ボタン")

    def targets(self):
        return [p for p in psutil.process_iter(["name","exe"]) if p.info["exe"] and
                Path(p.info["exe"])==self.exe]

    @staticmethod
    def validate(result,name="保存"):
        require(not result["timedOut"] and result["count"]==1 and len(result["elements"])==1,
                "対象が一意ではありません")
        e=result["elements"][0]
        require(e["isEnabled"] and e["automationId"]=="SaveFixture" and e["name"]==name
                and e["controlType"]=="ControlType.Button","保存ボタンの照合失敗")

    def invoke(self,guard,recorder=None,build=ORIGINAL):
        require_desktop()
        self.check("Running")
        require(self.call("ui_capture_window") is True,"画面確認失敗")
        self.validate(self.call("ui_find_elements",automationId="SaveFixture"))
        guard()
        require_desktop()
        require(self.process.is_running() and self.targets()==[self.process]
                and target_window(self.info["DesktopName"],self.process.pid)==self.window,
                "入力先が変わりました。専用ウィンドウを確認して再実行してください")
        if recorder:
            recorder.mark()
        start=utc()
        self.call("ui_invoke",automationId="SaveFixture")
        if build==FIXED:
            limit=time.monotonic()+12
            while time.monotonic()<limit:
                require_desktop()
                result=self.call("ui_find_elements",automationId="SaveFixture")
                if result.get("count")==1 and result["elements"][0]["name"]=="保存済み":
                    self.validate(result,"保存済み")
                    self.check("Running")
                    require(self.targets()==[self.process] and
                            target_window(self.info["DesktopName"],self.process.pid)==self.window,"保存先が変化")
                    time.sleep(.4)
                    break
                time.sleep(.2)
            else:
                raise TimeoutError("保存結果")
        else:
            self.wait("Break",time.monotonic()+12)
        return start,utc()

    def diagnose(self):
        self.check("Break")
        require(self.process.is_running(),"対象プロセス終了")
        return trace(self.call("debug_get_callstack"),self.call("debug_get_locals"))

    def continue_unhandled(self,guard):
        import win32api
        import win32con
        import win32process
        handle=win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION,False,self.process.pid)
        try:
            for attempt in range(2):
                guard()
                require_desktop()
                self.check("Break")
                require(self.targets()==[self.process],"例外の発生元が変化")
                if attempt:
                    # VS may break again when the CLR reports the unhandled exception.
                    top=self.call("debug_get_callstack")["frames"][0]["functionName"]
                    require(top in (SAVE,"[例外] "+SAVE),"別の停止位置を検出")
                self.call("debug_continue")
                time.sleep(1.6)
                if self.call("debug_get_mode")["mode"]!="Break":
                    break
            self.wait("Design",time.monotonic()+15)
            code=win32process.GetExitCodeProcess(handle)
            require(code==70,f"再発版の終了コードを確認してください: {code}")
            print("unhandled exception: fixture exited",hex(code & 0xffffffff),flush=True)
        finally:
            handle.Close()
        require(not self.targets(),"再発版のプロセスが残っています")

    def close(self):
        if self.started and self.call("debug_get_mode")["mode"]!="Design":
            if not self.process and len(self.targets())==1:
                self.process=self.targets()[0]
            require(self.process and self.process.is_running() and self.targets()==[self.process],
                    "所有権不明のため停止を保留")
            self.check(self.call("debug_get_mode")["mode"])
            self.call("debug_stop")
            self.wait("Design",time.monotonic()+12)
        sp.run(["pwsh","-NoProfile","-File",SCRIPTS/"Stop-IsolatedVs.ps1","-StatePath",
                self.info["StatePath"],"-TimeoutSeconds","20"],check=True,timeout=35)


class LeaseInactive(RuntimeError):
    pass


class Lease:
    def __init__(self,client,state):
        import threading
        self.lock=threading.Lock()
        self.done=threading.Event()
        self.renew_seconds=6
        self.thread=threading.Thread(target=self.renew,daemon=True)
        self.client=client
        self.state=state
        self.lease=str(uuid.uuid4())
        self.run=str(uuid.UUID(int=0))
        self.sequence=0

    def send(self,action,**fields):
        with self.lock:
            event=action not in ("claim","heartbeat","status","resolveClaim")
            command=dict(action=action,lease=self.lease,run=self.run,
                         sequence=self.sequence+1 if event else 0,**fields)
            msg=self.client.sign(self.state,"fixture",[],command=command)
            reply=self.client.send("probe",msg)
            if event:
                self.sequence+=1
            return reply

    def guard(self):
        if self.done.is_set() or self.send("heartbeat")["state"]!="active":
            raise LeaseInactive("取消または実行権失効")

    def renew(self):
        while not self.done.wait(self.renew_seconds):
            try:
                self.guard()
            except Exception:
                self.done.set()

    def upload(self,movie):
        try:
            self.send("recording",movie=movie)
        except Exception:
            # Never repeat the input or send the video twice after an ambiguous response.
            run=self.send("status")["run"]
            self.sequence=len(run["events"])-1
            if not any(e["action"]=="recording" for e in run["events"]):
                self.send("recording",movie={"reason":"upload"})

    def finish(self,clean):
        self.done.set()
        self.thread.join()
        status=self.send("status")
        run=status["run"]
        self.sequence=len(run["events"])-1
        if run["phase"]!="cleanup":
            self.send("stopped" if status["state"]=="stopping" else "failed")
        return self.send("released" if clean else "cleanupFailed")


def execute(lease,job):
    lease.run=job["run"]["id"]
    lease.thread.start()
    clean=False
    try:
        with tempfile.TemporaryDirectory(prefix="dgvs-") as folder:
            environment=job["version"]["recipe"]["environment"]
            build=environment["buildHash"]
            studio=Studio(stage(Path(folder),build))
            try:
                studio.open()
                lease.guard()
                studio.launch(lease.guard)
                require_desktop()
                lease.send("restored")
                from movie import Recorder
                recorder=Recorder(studio) if environment["recording"] else None
                completed=False
                try:
                    start,end=studio.invoke(lease.guard,recorder,build)
                    lease.send("played")
                    diagnostic=None if build==FIXED else studio.diagnose()
                    if build==RECURRENCE:
                        studio.continue_unhandled(lease.guard)
                    observation=dict(step=1,start=start,end=end,matches=1,ready=True,
                                     actual="saved" if build==FIXED else "System.InvalidOperationException")
                    trial=dict(status="completed",restored=True,environment=environment,
                               observations=[observation])
                    result=lease.send("diagnosed",trial=trial,trace=diagnostic)
                    completed=True
                finally:
                    if recorder:
                        lease.upload(recorder.finish(completed))
                print(lease.run,result["run"]["verdict"],diagnostic)
            finally:
                if hasattr(studio,"info"):
                    studio.close()
                    clean=True
        if job.get("agent"):
            from investigation import investigate
            deadline=datetime.fromisoformat(job["run"]["deadline"].replace("Z","+00:00")).timestamp()
            investigate(lease,job["agent"],diagnostic,deadline)
        lease.send("collected")
    finally:
        result=lease.finish(clean)
    return result["state"]


def run_once(client,state,wait,*,kit=None,kit_claim=None):
    require(0<=wait<=600,"待機は最大600秒")
    mutex=win.kernel.CreateMutexW(None,True,r"Local\Demiglace.Desktop")
    if not mutex or c.get_last_error()==183:
        if mutex:
            win.kernel.CloseHandle(mutex)
        raise RuntimeError("同じセッションで実行中")
    try:
        require_desktop()
        require((kit or win.sdk()) and c.windll.kernel32.GetUserDefaultUILanguage()==1041,
                "SDK、表示言語を確認してください")
        batch=None
        until=time.monotonic()+wait
        while True:
            require_desktop()
            lease=Lease(client,state)
            if kit:
                job=kit_claim(lease,batch)
            else:
                job=lease.send("claim",continueBatch=batch,supportsAI=True,supportsVariants=True)
            if not job.get("idle"):
                if (kit or execute)(lease,job)!="waiting":
                    return
                batch=job["batchId"]
                until=time.monotonic()+wait
                continue
            if time.monotonic()>=until:
                print("対象の待機群なし")
                return
            time.sleep(2)
    finally:
        win.kernel.ReleaseMutex(mutex)
        win.kernel.CloseHandle(mutex)

