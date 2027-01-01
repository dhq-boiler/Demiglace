"""Synthetic evidence transport failures, no desktop or AWS account required."""
from functools import cache
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import pywintypes
from botocore.exceptions import ClientError
from aws_s3 import Evidence
from aws_s3_mock import bucket


@cache
def sample():
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"sample.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","testsrc2=size=160x90:rate=10",
                        "-frames:v","10","-c:v","libx264","-an",path],check=True,timeout=15)
        return path.read_bytes()


class Transfer(unittest.TestCase):
    def setUp(self):
        self.client,self.name = self.enterContext(bucket())
        self.attempt = uuid4()
        self.store = Evidence(self.client,self.name,self.attempt)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.journal = self.root/"cleanup.json"
        self.backup = self.root/"cleanup.json.recovery"
        self.clip = self.root/"capture.mp4"
        self.summary = self.root/"steps.json"
        self.clip.write_bytes(sample())
        self.hashes = {"Fixture.dll":sha256(b"test build").hexdigest()}
        self.environment = dict(recording=True,buildHash=self.hashes["Fixture.dll"],dpi=96)
        self.vault = self.clip.read_bytes()
        self.info = dict(attempt=str(self.attempt),variant="Exit",exitCode=73,outcome=None,
                         agent=dict(transport="named-pipe",actions=["ResetFixture","SaveFixture"],
                                    attempt=str(self.attempt),exitCode=73),
                         hashes=self.hashes,decoded=10,sha256=sha256(self.clip.read_bytes()).hexdigest(),
                         firstFrameMs=0,invokeMs=1,observedMs=2,endMs=1000,durationMs=1000,
                         epoch="2026-12-27T00:00:00+00:00")
        self.summary.write_text(json.dumps(self.info))
        self.addCleanup(self.clear)

    def clear(self):
        for key in self.keys():
            self.client.delete_object(Bucket=self.name,Key=key)

    def keys(self):
        return [x["Key"] for x in self.client.list_objects_v2(Bucket=self.name).get("Contents",[])]

    def stage(self):
        return self.store.stage(self.root,"Exit",self.hashes)

    def commit(self, digest, verify):
        return self.store.commit(digest,"Exit",self.hashes,lambda *a,**kw: None,self.environment,verify,self.journal)

    def readback(self, movie, digest):
        self.assertEqual(digest,self.info["sha256"])
        if self.vault is None:
            raise TimeoutError("No vault")
        return self.vault

    def test_unplayable_bytes_with_matching_digest_cannot_release_the_only_copy(self):
        self.vault = b"test payload"
        self.clip.write_bytes(self.vault)
        self.info["sha256"] = sha256(self.vault).hexdigest()
        self.summary.write_text(json.dumps(self.info))
        digest = self.stage()
        sent = []
        with self.assertRaises(ValueError):
            self.store.commit(digest,"Exit",self.hashes,lambda *a,**kw:sent.append(a[0]),
                              self.environment,self.readback,self.journal)
        self.assertEqual(sent,[])
        self.assertEqual(len(self.keys()),2)
        self.assertFalse(self.journal.exists())

    def test_only_a_complete_silent_h264_mp4_can_be_played_back(self):
        from replay_media import playback
        sample_file = self.root/"other.mp4"
        for reason, options in (
                ("quicktime",["-c:v","copy","-f","mov"]),
                ("audio",["-f","lavfi","-i","anullsrc","-shortest","-c:v","copy","-c:a","aac"]),
                ("codec",["-c:v","mpeg4"])):
            with self.subTest(reason=reason):
                subprocess.run(["ffmpeg","-nostdin","-y","-v","error","-i",self.clip,*options,sample_file],
                               check=True,timeout=15)
                with self.assertRaises(ValueError):
                    playback(sample_file.read_bytes(),1000)
        with self.assertRaises(ValueError):
            playback(self.clip.read_bytes()[:500],1000)

    def test_wrong_duration_or_frame_count_cannot_authorize_cleanup(self):
        for change in ({"durationMs":990},{"decoded":9}):
            with self.subTest(change=change):
                self.summary.write_text(json.dumps(dict(self.info,**change)))
                digest = self.stage()
                with self.assertRaises(ValueError):
                    self.commit(digest,self.readback)
                self.assertEqual(len(self.keys()),2)
                self.assertFalse(self.journal.exists())
                self.clear()

    def test_only_positive_integer_frame_counts_are_accepted_when_supplied(self):
        for value in (True,None,0,10.0):
            with self.subTest(value=value),self.assertRaisesRegex(ValueError,"frame count"):
                self.summary.write_text(json.dumps(dict(self.info,decoded=value)))
                self.stage()
        self.assertEqual(self.keys(),[])

    def test_unrelated_build_or_disabled_recording_stops_before_dispatch(self):
        digest = self.stage()
        for change in ({"buildHash":"0"*64},{"recording":False},{"recording":1}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.store.commit(digest,"Exit",self.hashes,self.fail,dict(self.environment,**change),
                                  self.readback,self.journal)
        self.assertFalse(self.journal.exists())
        self.assertEqual(len(self.keys()),2)

    def test_lost_put_response_and_explicit_resume(self):
        put = self.client.put_object
        def lost(**kw):
            put(**kw)
            raise TimeoutError()
        with patch.object(self.client,"put_object",lost),self.assertRaises(TimeoutError):
            self.stage()
        self.assertEqual(self.keys(),[self.store.prefix+"capture.mp4"])
        with self.assertRaises(ClientError):
            self.store.recover("","Exit",self.hashes)
        digest = self.stage()
        self.assertEqual(self.stage(),digest)
        self.assertEqual(self.commit(digest,self.readback),4)
        self.assertFalse(self.keys())
        self.assertFalse(self.backup.exists())

    def test_playback_requires_the_exact_attempt_build_timing_and_collection_receipt(self):
        digest = self.stage()
        self.assertEqual(self.commit(digest,self.readback),4)
        self.clip.unlink()
        self.summary.unlink()
        expected = dict(digest=digest,variant="Exit",hashes=self.hashes,environment=self.environment,info=self.info)
        proof = self.store.verify_playback(self.journal,self.readback,**expected)
        self.assertEqual(proof["decoded"],10)
        self.assertEqual(proof["reason"],"interrupted")
        for change in (dict(digest="0"*64),dict(variant="Fixed"),dict(hashes={"Fixture.dll":"a"*64}),
                       dict(environment=dict(self.environment,dpi=144)),
                       dict(info=dict(self.info,invokeMs=2)),dict(info=dict(self.info,attempt=str(uuid4())))):
            with self.subTest(fields=list(change)),self.assertRaises(ValueError):
                self.store.verify_playback(self.journal,self.readback,**dict(expected,**change))
        with self.assertRaisesRegex(ValueError,"readback mismatch"):
            self.store.verify_playback(self.journal,lambda *_: b"changed",**expected)

    def test_legacy_receipt_cannot_delete_unplayable_media_on_restart(self):
        digest = self.stage()
        with patch.object(self.client,"delete_object",side_effect=TimeoutError),self.assertRaises(TimeoutError):
            self.commit(digest,self.readback)
        self.vault = b"not a video"
        self.info["sha256"] = sha256(self.vault).hexdigest()
        for path in (self.journal,self.root/"cleanup.json.pending"):
            data = json.loads(path.read_bytes())
            data["movie"]["sha256"] = self.info["sha256"]
            path.write_text(json.dumps(data),encoding="utf8")
        with self.assertRaisesRegex(ValueError,"playback"):
            self.store.resume_cleanup(self.journal,self.readback)
        self.assertEqual(len(self.keys()),2)
        self.assertTrue(self.backup.exists())

    def test_restart_after_delete_reply_lost(self):
        delete = self.client.delete_object
        def lost(**kw):
            delete(**kw)
            raise TimeoutError()
        with patch.object(self.client,"delete_object",lost),self.assertRaises(TimeoutError):
            self.commit(self.stage(),self.readback)
        self.assertEqual(len(self.keys()),1)
        with self.assertRaises(ValueError):
            Evidence(self.client,self.name,uuid4()).resume_cleanup(self.journal,self.fail)
        restarted = Evidence(self.client,self.name,self.attempt)
        metadata=dict(durationMs=1000,stepMs=1,reason="interrupted")
        def lost_video(movie,digest):
            self.assertEqual(movie,metadata)
            self.assertEqual(digest,self.info["sha256"])
            raise ValueError("Vault movie unavailable")
        with self.assertRaisesRegex(ValueError,"Vault movie unavailable"):
            restarted.resume_cleanup(self.journal,lost_video)
        self.assertEqual(self.keys(),[self.store.prefix+"steps.json"])
        self.assertEqual(restarted.recover_local(self.journal),self.vault)
        self.assertEqual(restarted.resume_cleanup(self.journal,self.readback),4)
        self.assertFalse(self.keys())
        self.assertFalse(self.backup.exists())

    def test_replacement_survives_cleanup(self):
        digest = self.stage()
        def replace(*_):
            self.client.put_object(Bucket=self.name,Key=self.store.prefix+"capture.mp4",Body=b"changed")
            return self.vault
        with self.assertRaisesRegex(ValueError,"replaced"):
            self.commit(digest,replace)
        self.assertEqual(len(self.keys()),2)

    def test_conflicting_summary_preserves_original(self):
        digest = self.stage()
        self.summary.write_text(json.dumps(dict(self.info,endMs=999)))
        with self.assertRaises(ClientError):
            self.stage()
        self.assertEqual(self.store.recover(digest,"Exit",self.hashes)[0],self.info)

    def test_verification_failure_retains_both_objects(self):
        def unavailable(*_):
            raise TimeoutError()
        digest=self.stage()
        with self.assertRaises(TimeoutError):
            self.commit(digest,unavailable)
        self.assertEqual(len(self.keys()),2)
        self.assertFalse(self.journal.exists())
        with self.assertRaisesRegex(ValueError,"context changed"):
            self.store.commit(digest,"Exit",self.hashes,self.fail,dict(self.environment,dpi=144),self.fail,self.journal)
        self.assertEqual(len(self.keys()),2)
        self.assertEqual(self.commit(digest,self.readback),4)

    def test_movie_lost_after_collection_stops_the_first_delete(self):
        seen=[]
        def verify(movie,digest):
            self.assertEqual(digest,self.info["sha256"])
            seen.append("data" in movie)
            if "data" not in movie:
                raise ValueError("Vault movie unavailable")
            return self.vault
        with self.assertRaisesRegex(ValueError,"Vault movie unavailable"):
            self.commit(self.stage(),verify)
        self.assertEqual(seen,[True,False])
        self.assertTrue(self.journal.exists())
        self.assertEqual(len(self.keys()),2)

    def test_empty_or_wrong_readback_cannot_acknowledge_collection(self):
        digest = self.stage()
        for wrong in (None,True,b"",b"not the recording"):
            sent = []
            with self.subTest(value=wrong),self.assertRaisesRegex(ValueError,"readback mismatch"):
                self.store.commit(digest,"Exit",self.hashes,lambda action,*a,**kw:sent.append(action),
                                  self.environment,lambda *_:wrong,self.journal)
            self.assertEqual(sent,["recording"])
            self.assertFalse(self.journal.exists())
            self.assertFalse(self.backup.exists())
            self.assertEqual(len(self.keys()),2)

    def test_vault_changed_during_head_stops_before_deleting_either_object(self):
        head = self.client.head_object
        def replace(**kw):
            result = head(**kw)
            self.vault = b"wrong video"
            return result
        with patch.object(self.client,"head_object",replace),self.assertRaisesRegex(ValueError,"readback mismatch"):
            self.commit(self.stage(),self.readback)
        self.assertEqual(len(self.keys()),2)
        self.assertEqual(self.store.recover_local(self.journal),self.clip.read_bytes())

    def test_vault_lost_in_first_delete_preserves_video_and_stops_before_summary(self):
        delete = self.client.delete_object
        def lose_movie(**kw):
            result = delete(**kw)
            self.vault = None
            return result
        with patch.object(self.client,"delete_object",lose_movie),self.assertRaisesRegex(TimeoutError,"No vault"):
            self.commit(self.stage(),self.readback)
        self.assertEqual(self.keys(),[self.store.prefix+"steps.json"])
        self.assertNotIn(self.clip.read_bytes(),self.backup.read_bytes())
        restarted = Evidence(self.client,self.name,self.attempt)
        with self.assertRaisesRegex(TimeoutError,"No vault"):
            restarted.resume_cleanup(self.journal,self.readback)
        self.vault = restarted.recover_local(self.journal)
        self.assertEqual(self.vault,self.clip.read_bytes())
        self.assertEqual(restarted.resume_cleanup(self.journal,self.readback),4)
        self.assertFalse(self.keys())
        self.assertFalse(self.backup.exists())

    def test_vault_replaced_in_final_list_prevents_release_even_when_no_source_remains(self):
        listing = self.client.list_objects_v2
        def replace(**kw):
            result = listing(**kw)
            self.vault = b"replacement"
            return result
        with patch.object(self.client,"list_objects_v2",replace),self.assertRaisesRegex(ValueError,"readback mismatch"):
            self.commit(self.stage(),self.readback)
        self.assertFalse(self.keys())
        sealed = self.backup.read_bytes()
        self.assertEqual(self.store.recover_local(self.journal),self.clip.read_bytes())
        with self.assertRaisesRegex(ValueError,"readback mismatch"):
            self.store.resume_cleanup(self.journal,self.readback)
        self.assertEqual(self.backup.read_bytes(),sealed)
        self.vault = self.clip.read_bytes()
        with patch.object(self.client,"delete_object",side_effect=AssertionError("Repeated delete")):
            self.assertEqual(self.store.resume_cleanup(self.journal,self.readback),4)
        self.assertFalse(self.backup.exists())

    def test_recovery_file_requires_durable_storage_before_deletion(self):
        with patch("aws_s3.os.fsync",side_effect=[None,None,OSError("disk full")]),self.assertRaisesRegex(OSError,"disk full"):
            self.commit(self.stage(),self.readback)
        self.assertTrue(self.journal.exists())
        self.assertFalse(self.backup.exists())
        self.assertEqual(len(self.keys()),2)
        self.assertEqual(self.store.resume_cleanup(self.journal,self.readback),4)
        self.assertFalse(self.backup.exists())

    def test_cannot_overwrite_or_discard_unrelated_recovery_files(self):
        other = self.root/"prior.recovery"
        other.write_bytes(b"prior evidence")
        os.link(other,self.backup)
        with self.assertRaisesRegex(ValueError,"Invalid recovery file"):
            self.commit(self.stage(),self.readback)
        self.assertEqual(len(self.keys()),2)
        self.assertTrue(self.backup.samefile(other))
        self.backup.unlink()
        self.backup.write_bytes(b'"Y29ycnVwdA=="')
        with self.assertRaises(pywintypes.error):
            self.store.resume_cleanup(self.journal,self.readback)
        self.assertEqual(self.backup.read_bytes(),b'"Y29ycnVwdA=="')
        self.assertEqual(other.read_bytes(),b"prior evidence")
        self.assertEqual(len(self.keys()),2)

    def test_same_video_bound_to_different_attempt_cannot_authorize_cleanup(self):
        with patch.object(self.client,"delete_object",side_effect=TimeoutError),self.assertRaises(TimeoutError):
            self.commit(self.stage(),self.readback)
        previous = self.backup.read_bytes()
        other = uuid4()
        store = Evidence(self.client,self.name,other)
        for path in (self.journal,self.root/"cleanup.json.pending"):
            fields = json.loads(path.read_bytes())
            fields["attempt"] = str(other)
            path.write_text(json.dumps(fields),encoding="utf8")
        with self.assertRaises(pywintypes.error):
            store.recover_local(self.journal)
        with self.assertRaises(pywintypes.error):
            store.resume_cleanup(self.journal,self.readback)
        self.assertEqual(self.backup.read_bytes(),previous)
        self.assertEqual(len(self.keys()),2)

    def test_in_flight_cleanup_excludes_duplicate_cleanup_and_replacement(self):
        delete = self.client.delete_object
        removed = []
        def competing(**kw):
            with self.assertRaises(pywintypes.error) as denied:
                self.store.resume_cleanup(self.journal,self.readback)
            self.assertEqual(denied.exception.winerror,32)
            with self.assertRaises(PermissionError):
                self.backup.unlink()
            removed.append(kw["Key"])
            return delete(**kw)
        with patch.object(self.client,"delete_object",competing):
            self.assertEqual(self.commit(self.stage(),self.readback),4)
        self.assertEqual(removed,[self.store.prefix+name for name in ("capture.mp4","steps.json")])
        self.assertFalse(self.backup.exists())

    def test_summary_replaced_before_first_delete_keeps_both_sources(self):
        digest = self.stage()
        def replace(movie,digest):
            if "data" in movie:
                self.client.put_object(Bucket=self.name,Key=self.store.prefix+"steps.json",Body=b"new")
            return self.readback(movie,digest)
        with self.assertRaisesRegex(ValueError,"replaced"):
            self.commit(digest,replace)
        self.assertEqual(len(self.keys()),2)

    def test_conditional_delete_cannot_remove_replacement_after_head(self):
        delete = self.client.delete_object
        def replace(**kw):
            self.client.put_object(Bucket=self.name,Key=kw["Key"],ContentType="video/mp4",Body=b"changed")
            return delete(**kw)
        with patch.object(self.client,"delete_object",replace),self.assertRaises(ClientError) as error:
            self.commit(self.stage(),self.readback)
        self.assertEqual(error.exception.response["ResponseMetadata"]["HTTPStatusCode"],412)
        self.assertEqual(len(self.keys()),2)
        self.assertEqual(self.store._read(self.store.objects[0])[0],b"changed")
        self.assertEqual(self.store.recover_local(self.journal),self.vault)

    def test_local_cleanup_failure_never_repeats_a_confirmed_remote_delete(self):
        with patch("win32file.SetFileInformationByHandle",side_effect=PermissionError),self.assertRaises(PermissionError):
            self.commit(self.stage(),self.readback)
        self.assertFalse(self.keys())
        self.assertEqual(self.store.recover_local(self.journal),self.vault)
        with patch.object(self.client,"delete_object",side_effect=AssertionError("Repeated delete")):
            self.assertEqual(self.store.resume_cleanup(self.journal,self.readback),4)
        self.assertFalse(self.backup.exists())

    def test_session_archive_uses_same_readback_before_deletion(self):
        from aws_session_test import retain
        from session_evidence_test import fixture
        from session_s3 import SessionArchive

        source=self.root/"session"
        source.mkdir()
        fixture(source,self.attempt)
        archive,checksum=retain(source,self.attempt,self.root/"archives")
        info=json.loads((source/"steps.json").read_bytes())
        hashes=info["hashes"]
        environment=dict(recording=True,buildHash=hashes["Fixture.dll"],dpi=info["desktopDpi"])
        remote=SessionArchive(self.client,self.name,self.attempt)
        self.assertEqual(remote.stage(archive,checksum,hashes),checksum)
        metadata=dict(durationMs=info["durationMs"],stepMs=info["invokeMs"],reason=None)
        def verify(movie,digest):
            self.assertEqual(digest,info["sha256"])
            if "data" not in movie:
                self.assertEqual(movie,metadata)
                raise ValueError("Vault movie unavailable")
            return (source/"capture.mp4").read_bytes()
        with self.assertRaisesRegex(ValueError,"Vault movie unavailable"):
            remote.commit(checksum,"Original",hashes,lambda *_args,**_kwargs:None,environment,verify,self.journal)
        self.assertEqual(self.keys(),[remote.prefix+"session.zip"])
        def verify_recovery(movie,digest):
            self.assertEqual(movie,metadata)
            self.assertEqual(digest,info["sha256"])
            return (source/"capture.mp4").read_bytes()
        delete=self.client.delete_object
        def lose_response(**kwargs):
            delete(**kwargs)
            raise TimeoutError()
        with patch.object(self.client,"delete_object",lose_response),self.assertRaises(TimeoutError):
            remote.resume_cleanup(self.journal,verify_recovery)
        self.assertFalse(self.keys())
        self.assertEqual(remote.recover_local(self.journal),(source/"capture.mp4").read_bytes())
        with self.assertRaisesRegex(ValueError,"Vault movie unavailable"):
            remote.resume_cleanup(self.journal,verify)
        self.assertEqual(remote.resume_cleanup(self.journal,verify_recovery),6)
        self.assertFalse(self.keys())
        self.assertFalse(self.backup.exists())

    def test_old_pending_record_can_be_verified_before_any_delete(self):
        digest=self.stage()
        def lost(*_):
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.commit(digest,lost)
        pending=self.journal.with_name(self.journal.name+".pending")
        old=json.loads(pending.read_bytes())
        del old["movie"]
        pending.write_text(json.dumps(old),encoding="utf8")
        self.assertEqual(self.commit(digest,self.readback),4)
        self.assertEqual(json.loads(pending.read_bytes()),old)
        self.assertEqual(json.loads(self.journal.read_bytes())["movie"]["sha256"],self.info["sha256"])
        self.assertFalse(self.keys())

    def test_old_completed_record_without_video_identity_holds_the_objects(self):
        with patch.object(self.client,"delete_object",side_effect=TimeoutError),self.assertRaises(TimeoutError):
            self.commit(self.stage(),self.readback)
        for path in (self.journal,self.journal.with_name(self.journal.name+".pending")):
            old=json.loads(path.read_bytes())
            del old["movie"]
            path.write_text(json.dumps(old),encoding="utf8")
        with self.assertRaisesRegex(ValueError,"Missing or invalid movie proof"):
            self.store.resume_cleanup(self.journal,self.fail)
        self.assertEqual(len(self.keys()),2)

    def test_interruption_before_receipt_published_requires_verification_again(self):
        digest=self.stage()
        verified=[]
        def verify(movie,digest):
            verified.append("data" in movie)
            return self.readback(movie,digest)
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
        self.assertEqual(verified,[True,True,False,False,False,False])

    def test_interrupted_journal_write_never_dispatches(self):
        with patch("aws_s3.os.fsync",side_effect=OSError("full")),self.assertRaisesRegex(OSError,"full"):
            self.store.commit(self.stage(),"Exit",self.hashes,self.fail,self.environment,self.fail,self.journal)
        self.assertEqual(set(self.root.iterdir()),{self.clip,self.summary})
        self.assertEqual(len(self.keys()),2)

    def test_receipt_and_intent_must_match_before_first_delete(self):
        with patch.object(self.client,"delete_object",side_effect=TimeoutError),self.assertRaises(TimeoutError):
            self.commit(self.stage(),self.readback)
        receipt=json.loads(self.journal.read_bytes())
        for updated in (dict(receipt,digest="0"*64),dict(receipt,movie=dict(receipt["movie"],sha256="0"*64))):
            self.journal.write_text(json.dumps(updated),encoding="utf8")
            with self.assertRaisesRegex(ValueError,"context changed"):
                self.store.resume_cleanup(self.journal,self.fail)
            self.assertEqual(len(self.keys()),2)

    def test_digest_and_clip_mismatch(self):
        digest = self.stage()
        with self.assertRaises(ValueError):
            self.store.recover("0"*64,"Exit",self.hashes)
        self.client.put_object(Bucket=self.name,Key=self.store.prefix+"capture.mp4",
                               Body=b"wrong",ContentType="video/mp4")
        with self.assertRaises(ValueError):
            self.store.recover(digest,"Exit",self.hashes)

    def test_other_attempt_and_oversize_rejected_before_upload(self):
        with self.assertRaises(ValueError):
            Evidence(self.client,self.name,uuid4()).stage(self.root,"Exit",self.hashes)
        self.clip.write_bytes(bytes(1048577))
        with self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.keys())

    def test_unexpected_objects_block_release_without_cross_attempt_deletion(self):
        other = str(uuid4())+"/capture.mp4"
        for key in (other,self.store.prefix+"unknown"):
            self.client.put_object(Bucket=self.name,Key=key,Body=b"other")
        with self.assertRaisesRegex(ValueError,"Residual"):
            self.commit(self.stage(),self.readback)
        self.assertCountEqual(self.keys(),[other,self.store.prefix+"unknown"])


if __name__=="__main__":
    unittest.main()
