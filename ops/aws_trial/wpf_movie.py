"""A single MP4 profile shared by the kit builder, the isolated guard and the reader."""
import base64
from hashlib import sha256
from struct import pack, unpack_from
import zlib

# Baseline AVC, 360x216 (23x14 padded macroblocks), 4:2:0, no audio.
# Each IDR contains I_PCM blocks. Limited-range samples need no emulation prevention.
SPS = bytes.fromhex("6742c01fda05c7796540")
PPS = bytes.fromhex("68ce3c80")
IDR = (bytes.fromhex("658884a0d0"), bytes.fromhex("6588822834"))
PCM = bytes.fromhex("0d00")
BLOCKS = 23 * 14
SAMPLE = 4 + 5 + BLOCKS * (384 + 2) - 2 + 1
COUNT = 8
LIMIT = 160000


def words(*values):
    return pack(">" + "I"*len(values), *values)


def box(name, *data):
    payload = b"".join(data)
    return words(len(payload) + 8) + name.encode("ascii") + payload


def header(deltas):
    """One chunk. Only the media duration and the eight sample durations may vary."""
    ftyp = box("ftyp", b"isom", words(512), b"isomiso2avc1mp41")
    duration = sum(deltas)
    timing = words(0, 0, 0, 1000, duration)
    matrix = words(65536, 0, 0, 0, 65536, 0, 0, 0, 1 << 30)
    mvhd = box("mvhd", timing, words(65536, 1 << 24, 0, 0), matrix, bytes(24), words(2))
    tkhd = box("tkhd", words(7, 0, 0, 1, 0, duration), bytes(16), matrix, words(360 << 16, 216 << 16))
    mdhd = box("mdhd", timing, words(0x55c40000))
    hdlr = box("hdlr", words(0, 0), b"vide", bytes(13))
    vmhd = box("vmhd", words(1, 0, 0))
    dinf = box("dinf", box("dref", words(0, 1), box("url ", words(1))))
    avcc = box("avcC", b"\x01", SPS[1:4], b"\xff\xe1", pack(">H", len(SPS)), SPS,
               b"\x01", pack(">H", len(PPS)), PPS)
    avc = box("avc1", words(0, 1), bytes(16), pack(">HH", 360, 216),
              words(72 << 16, 72 << 16, 0), b"\0\1", bytes(32), b"\0\x18\xff\xff", avcc)
    stsd = box("stsd", words(0, 1), avc)
    stts = box("stts", words(0, COUNT), *(words(1, n) for n in deltas))
    stsc = box("stsc", words(0, 1, 1, COUNT, 1))
    stsz = box("stsz", words(0, SAMPLE, COUNT))

    def prefix(offset):
        stco = box("stco", words(0, 1, offset))
        stbl = box("stbl", stsd, stts, stsc, stsz, stco)
        mdia = box("mdia", mdhd, hdlr, box("minf", vmhd, dinf, stbl))
        return ftyp + box("moov", mvhd, box("trak", tkhd, mdia)) + words(8 + SAMPLE*COUNT) + b"mdat"

    return prefix(len(prefix(0)))


TEMPLATE = header([0]*COUNT)
TIMES = TEMPLATE.index(b"stts") + 16
SIZE = len(TEMPLATE) + SAMPLE*COUNT


def profile():
    # Generate the in-assembly resource at publish time, never from a network response.
    offsets = [TEMPLATE.index(b"mvhd")+20, TEMPLATE.index(b"tkhd")+24, TEMPLATE.index(b"mdhd")+20]
    return words(*offsets, TIMES, SAMPLE, len(TEMPLATE)) + b"".join(IDR) + TEMPLATE


def check(ok):
    if not ok:
        raise ValueError("Invalid synthetic WPF movie")


def encode_sample(index, image):
    """Rebuild the only allowed bytes. Padding must be edge pixels, not an extra data channel."""
    from PIL import Image
    rgb = image.convert("RGB")
    check(rgb.size == (360, 216))
    # Two independent renders per milestone. The progress bar advances on every render.
    rgb.paste((127, 255, 212), (0, 212, 45*(index+1), 216))
    if index < 7:
        rgb.paste((25, 25, 112), (45*(index+1), 212, 360, 216))
    padded = Image.new("RGB", (368, 224))
    padded.paste(rgb)
    padded.paste(rgb.crop((359, 0, 360, 216)).resize((8, 216), Image.Resampling.NEAREST), (360, 0))
    padded.paste(padded.crop((0, 215, 368, 216)).resize((368, 8), Image.Resampling.NEAREST), (0, 216))
    channels = []
    for scale, a, b, c, bias in ((1, 66, 129, 25, 16), (2, -38, -74, 112, 128), (2, 112, -94, -18, 128)):
        plane = padded.convert("L", (a/256, b/256, c/256, bias))
        if scale == 2:
            plane = plane.transform((184, 112), Image.Transform.AFFINE, (2, 0, -0.5, 0, 2, -0.5))
        side = 16 // scale
        channels.append([plane.crop((x, y, x+side, y+side)).tobytes()
                         for y in range(0, plane.height, side) for x in range(0, plane.width, side)])
    payload = PCM.join(b"".join(block) for block in zip(*channels, strict=True))
    return words(SAMPLE-4) + IDR[index % 2] + payload + b"\x80"


def unpack_video(video, steps, frames):
    check(type(video) is str and 0 < len(video) <= 4*((LIMIT+2)//3) and len(frames) == 4)
    try:
        data = base64.b64decode(video, validate=True)
        check(len(data) <= LIMIT and base64.b64encode(data).decode("ascii") == video)
        decoder = zlib.decompressobj(31)
        clip = decoder.decompress(data, SIZE+1)
        check(len(clip) == SIZE and decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail)
    except (ValueError, zlib.error):
        raise ValueError("Invalid compressed WPF movie") from None
    deltas = [unpack_from(">I", clip, TIMES + i*8)[0] for i in range(COUNT)]
    check(min(deltas) > 0 and sum(deltas) <= 30000 and clip.startswith(header(deltas)))
    ticks = [sum(deltas[:i]) for i in range(COUNT+1)]
    check(all(type(steps[k]) is int for k in ("covered","before","invoked","observed","end")))
    check(ticks[2::2] == [steps[k] for k in ("covered","before","observed","end")])
    check(ticks[5] < steps["invoked"] <= ticks[6])
    for i in range(COUNT):
        start = len(TEMPLATE) + i*SAMPLE
        check(clip[start:start+SAMPLE] == encode_sample(i, frames[i//2]))
    return clip, dict(sha256=sha256(clip).hexdigest(), durationMs=ticks[-1], frames=COUNT, stepMs=steps["invoked"])

