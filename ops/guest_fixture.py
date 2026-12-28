"""One reviewed synthetic guest application, with separately pinned Portable PDB."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import stat
from zipfile import ZipFile

ARTIFACT = "26a9db94d07d8fbff6eacaaa3257bf88f1ce61bdf6a70f4bdca912d85b86eb2b"
SYMBOLS = "ef28b38450b9920ae787adeef03096665e8f35820397578053f541ebbffdbf03"
ARCHIVE_SIZE = 187770
PDB_SIZE = 15880
MIME = "application/vnd.demiglace.guest-fixture-v1"
FILES = {
    "Fixture.exe": "57789f34508ecb545c72aaaf1c363b8d052512364e6aecc7fe1b219b15e7ec51",
    "Fixture.dll": "7d5a210e34d40b948ee30e0921bf41e0761dafef0795b89bbc8a095e261b59a1",
    "Fixture.deps.json": "c944782237d8c0da3db2801458a4f4bf24d4245ec1d7bc230cd6f88a68e30dcf",
    "Fixture.runtimeconfig.json": "30d0dc491056efaaa5e3816f68a688b28e32ff6ca4d3bc85c148c1708d23a453",
    "Fixture.pdb": SYMBOLS,
}


def read_file(path, limit):
    entry = path.lstat()
    if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink!=1 or
            getattr(entry,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Expected a regular guest file")
    with path.open("rb") as handle:
        data = handle.read(limit+1)
    if not data or len(data)>limit:
        raise ValueError("Unexpected guest file size")
    return data


def verify(folder, *, exact=True):
    if exact and set(os.listdir(folder))!=set(FILES):
        raise ValueError("Unexpected guest contents")
    for name, expected in FILES.items():
        if sha256(read_file(folder/name,256*1024)).hexdigest()!=expected:
            raise ValueError("Guest file mismatch: "+name)
    return FILES.copy()


def check_package(archive, symbols):
    if (len(archive)!=ARCHIVE_SIZE or sha256(archive).hexdigest()!=ARTIFACT or
            len(symbols)!=PDB_SIZE or sha256(symbols).hexdigest()!=SYMBOLS):
        raise ValueError("Unapproved guest package or symbols")


def prefix(attempt,variant):
    if not attempt.int or variant not in ("Original","Fixed","Exit"):
        raise ValueError("Invalid guest trial binding")
    return attempt.bytes+variant.encode("ascii")+b"\0"


def envelope(attempt,variant,archive,symbols):
    check_package(archive,symbols)
    return prefix(attempt,variant)+archive+symbols


def receive(attempt,variant,headers,stream):
    expected = prefix(attempt,variant)
    length = len(expected)+ARCHIVE_SIZE+PDB_SIZE
    sizes = headers.get_all("Content-Length") or []
    if (headers.get_all("Content-Type")!=[MIME] or len(sizes)!=1 or
            len(sizes[0])>6 or not sizes[0].isascii() or not sizes[0].isdecimal() or
            int(sizes[0])>ARCHIVE_SIZE+PDB_SIZE+32
            or "Transfer-Encoding" in headers or "Content-Encoding" in headers):
        raise ValueError("Invalid guest transfer")
    # Closing TLS with a bounded request still in flight can hide the 400 response.
    body = stream.read(int(sizes[0]))
    if sizes[0]!=str(length) or len(body)!=length or not body.startswith(expected):
        raise ValueError("Wrong guest trial")
    pair = body[len(expected):-PDB_SIZE],body[-PDB_SIZE:]
    check_package(*pair)
    return pair


def stage(subject, archive, symbols):
    check_package(archive,symbols)
    # The attempt owns a new directory. Never extract names supplied by an archive.
    subject.mkdir()
    with ZipFile(BytesIO(archive)) as package:
        for name in FILES:
            with (subject/name).open("xb") as dest:
                dest.write(symbols if name=="Fixture.pdb" else package.read(name))
    return verify(subject)


def load(folder):
    folder = Path(folder)
    if set(os.listdir(folder))!={"Fixture.zip","Fixture.pdb"}:
        raise ValueError("Unexpected transfer contents")
    return read_file(folder/"Fixture.zip",ARCHIVE_SIZE),read_file(folder/"Fixture.pdb",PDB_SIZE)


def validate_trace(trace, attempt, variant):
    if variant in ("Fixed","Exit") and trace is None:
        return
    expected = dict(attempt=str(attempt),type="InvalidOperationException",method="Original.Draft.Save",
                    line=4,build=FILES["Fixture.dll"],symbols=SYMBOLS)
    if (variant!="Original" or not attempt.int or trace!=expected or type(trace["line"]) is not int):
        raise ValueError("Guest exception does not match the trial or source location")


def observation(subject,attempt,variant):
    verify(subject,exact=False)
    expected = attempt.hex+".trace.json"
    traces = [f.name for f in subject.iterdir() if ".trace." in f.name.lower()]
    if traces!=([expected] if variant=="Original" else []):
        raise ValueError("Missing or unexpected guest exception")
    trace = json.loads(read_file(subject/expected,1024)) if traces else None
    validate_trace(trace,attempt,variant)
    return trace
