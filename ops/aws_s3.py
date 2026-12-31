"""Offline trial for a single-writer, unversioned evidence bucket."""
from contextlib import closing
from hashlib import sha256
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from botocore.exceptions import ClientError

from aws_transfer import collect, validate

FILES = (("capture.mp4", "video/mp4", 1048576), ("steps.json", "application/json", 16384))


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
        pass

    def commit(self, digest, variant, hashes, send, environment, verify, journal):
        if journal.exists():
            raise FileExistsError(journal)
        info,clip,tags = self.recover(digest,variant,hashes)
        self.check_environment(info,hashes,environment)
        movie = validate(info,clip,self.attempt,variant,hashes)
        proof = {key:movie[key] for key in ("durationMs","stepMs","reason")}
        proof["sha256"] = info["sha256"]
        context = json.dumps([variant,hashes,environment],sort_keys=True,allow_nan=False).encode()
        intent = dict(bucket=self.bucket,attempt=str(self.attempt),digest=digest,
                      context=sha256(context).hexdigest(),tags=list(tags),movie=proof)
        pending = journal.with_name(journal.name+".pending")
        if pending.exists():
            prior = {key:value for key,value in intent.items() if key!="movie"}
            if json.loads(pending.read_bytes()) not in (intent,prior):
                raise ValueError("Transfer context changed")
        else:
            publish(pending,intent)
        release = collect(send,info,clip,self.attempt,variant,hashes,environment,verify)
        publish(journal,dict(intent,release=release))
        return self.resume_cleanup(journal,verify)

    def resume_cleanup(self, journal, verify):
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
                or type(tags) is not list or len(tags)!=len(self.objects) or type(release) is not int or release not in (4,6)
                or not all(type(t) is str and re.fullmatch(r'"[0-9a-f]{32}"',t) for t in tags)):
            raise ValueError("Invalid cleanup receipt")
        digest = proof["sha256"]
        duration,step,reason = (proof[key] for key in ("durationMs","stepMs","reason"))
        if (type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}",digest)
                or type(duration) is not int or type(step) is not int or not 0<=step<duration<=30000
                or reason!=("interrupted" if release==4 else None)):
            raise ValueError("Invalid movie proof")
        # The source movie may have been removed before an interrupted delete was acknowledged.
        verify(dict(durationMs=duration,stepMs=step,reason=reason),digest)
        for (name,_,_),tag in zip(self.objects,tags):
            try:
                current = self.client.head_object(**self._key(name))
            except ClientError as exc:
                if exc.response["ResponseMetadata"]["HTTPStatusCode"]==404:
                    continue
                raise
            if current["ETag"]!=tag:
                raise ValueError("Evidence replaced")
            self.client.delete_object(**self._key(name),IfMatch=tag)
        result = self.client.list_objects_v2(Bucket=self.bucket,Prefix=self.prefix,MaxKeys=1)
        if result["KeyCount"] or result["IsTruncated"]:
            raise ValueError("Residual evidence")
        return release
