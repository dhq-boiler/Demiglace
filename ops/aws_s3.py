"""Offline trial for a single-writer, unversioned evidence bucket."""
from base64 import b64decode, b64encode
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
import re
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from botocore.exceptions import ClientError

from aws_transfer import collect, validate
from replay_media import playback

MOVIE_LIMIT = 1048576
FILES = (("capture.mp4", "video/mp4", MOVIE_LIMIT), ("steps.json", "application/json", 16384))


def publish(path, record):
    # A partial receipt must never authorize deletion or prevent a clean retry.
    stream = NamedTemporaryFile(dir=path.parent,delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(json.dumps(record,allow_nan=False).encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary,path)
    finally:
        temporary.unlink()


def transfer_context(variant, hashes, environment):
    raw = json.dumps([variant,hashes,environment],sort_keys=True,allow_nan=False).encode()
    return sha256(raw).hexdigest()


def _check_movie(clip, proof):
    if (type(clip) is not bytes or not 0<len(clip)<=MOVIE_LIMIT
            or sha256(clip).hexdigest()!=proof["sha256"]):
        raise ValueError("Movie readback mismatch")
    return clip


@contextmanager
def _protected_movie(journal, receipt, clip=None):
    import win32con
    import win32crypt
    import win32file

    path = journal.with_name(journal.name+".recovery")
    raw = json.dumps(receipt,sort_keys=True,allow_nan=False).encode()
    entropy = sha256(b"Demiglace S3 recovery\0"+raw).digest()
    cleaning = clip is not None
    if cleaning and not path.exists():
        sealed = win32crypt.CryptProtectData(clip,None,entropy,None,None,1)
        publish(path,b64encode(sealed).decode("ascii"))
    # Keep the verified file open exclusively. A path lookup after DELETE could remove a replacement.
    access = win32file.GENERIC_READ | (win32con.DELETE if cleaning else 0)
    handle = win32file.CreateFile(str(path),access,0,None,win32file.OPEN_EXISTING,
                                  win32file.FILE_FLAG_OPEN_REPARSE_POINT,None)
    try:
        info = win32file.GetFileInformationByHandle(handle)
        attributes, links = info[0],info[7]
        size = win32file.GetFileSize(handle)
        if (attributes & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY)
                or links!=1 or not 0<size<=2*MOVIE_LIMIT):
            raise ValueError("Invalid recovery file")
        _, payload = win32file.ReadFile(handle,size)
        sealed = b64decode(json.loads(payload),validate=True)
        saved = win32crypt.CryptUnprotectData(sealed,entropy,None,None,1)[1]
        yield _check_movie(saved,receipt["movie"])
        if cleaning:
            win32file.SetFileInformationByHandle(handle,win32file.FileDispositionInfo,True)
    finally:
        handle.Close()


