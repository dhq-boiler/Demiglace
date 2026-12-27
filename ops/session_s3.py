"""Offline transport of an intact Session 0 ZIP through the synthetic S3 bucket."""
from botocore.exceptions import ClientError

from aws_s3 import Evidence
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
        if (not environment["recording"] or environment["buildHash"]!=hashes["Fixture.dll"]
                or type(environment["dpi"]) is not int or environment["dpi"]!=info["desktopDpi"]):
            raise ValueError("Session recording environment mismatch")
