"""Window-only capture for the pinned, single-button save fixture."""
import base64
import ctypes as c
import json
from pathlib import Path
import subprocess as sp
import sys
import time
import zlib

import windows_probe as win

FPS=8
LIMIT=30
SIZE=(360,180)


def now():
    return time.monotonic_ns()//1_000_000


def mask(pixels):
    # The allowlist excludes the title bar. Only the pinned fixture has this layout.
    length=SIZE[0]*32*4
    pixels[:length]=bytes(length)
    return any(pixels[length:])


def capture(folder,hwnd,pid):
    import win32gui as gui
    import win32process
    import win32ui

    def valid():
        return (win.input_unlocked() and gui.IsWindow(hwnd) and gui.IsWindowVisible(hwnd) and
                win32process.GetWindowThreadProcessId(hwnd)[1]==pid and
                gui.GetWindowText(hwnd)=="Demiglace · 保存テスト" and
                gui.GetWindowRect(hwnd)==bounds)

    if not win.input_unlocked():
        return
    bounds=gui.GetWindowRect(hwnd)
    width,height=SIZE
    if (bounds[2]-bounds[0],bounds[3]-bounds[1])!=SIZE or not valid():
        return
    dc=gui.GetWindowDC(hwnd)
    src=win32ui.CreateDCFromHandle(dc)
    mem=src.CreateCompatibleDC()
    bmp=win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src,width,height)
    old=mem.SelectObject(bmp)
    try:
        deadline=now()+LIMIT*1000
        while now()<deadline and not (folder/"stop").exists() and valid():
            start=now()
            if not c.windll.user32.PrintWindow(hwnd,mem.GetSafeHdc(),2) or not valid():
                return
            pixels=bytearray(bmp.GetBitmapBits(True))
            if not mask(pixels):
                return
            part=folder/"next"
            part.write_bytes(win.protect(zlib.compress(pixels,1)))
            part.replace(folder/f"{start}.frame")
            time.sleep(max(0,(start+1000/FPS-now())/1000))
    finally:
        mem.SelectObject(old)
        gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.Detach()
        gui.ReleaseDC(hwnd,dc)


def encode(frames,end):
    start=frames[0][0]
    count=max(2,min(FPS*LIMIT,((end-start)*FPS+999)//1000))
    data=bytearray()
    index=0
    previous=-1
    for n in range(count):
        while index+1<len(frames) and frames[index+1][0]<=start+n*1000/FPS:
            index+=1
        if index!=previous:
            pixels=zlib.decompress(win.protect(frames[index][1].read_bytes(),True))
            if len(pixels)!=SIZE[0]*SIZE[1]*4:
                raise ValueError("frame")
            previous=index
        data.extend(pixels)
    def pipe(cmd,source):
        return sp.run(cmd,input=source,capture_output=True,timeout=15,check=True,
                      creationflags=sp.CREATE_NO_WINDOW).stdout
    video=pipe(["ffmpeg","-v","error","-f","rawvideo","-pixel_format","bgra","-video_size","360x180",
                "-framerate",str(FPS),"-i","pipe:0","-an","-c:v","libx264","-pix_fmt","yuv420p",
                "-bf","0","-g",str(FPS),"-movflags","frag_keyframe+empty_moov+default_base_moof",
                "-f","mp4","pipe:1"],data)
    if len(video)>1048576:
        return dict(reason="size")
    streams=json.loads(pipe(["ffprobe","-v","error","-show_streams","-of","json","pipe:0"],video))["streams"]
    if len(streams)!=1 or streams[0]["codec_name"]!="h264":
        raise ValueError("stream")
    pipe(["ffmpeg","-v","error","-xerror","-i","pipe:0","-f","null","-"],video)
    return dict(data=base64.b64encode(video).decode(),durationMs=count*1000//FPS)


class Recorder:
    def __init__(self,studio):
        self.folder=studio.solution.parent/"frames"
        self.process=None
        self.step=None
        self.reason="capture"
        try:
            import win32process
            self.folder.mkdir()
            info=win32process.STARTUPINFO()
            info.lpDesktop=studio.info["DesktopName"]
            command=sp.list2cmdline([sys.executable,str(Path(__file__).resolve()),str(self.folder),
                                     str(studio.window),str(studio.process.pid)])
            self.process=win32process.CreateProcess(sys.executable,command,None,None,False,
                sp.CREATE_NO_WINDOW,None,None,info)[0]
            limit=now()+3500
            while now()<limit:
                if len(list(self.folder.glob("*.frame")))>=2:
                    return
                time.sleep(.04)
        except Exception:
            self.reason="unavailable"

    def mark(self):
        self.step=now()

    def finish(self,completed):
        end=now()
        try:
            if self.process:
                import win32event,win32process
                (self.folder/"stop").touch()
                if win32event.WaitForSingleObject(self.process,600)!=0:
                    # A debugger break can suspend the window thread inside PrintWindow.
                    win32process.TerminateProcess(self.process,1)
                    win32event.WaitForSingleObject(self.process,2000)
                self.process.Close()
            frames=sorted((int(p.stem),p) for p in self.folder.glob("*.frame"))
            if not frames:
                return dict(reason=self.reason)
            first,last=frames[0][0],frames[-1][0]
            reason=None if completed else "interrupted"
            if last-first>=LIMIT*1000-250:
                reason="limit"
            elif completed and (end-last>500 or any(b[0]-a[0]>500 for a,b in zip(frames,frames[1:]))):
                reason="gap"
            movie=encode(frames,min(end,last+250))
            if "data" in movie:
                step=None if self.step is None else self.step-first
                if step is None or not 0<=step<movie["durationMs"]:
                    reason=reason or "gap"
                    step=None
                movie.update(reason=reason,stepMs=step)
            return movie
        except Exception:
            return dict(reason="encode")


if __name__=="__main__":
    capture(Path(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]))
