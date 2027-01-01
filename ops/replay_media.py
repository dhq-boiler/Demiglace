"""Decode one bounded, silent MP4 snapshot without using a guest-supplied filename."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

MP4_BRANDS = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1"}


def playback(clip, duration_ms, *, frames=None):
    if (type(clip) is not bytes or not 0 < len(clip) <= 128*1024**2
            or type(duration_ms) is not int or not 0 < duration_ms <= 30000
            or frames is not None and (type(frames) is not int or frames < 1)):
        raise ValueError("Invalid recording properties")
    # FFmpeg's MOV demuxer also accepts QuickTime files with an H.264 track.
    if clip[4:8] != b"ftyp" or clip[8:12] not in MP4_BRANDS:
        raise ValueError("Invalid MP4 playback source")
    with TemporaryDirectory() as folder:
        source = Path(folder)/"capture.mp4"
        source.write_bytes(clip)
        # Constrain the demuxer and its input. Never follow a playlist or a QuickTime data reference.
        media = ["-protocol_whitelist","file","-f","mov","-enable_drefs","0","-i",source]
        try:
            probe = subprocess.run(
                ["ffprobe","-v","error",*media,"-count_frames","-show_entries",
                 "stream=codec_name,codec_type,nb_read_frames,duration,nb_frames","-of","json"],
                capture_output=True,check=True,timeout=30)
            stream, = json.loads(probe.stdout)["streams"]
            count = int(stream["nb_read_frames"])
            if (probe.stderr or stream["codec_name"] != "h264" or stream["codec_type"] != "video"
                    or count < 1 or round(float(stream["duration"])*1000) != duration_ms
                    or frames is not None and count != frames
                    or "nb_frames" in stream and int(stream["nb_frames"]) != count):
                raise ValueError("Recording properties mismatch")
            subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror",*media,"-map","0:v:0","-f","null","-"],
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=30)
            return count
        except (KeyError,TypeError,ValueError,OverflowError,subprocess.SubprocessError) as error:
            raise ValueError("Recording properties or playback mismatch") from error
