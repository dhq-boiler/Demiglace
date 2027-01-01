"""A receipt must survive independently of the guest bucket before that bucket is emptied."""

import base64
import gzip
from hashlib import sha256
from io import BytesIO

from authority import Refused, canonical, require
from botocore.exceptions import ClientError
from operator_trial import GuestFailure, Halt, check_output, signed_return

KIT = "kit.zip"
RESULT = "result.json"


def checksum(hexdigest):
    return base64.b64encode(bytes.fromhex(hexdigest)).decode("ascii")


def contents(reply, limit):
    with reply["Body"] as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) == reply["ContentLength"] <= limit, "object-length")
    return data


class Storage:
    def __init__(self, s3, config):
        self.api = s3
        self.cfg = config
        self.owner = {"ExpectedBucketOwner": config["ACCOUNT"]}

    def images(self, row):
        proof = row.get("proof", {})
        require(row["phase"] == "closed" and proof.get("result") == "observed", "no-images")
        response = self.api.get_object(
            Bucket=self.cfg["VAULT"], Key=row["job"] + "/result.json", **self.owner
        )
        raw = contents(response, 360000)
        require(sha256(raw).hexdigest() == proof["received"], "archive-conflict")
        recording = {}
        frames, steps, _, diagnostic = check_output(raw, row["plan"], row["ids"]["vm"], recording=recording)
        require(diagnostic == proof.get("diagnostic"), "archive-conflict")
        images = []
        for frame in frames:
            # Do not return the raw guest envelope, PNG metadata, VM ID or storage location.
            out = BytesIO()
            frame.info.clear()
            frame.save(out, format="PNG", optimize=True)
            require(out.tell() <= 65536, "normalized-image-size")
            images.append(base64.b64encode(out.getvalue()).decode("ascii"))
        response = {"frames": images, "steps": steps}
        if recording:
            require(row.get("verdict") == "observed" and proof.get("movie") == recording["movie"]
                    and row.get("terminate", {}).get("evidence") == proof["received"], "archive-conflict")
            # Never forward guest-controlled gzip headers or optional metadata to the reader.
            response["video"] = base64.b64encode(gzip.compress(recording["clip"], mtime=0)).decode("ascii")
        return response

    def stage(self, row):
        plan = row["plan"]
        data = contents(
            self.api.get_object(
                Bucket=self.cfg["ARTIFACTS"],
                Key="fixture.zip",
                VersionId=self.cfg["KIT_VERSION"],
                **self.owner,
            ),
            plan["size"],
        )
        require(len(data) == plan["size"] and sha256(data).hexdigest() == plan["kit"], "kit")
        bucket = row["network"]["BUCKET"]
        meta = signed_return(self.api, bucket)
        self.api.put_object(
            Bucket=bucket,
            Key=KIT,
            IfNoneMatch="*",
            Body=data,
            Metadata=meta,
            ChecksumSHA256=checksum(plan["kit"]),
            **self.owner,
        )
        head = self.head(bucket, KIT)
        self.check_kit(head, plan)
        require(head["Metadata"] == meta, "return-path")

    def head(self, bucket, key):
        return self.api.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED", **self.owner)

    @staticmethod
    def check_kit(head, plan):
        require(
            head["ContentLength"] == plan["size"] and head.get("ChecksumSHA256") == checksum(plan["kit"]),
            "unknown-kit",
        )

    def keys(self, row):
        page = self.api.list_objects_v2(Bucket=row["network"]["BUCKET"], MaxKeys=3, **self.owner)
        items = {o["Key"]: o["ETag"] for o in page.get("Contents", [])}
        require(
            not page["IsTruncated"] and len(items) == page["KeyCount"] and set(items) <= {KIT, RESULT},
            "unknown-object",
        )
        return items

    def seal(self, key, data):
        h = sha256(data).hexdigest()
        args = dict(Bucket=self.cfg["VAULT"], Key=key, **self.owner)
        try:
            self.api.put_object(**args, IfNoneMatch="*", ChecksumSHA256=checksum(h), Body=data)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "PreconditionFailed":
                raise
        # A lost PUT response or an earlier object is acceptable only for the same proof.
        self.verify(key, h)
        return h

    def verify(self, key, hexdigest):
        reply = self.api.get_object(Bucket=self.cfg["VAULT"], Key=key, **self.owner)
        require(sha256(contents(reply, 400000)).hexdigest() == hexdigest, "archive-conflict")

    def protect_result(self, row):
        return self.result_proof(row, self.keys(row)).get("received")

    def result_proof(self, row, items):
        expected = row.get("terminate", {}).get("evidence")
        if RESULT not in items:
            require(expected is None, "changed-result")
            return {"result": "unconfirmed"}
        require(row.get("sent") and row.get("ids"), "unexpected-result")
        reply = self.api.get_object(Bucket=row["network"]["BUCKET"], Key=RESULT, IfMatch=items[RESULT], **self.owner)
        data = contents(reply, 360000)
        require(expected is None or sha256(data).hexdigest() == expected, "changed-result")
        try:
            recording = {}
            _, steps, session, diagnostic = check_output(data, row["plan"], row["ids"]["vm"], recording=recording)
            proof = dict(result="observed", steps=steps, session=session)
            if recording:
                proof["movie"] = recording["movie"]
        except GuestFailure as failure:
            proof = dict(result="guest-failed", stage=failure.phase)
            diagnostic = failure.diagnostic
        except Halt:
            raise Refused("invalid-result") from None
        if diagnostic is not None:
            proof["diagnostic"] = diagnostic
        key = row["job"] + "/result.json"
        if expected is None:
            expected = self.seal(key, data)
        else:
            self.verify(key, expected)
        proof["received"] = expected
        return proof

    def preserve(self, row):
        items = self.keys(row)
        bucket = row["network"]["BUCKET"]
        plan = row["plan"]
        if KIT in items:
            head = self.head(bucket, KIT)
            require(head["ETag"] == items[KIT], "changed-kit")
            self.check_kit(head, plan)
        elif row.get("sent") or row.get("dry"):
            raise Refused("missing-kit")
        proof = dict(self.result_proof(row, items), items=items)
        receipt = {
            k: row[k]
            for k in (
                "job",
                "grant",
                "release",
                "mode",
                "start",
                "deadline",
                "charge",
                "plan",
                "stack",
                "network",
                "lastCheck",
                "fault",
                "sent",
                "spec",
                "ids",
                "terminate",
                "removeDisk",
                "zeros",
                "trail",
            )
            if k in row
        }
        if row.get("recoveryDrill") is True:
            receipt.update({k: row[k] for k in ("recoveryDrill", "discarded", "cancelled", "bound", "verified") if k in row})
        proof["receipt"] = self.seal(
            row["job"] + "/receipt.json", canonical(dict(receipt, proof=proof)).encode()
        )
        return proof

    def empty(self, row):
        bucket, job, proof = row["network"]["BUCKET"], row["job"], row["proof"]

        def readback():
            self.verify(job + "/receipt.json", proof["receipt"])
            if "received" in proof:
                self.verify(job + "/result.json", proof["received"])

        require(
            self.api.get_bucket_versioning(Bucket=bucket, **self.owner).get("Status") is None,
            "versioned-bucket",
        )
        uploads = self.api.list_multipart_uploads(Bucket=bucket, MaxUploads=1, **self.owner)
        require(not uploads.get("Uploads") and not uploads.get("IsTruncated"), "multipart-upload")
        items = self.keys(row)
        require(items.items() <= proof["items"].items(), "changed-object")
        for key, etag in items.items():
            if key == KIT:
                self.check_kit(self.head(bucket, key), row["plan"])
            else:
                reply = self.api.get_object(Bucket=bucket, Key=key, IfMatch=etag, **self.owner)
                require(sha256(contents(reply, 360000)).hexdigest() == proof["received"], "changed-result")
        for key, etag in items.items():
            readback()
            self.api.delete_object(Bucket=bucket, Key=key, IfMatch=etag, **self.owner)
        require(not self.keys(row), "not-empty")
        readback()
