"""Local-only relay experiment. All bindings come from the host, never from HTTP."""
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from uuid import UUID
import hashlib
import json
import os
import ssl
import subprocess
import tempfile
import time

GUEST = Path(__file__).resolve().parents[1]/"experiments/aws-guest/bin/Release/net10.0-windows/Guest.exe"


@dataclass(frozen=True)
class Binding:
    attempt: UUID
    cutoff: datetime
    client_sha256: str
    root: Path
    guest_variant: str | None = None


def record(folder, timeout):
    limit = time.monotonic()+timeout

    def run(*args):
        return subprocess.run(args, cwd=folder, check=True, timeout=max(0, limit-time.monotonic()),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout

    run(GUEST)
    steps = json.loads((folder/"steps.json").read_text())
    times = [0, steps["covered"], steps["before"], steps["observed"], steps["end"]]
    if (times != sorted(times) or not times[2] <= steps["invoked"] <= times[3] or
            {p.name for p in folder.glob("*.png")} != {f"{i}.png" for i in range(4)}):
        raise ValueError("Incomplete capture")
    with (folder/"frames.ffconcat").open("w", encoding="ascii") as f:
        for i in range(4):
            f.write(f"file '{i}.png'\nduration {max(1,times[i+1]-times[i])/1000:.3f}\n")
        # Hold the result caption for readability after the measured run.
        f.write("file '3.png'\nduration 1\nfile '3.png'\n")
    run("ffmpeg","-nostdin","-v","error","-f","concat","-i","frames.ffconcat","-an",
        "-c:v","libx264","-pix_fmt","yuv420p","-fps_mode","vfr","-movflags","+faststart","capture.mp4")
    streams = json.loads(run("ffprobe","-v","error","-show_streams","-of","json","capture.mp4"))["streams"]
    if (len(streams)!=1 or streams[0]["codec_name"]!="h264" or float(streams[0]["duration"])<1 or
            (streams[0]["width"], streams[0]["height"]) != (360,216)):
        raise ValueError("Unexpected recording")
    frames = run("ffmpeg","-v","error","-xerror","-i","capture.mp4","-fps_mode","passthrough",
                 "-pix_fmt","rgb24","-f","rawvideo","-")
    stride = 360*216*3
    if len(frames)%stride or len(frames)<4*stride:
        raise ValueError("Missing frames")
    captions = set()
    for offset in range(0,len(frames),stride):
        frame = frames[offset:offset+stride]
        if any(r>190 and g<65 and b>190 for r,g,b in zip(frame[::3], frame[1::3], frame[2::3])):
            raise ValueError("Overlay leaked")
        captions.add(frame[180*1080:])
        center = frame[76*1080:104*1080]
        if min(center)>100:
            raise ValueError("Blank fixture")
    if len(captions)<4:
        raise ValueError("Missing step captions")
    for name in ("0.png","1.png","2.png","3.png","frames.ffconcat"):
        (folder/name).unlink()


def relay(binding, cert, key, ca, *, recorder=None):
    if not binding.attempt.int or binding.cutoff.tzinfo is None:
        raise ValueError("Missing trial binding")
    if binding.guest_variant is not None:
        import guest_fixture
        guest_fixture.prefix(binding.attempt,binding.guest_variant)
        if recorder is None:
            raise ValueError("Guest recorder required")
    attempt = str(binding.attempt)
    path = binding.root/attempt
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.verify_mode = ssl.CERT_REQUIRED
    tls.load_verify_locations(cafile=str(ca))
    tls.load_cert_chain(cert, key)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def authorized(self):
            return hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest() == binding.client_sha256

        def do_GET(self):
            if not self.authorized():
                return self.send_error(403)
            if datetime.now(timezone.utc)>=binding.cutoff:
                return self.send_error(410)
            for name, mime, limit in (("steps.json","application/json",16384),("capture.mp4","video/mp4",1048576)):
                if self.path == f"/attempts/{attempt}/evidence/{name}":
                    file = path/"evidence"/name
                    if not file.is_file() or file.is_symlink():
                        return self.send_error(404)
                    with file.open("rb") as stream:
                        data = stream.read(limit+1)
                    if not data or len(data)>limit:
                        return self.send_error(413)
                    self.send_response(200)
                    self.send_header("Cache-Control","no-store")
                    self.send_header("Content-Type",mime)
                    self.send_header("Content-Length",str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self.send_error(404)

        def do_POST(self):
            if not self.authorized():
                return self.send_error(403)
            if self.path != f"/attempts/{attempt}/replay":
                return self.send_error(404)
            if datetime.now(timezone.utc)>=binding.cutoff:
                return self.send_error(410)
            payload = None
            if binding.guest_variant is not None:
                try:
                    payload = guest_fixture.receive(binding.attempt,binding.guest_variant,self.headers,self.rfile)
                except (OSError,ValueError):
                    return self.send_error(400)
            elif self.headers.get_all("Content-Length") != ["0"] or "Transfer-Encoding" in self.headers:
                return self.send_error(400)
            remaining = (binding.cutoff-datetime.now(timezone.utc)).total_seconds()
            if remaining < 20:
                return self.send_error(410)
            try:
                # Never reclaim a reservation after an ambiguous stop or lost response.
                path.mkdir()
            except FileExistsError:
                return self.send_error(409)
            try:
                with tempfile.TemporaryDirectory(dir=path) as tmp:
                    staging = Path(tmp)/"staging"
                    staging.mkdir()
                    if payload is None:
                        (recorder or record)(staging, 15)
                    else:
                        recorder(staging, 15, payload=payload)
                    if datetime.now(timezone.utc)>=binding.cutoff:
                        return self.send_error(410)
                    os.rename(staging, path/"evidence")
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                return self.send_error(500)
            self.send_response(204)
            self.end_headers()

    class LocalServer(HTTPServer):
        missing_certificates = 0

        def get_request(self):
            sock, addr = super().get_request()
            sock.settimeout(3)
            try:
                return tls.wrap_socket(sock, server_side=True), addr
            except ssl.SSLError as exc:
                if exc.reason=="PEER_DID_NOT_RETURN_A_CERTIFICATE":
                    self.missing_certificates += 1
                raise

    return LocalServer(("127.0.0.1",0), Handler)
