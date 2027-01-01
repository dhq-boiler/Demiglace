"""Offline transport of an intact Session 0 ZIP through the synthetic S3 bucket."""
from botocore.exceptions import ClientError

from aws_s3 import Evidence, transfer_context
from session_vault import verify_snapshot


class SessionArchive(Evidence):
    objects = (("session.zip","application/zip",3*1024**2),)

    def stage(self,path,expected,hashes):
        name,mime,limit=self.objects[0]
        if path.is_symlink() or not path.is_file():
            raise ValueError("Invalid archive path")
        with path.open("rb") as source:
            raw=source.read(limit+1)
        verify_snapshot(raw,expected,self.attempt,hashes)
        try:
            self.client.put_object(**self._key(name),Body=raw,ContentType=mime,IfNoneMatch="*")
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"]!=412 or self._read(self.objects[0])[0]!=raw:
                raise
        return expected

    def recover(self,digest,variant,hashes):
        if variant!="Original":
            raise ValueError("Unexpected session variant")
        raw,tag=self._read(self.objects[0])
        info,clip=verify_snapshot(raw,digest,self.attempt,hashes)
        return info,clip,(tag,)

    def check_environment(self,info,hashes,environment):
        if (environment.get("recording") is not True or environment["buildHash"]!=hashes["Fixture.dll"]
                or type(environment["dpi"]) is not int or environment["dpi"]!=info["desktopDpi"]):
            raise ValueError("Session recording environment mismatch")


class SessionRecovery:
    """Result adapter for the offline guardian. The recorder cannot authorize its own cleanup."""

    def __init__(self, archive, journal, verify, *, digest, hashes, environment, info):
        self.archive = archive
        self.journal = journal
        self.verify = verify
        self.expected = dict(digest=digest,variant="Original",hashes=hashes,environment=environment,info=info)
        self.recipe = transfer_context("Original",hashes,environment)

    def _read(self, row, *, final=False):
        if (row["job"]!=self.archive.attempt.hex or row["plan"]["recipe"]!=self.recipe
                or not row.get("sent") or not row.get("ids")):
            raise ValueError("Unrelated recording")
        collected = self.journal.exists()
        if not collected and not final:
            return None
        if self.journal.with_name(self.journal.name+".recovery").exists():
            if not final:
                return None
            raise ValueError("Incomplete transfer")
        # The journal is written before the last conditional DELETE is acknowledged.
        page = self.archive.client.list_objects_v2(Bucket=self.archive.bucket,Prefix=self.archive.prefix,MaxKeys=1)
        if page["KeyCount"] or page["IsTruncated"]:
            if not final:
                return None
            raise ValueError("Recording still staged")
        if not collected:
            if self.journal.with_name(self.journal.name+".pending").exists():
                raise ValueError("Missing collection receipt")
            return None
        return self.archive.verify_playback(self.journal,self.verify,**self.expected)

    def protect_result(self, row):
        movie = self._read(row)
        return movie["sha256"] if movie else None

    def preserve(self, row):
        first, second = row["zeros"]
        if second-first<30 or first<row.get("terminate",{}).get("at",row["sent"]):
            raise ValueError("Missing consecutive empty inventories")
        movie = self._read(row,final=True)
        if movie is None:
            return {"result":"unconfirmed"}
        expected = row.get("terminate",{}).get("evidence")
        if expected is not None and movie["sha256"]!=expected:
            raise ValueError("Recording changed after termination")
        return {"result":"observed" if expected else "unconfirmed", "received":movie["sha256"],
                "receipt":self.expected["digest"], "movie":movie}

    def empty(self, row):
        if self.preserve(row)!=row["proof"]:
            raise ValueError("Recording changed during cleanup")