class Evidence:
    objects = FILES

    def __init__(self, client, bucket, attempt):
        if type(attempt) is not UUID or not attempt.int:
            raise ValueError("Invalid attempt")
        self.client, self.bucket, self.attempt = client, bucket, attempt
        self.prefix = f"trial/{attempt}/"

    def _key(self, name):
        return dict(Bucket=self.bucket, Key=self.prefix+name)

    def _read(self, spec):
        name, mime, limit = spec
        result = self.client.get_object(**self._key(name))
        with closing(result["Body"]) as stream:
            if result["ContentType"]!=mime or not 0<result["ContentLength"]<=limit:
                raise ValueError("Invalid evidence header")
            data = stream.read(limit+1)
            if len(data)!=result["ContentLength"]:
                raise ValueError("Incomplete transfer")
        return data, result["ETag"]

    def stage(self, folder, variant, hashes):
        data = []
        for name, _, limit in FILES:
            path = folder/name
            if path.is_symlink() or not path.is_file():
                raise ValueError("Invalid file")
            with path.open("rb") as stream:
                body = stream.read(limit+1)
            if not 0<len(body)<=limit:
                raise ValueError("Invalid evidence size")
            data.append(body)
        clip, summary = data
        validate(json.loads(summary),clip,self.attempt,variant,hashes)
        # The summary commits the pair. A lost PUT response never authorizes replacement.
        for spec, body in zip(FILES,data):
            name,mime,_ = spec
            try:
                self.client.put_object(**self._key(name),Body=body,ContentType=mime,IfNoneMatch="*")
            except ClientError as exc:
                if exc.response["ResponseMetadata"]["HTTPStatusCode"]!=412 or self._read(spec)[0]!=body:
                    raise
        return sha256(summary).hexdigest()

    def recover(self, digest, variant, hashes):
        summary, tag = self._read(FILES[1])
        if sha256(summary).hexdigest()!=digest:
            raise ValueError("Wrong summary")
        info = json.loads(summary)
        clip, video_tag = self._read(FILES[0])
        validate(info,clip,self.attempt,variant,hashes)
        return info, clip, (video_tag,tag)

    def check_environment(self,info,hashes,environment):
        build = hashes.get("Fixture.dll")
        if (environment.get("recording") is not True or type(build) is not str
                or not re.fullmatch(r"[0-9a-f]{64}",build) or environment.get("buildHash")!=build):
            raise ValueError("Recording disabled or wrong fixture build")

    def commit(self, digest, variant, hashes, send, environment, verify, journal):
        if journal.exists():
            raise FileExistsError(journal)
        info,clip,tags = self.recover(digest,variant,hashes)
        self.check_environment(info,hashes,environment)
        movie = validate(info,clip,self.attempt,variant,hashes)
        playback(clip,movie["durationMs"],frames=info.get("decoded"))
        proof = {key:movie[key] for key in ("durationMs","stepMs","reason")}
        proof["sha256"] = info["sha256"]
        intent = dict(bucket=self.bucket,attempt=str(self.attempt),digest=digest,
                      context=transfer_context(variant,hashes,environment),tags=list(tags),movie=proof)
        pending = journal.with_name(journal.name+".pending")
        if pending.exists():
            prior = {key:value for key,value in intent.items() if key!="movie"}
            if json.loads(pending.read_bytes()) not in (intent,prior):
                raise ValueError("Transfer context changed")
        else:
            publish(pending,intent)

        def confirm(movie,digest):
            _check_movie(verify(movie,digest),proof)

        release = collect(send,info,clip,self.attempt,variant,hashes,environment,confirm)
        receipt = dict(intent,release=release)
        publish(journal,receipt)
        return self.resume_cleanup(journal,verify,expected=receipt)

    def _receipt(self, journal):
        receipt = json.loads(journal.read_text(encoding="utf8"))
        proof = receipt.get("movie")
        if type(proof) is not dict or set(proof)!={"sha256","durationMs","stepMs","reason"}:
            raise ValueError("Missing or invalid movie proof")
        pending = journal.with_name(journal.name+".pending")
        intent = json.loads(pending.read_bytes())
        expected = dict(intent,release=receipt["release"])
        expected.setdefault("movie",proof)
        if "release" in intent or receipt!=expected:
            raise ValueError("Cleanup context changed")
        tags,release = receipt["tags"],receipt["release"]
        if (receipt["bucket"]!=self.bucket or receipt["attempt"]!=str(self.attempt)
                or not all(type(receipt[k]) is str and re.fullmatch(r"[0-9a-f]{64}",receipt[k])
                           for k in ("context","digest"))
                or type(tags) is not list or len(tags)!=len(self.objects) or type(release) is not int or release not in (4,6)
                or not all(type(t) is str and re.fullmatch(r'"[0-9a-f]{32}"',t) for t in tags)):
            raise ValueError("Invalid cleanup receipt")
        digest = proof["sha256"]
        duration,step,reason = (proof[key] for key in ("durationMs","stepMs","reason"))
        if (type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}",digest)
                or type(duration) is not int or type(step) is not int or not 0<=step<duration<=30000
                or reason!=("interrupted" if release==4 else None)):
            raise ValueError("Invalid movie proof")
        return receipt

    def verify_playback(self, journal, verify, *, digest, variant, hashes, environment, info):
        """Reopen the independent vault copy using the controller's original attempt and recipe."""
        receipt = self._receipt(journal)
        proof = receipt["movie"]
        self.check_environment(info,hashes,environment)
        if (receipt["digest"]!=digest or receipt["context"]!=transfer_context(variant,hashes,environment)
                or proof["sha256"]!=info["sha256"] or proof["durationMs"]!=info["durationMs"]
                or proof["stepMs"]!=info["invokeMs"] or receipt["release"]!=(4 if variant=="Exit" else 6)):
            raise ValueError("Playback context changed")
        metadata = {k:proof[k] for k in ("durationMs","stepMs","reason")}
        clip = _check_movie(verify(metadata,proof["sha256"]),proof)
        validate(info,clip,self.attempt,variant,hashes)
        decoded = playback(clip,proof["durationMs"],frames=info.get("decoded"))
        return dict(proof,decoded=decoded)

    def recover_local(self, journal):
        """Read only the held MP4 without sending events or changing either store."""
        with _protected_movie(journal,self._receipt(journal)) as clip:
            return clip

    def _remaining(self, tags):
        remaining = []
        for (name,_,_),tag in zip(self.objects,tags):
            try:
                current = self.client.head_object(**self._key(name))
            except ClientError as exc:
                if exc.response["ResponseMetadata"]["HTTPStatusCode"]==404:
                    continue
                raise
            if current["ETag"]!=tag:
                raise ValueError("Evidence replaced")
            remaining.append((name,tag))
        return remaining

    def resume_cleanup(self, journal, verify, *, expected=None):
        receipt = self._receipt(journal)
        if expected is not None and any(receipt[key]!=value for key,value in expected.items()):
            raise ValueError("Unexpected cleanup receipt")
        proof = receipt["movie"]

        def readback():
            metadata = {k:proof[k] for k in ("durationMs","stepMs","reason")}
            return _check_movie(verify(metadata,proof["sha256"]),proof)

        # Vault reads and S3 deletes cannot commit atomically. Keep a recoverable movie until both agree.
        clip = readback()
        # A prior controller may only have checked the SHA-256 of a non-playable payload.
        playback(clip,proof["durationMs"])
        with _protected_movie(journal,receipt,clip):
            for name,tag in self._remaining(receipt["tags"]):
                readback()
                self.client.delete_object(**self._key(name),IfMatch=tag)
            result = self.client.list_objects_v2(Bucket=self.bucket,Prefix=self.prefix,MaxKeys=1)
            if result["KeyCount"] or result["IsTruncated"]:
                raise ValueError("Residual evidence")
            readback()
        return receipt["release"]
