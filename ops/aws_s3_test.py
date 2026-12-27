"""Synthetic evidence transport failures, no desktop or AWS account required."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from botocore.exceptions import ClientError
from aws_s3 import Evidence
from aws_s3_mock import bucket


class Transfer(unittest.TestCase):
    def setUp(self):
        self.client,self.name = self.enterContext(bucket())
        self.attempt = uuid4()
        self.store = Evidence(self.client,self.name,self.attempt)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.journal = self.root/"cleanup.json"
        self.clip = self.root/"capture.mp4"
        self.summary = self.root/"steps.json"
        self.clip.write_bytes(b"test payload")
        self.info = dict(attempt=str(self.attempt),variant="Exit",exitCode=73,outcome=None,
                         agent=dict(transport="named-pipe",actions=["ResetFixture","SaveFixture"],
                                    attempt=str(self.attempt),exitCode=73),
                         hashes={},sha256=sha256(self.clip.read_bytes()).hexdigest(),
                         firstFrameMs=0,invokeMs=1,observedMs=2,endMs=3,durationMs=3,
                         epoch="2026-12-27T00:00:00+00:00")
        self.summary.write_text(json.dumps(self.info))
        self.addCleanup(self.clear)

    def clear(self):
        for key in self.keys():
            self.client.delete_object(Bucket=self.name,Key=key)

    def keys(self):
        return [x["Key"] for x in self.client.list_objects_v2(Bucket=self.name).get("Contents",[])]

    def stage(self):
        return self.store.stage(self.root,"Exit",{})

    def commit(self, digest, verify):
        return self.store.commit(digest,"Exit",{},lambda *a,**kw: None,{},verify,self.journal)

    def test_lost_put_response_and_explicit_resume(self):
        put = self.client.put_object
        def lost(**kw):
            put(**kw)
            raise TimeoutError()
        with patch.object(self.client,"put_object",lost),self.assertRaises(TimeoutError):
            self.stage()
        self.assertEqual(self.keys(),[self.store.prefix+"capture.mp4"])
        with self.assertRaises(ClientError):
            self.store.recover("","Exit",{})
        digest = self.stage()
        self.assertEqual(self.stage(),digest)
        self.assertEqual(self.commit(digest,lambda *_: None),4)
        self.assertFalse(self.keys())

    def test_restart_after_delete_reply_lost(self):
        delete = self.client.delete_object
        def lost(**kw):
            delete(**kw)
            raise TimeoutError()
        with patch.object(self.client,"delete_object",lost),self.assertRaises(TimeoutError):
            self.commit(self.stage(),lambda *_: None)
        self.assertEqual(len(self.keys()),1)
        with self.assertRaises(ValueError):
            Evidence(self.client,self.name,uuid4()).resume_cleanup(self.journal)
        restarted = Evidence(self.client,self.name,self.attempt)
        self.assertEqual(restarted.resume_cleanup(self.journal),4)
        self.assertFalse(self.keys())

    def test_replacement_survives_cleanup(self):
        digest = self.stage()
        def replace(*_):
            self.client.put_object(Bucket=self.name,Key=self.store.prefix+"capture.mp4",Body=b"changed")
        with self.assertRaisesRegex(ValueError,"replaced"):
            self.commit(digest,replace)
        self.assertEqual(len(self.keys()),2)

    def test_conflicting_summary_preserves_original(self):
        digest = self.stage()
        self.summary.write_text(json.dumps(dict(self.info,endMs=4)))
        with self.assertRaises(ClientError):
            self.stage()
        self.assertEqual(self.store.recover(digest,"Exit",{})[0],self.info)

    def test_verification_failure_retains_both_objects(self):
        def unavailable(*_):
            raise TimeoutError()
        digest=self.stage()
        with self.assertRaises(TimeoutError):
            self.commit(digest,unavailable)
        self.assertEqual(len(self.keys()),2)
        self.assertFalse(self.journal.exists())
        with self.assertRaisesRegex(ValueError,"context changed"):
            self.store.commit(digest,"Exit",{},self.fail,{"dpi":144},self.fail,self.journal)
        self.assertEqual(len(self.keys()),2)
        self.assertEqual(self.commit(digest,lambda *_:None),4)

    def test_interruption_before_receipt_published_requires_verification_again(self):
        digest=self.stage()
        verified=[]
        def verify(*_):
            verified.append(True)
        import os
        link=os.link
        def broken(source,target):
            if target==self.journal:
                raise OSError("publish failure")
            link(source,target)
        with patch("aws_s3.os.link",broken),self.assertRaisesRegex(OSError,"publish failure"):
            self.commit(digest,verify)
        self.assertFalse(self.journal.exists())
        self.assertEqual(len(self.keys()),2)
        self.assertEqual(set(self.root.iterdir()),{self.clip,self.summary,self.root/"cleanup.json.pending"})
        self.assertEqual(self.commit(digest,verify),4)
        self.assertEqual(verified,[True,True])

    def test_interrupted_journal_write_never_dispatches(self):
        with patch("aws_s3.os.fsync",side_effect=OSError("full")),self.assertRaisesRegex(OSError,"full"):
            self.store.commit(self.stage(),"Exit",{},self.fail,{},self.fail,self.journal)
        self.assertEqual(set(self.root.iterdir()),{self.clip,self.summary})
        self.assertEqual(len(self.keys()),2)

    def test_receipt_and_intent_must_match_before_first_delete(self):
        with patch.object(self.client,"delete_object",side_effect=TimeoutError),self.assertRaises(TimeoutError):
            self.commit(self.stage(),lambda *_:None)
        receipt=json.loads(self.journal.read_bytes())
        self.journal.write_text(json.dumps(dict(receipt,digest="0"*64)))
        with self.assertRaisesRegex(ValueError,"context changed"):
            self.store.resume_cleanup(self.journal)
        self.assertEqual(len(self.keys()),2)

    def test_digest_and_clip_mismatch(self):
        digest = self.stage()
        with self.assertRaises(ValueError):
            self.store.recover("0"*64,"Exit",{})
        self.client.put_object(Bucket=self.name,Key=self.store.prefix+"capture.mp4",
                               Body=b"wrong",ContentType="video/mp4")
        with self.assertRaises(ValueError):
            self.store.recover(digest,"Exit",{})

    def test_other_attempt_and_oversize_rejected_before_upload(self):
        with self.assertRaises(ValueError):
            Evidence(self.client,self.name,uuid4()).stage(self.root,"Exit",{})
        self.clip.write_bytes(bytes(1048577))
        with self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.keys())

    def test_unexpected_objects_block_release_without_cross_attempt_deletion(self):
        other = str(uuid4())+"/capture.mp4"
        for key in (other,self.store.prefix+"unknown"):
            self.client.put_object(Bucket=self.name,Key=key,Body=b"other")
        with self.assertRaisesRegex(ValueError,"Residual"):
            self.commit(self.stage(),lambda *_: None)
        self.assertCountEqual(self.keys(),[other,self.store.prefix+"unknown"])


if __name__=="__main__":
    unittest.main()
