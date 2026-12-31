"""G1. A queued synthetic recording must fit the vault without dropping frames or replaying actions."""
import hashlib
import json
from pathlib import Path
from random import Random
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
from uuid import uuid4

from PIL import Image
from aws_recorder import AGENT, QUEUE_MOVIE_BYTES, encode_capture, record
from aws_session_test import retain
from session_vault import read_evidence


class Recording(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.attempt=uuid4()

    def capture(self, folder, width, height, *, queued=False):
        folder.mkdir()
        calls=[]
        real_run=subprocess.run

        def fixture(args, **options):
            if args[0]!=AGENT:
                return real_run(args,**options)
            self.assertEqual(args[1:],("--interactive",self.attempt.hex))
            calls.append(args)
            work=options["cwd"]
            trial=str(self.attempt)
            payload=json.dumps(dict(transport="named-pipe",attempt=trial,exitCode=0,
                                    actions=["ResetFixture","SaveFixture"])).encode()
            (work/"agent.json").write_bytes(payload)
            (work/"session.json").write_text(json.dumps(dict(controller=0,desktop=1,
                attempt=trial,receipt=hashlib.sha256(payload).hexdigest().upper())))
            data=dict(Width=width,Height=height,Times=list(range(0,1200,120)),end=1200,
                      epoch="2026-12-27T00:00:00Z",invoked=120,observed=1080,
                      outcome="保存失敗  ·  Draft title is empty.",teardownMs=30,deferred=False)
            (work/"timing.json").write_text(json.dumps(data),encoding="utf8")
            rng=Random(1)
            with (work/"frames.bgra").open("wb") as raw:
                for i in range(10):
                    image=Image.frombytes("L",(width,height),rng.randbytes(width*height)).convert("RGB")
                    image.paste((35,135,135),(width//25,height*45//100,(i+1)*width//12,height*54//100))
                    raw.write(image.tobytes("raw","BGRX"))
            return subprocess.CompletedProcess(args,0,b"")

        with patch("aws_recorder.subprocess.run",side_effect=fixture):
            record(folder,35,attempt=self.attempt,variant="Original",agent=True,session_zero=True,
                   **({"queue_limit":True} if queued else {}))
        self.assertEqual(len(calls),1)
        return json.loads((folder/"steps.json").read_bytes())

    def test_queue_limit_is_inclusive_and_local_evidence_is_not_capped(self):
        for size,queued,count in ((QUEUE_MOVIE_BYTES-1,True,1),(QUEUE_MOVIE_BYTES,True,1),
                                  (QUEUE_MOVIE_BYTES+1,True,2),(QUEUE_MOVIE_BYTES+1,False,1)):
            with self.subTest(size=size,queued=queued):
                paths=[]
                def encode(*args):
                    paths.append(args[-1])
                    paths[-1].write_bytes(b"x"*(size if len(paths)==1 else QUEUE_MOVIE_BYTES))
                out=self.root/(str(size)+str(queued)+".mp4")
                encode_capture(encode,out,queue_limit=queued)
                self.assertEqual(len(paths),count)
                self.assertEqual(out.stat().st_size,QUEUE_MOVIE_BYTES if count==2 else size)

    def test_oversize_capture_still_matches_steps_in_vault(self):
        local=self.root/"local"
        queue=self.root/"queue"
        original=self.capture(local,640,360)
        self.assertGreater((local/"capture.mp4").stat().st_size,1024**2)
        final=self.capture(queue,640,360,queued=True)
        for field in ("frameMs","durationMs","decoded","invokeMs","observedMs","outcome"):
            self.assertEqual(final[field],original[field])
        final["desktopDpi"]=96
        (queue/"steps.json").write_text(json.dumps(final),encoding="utf8")
        archive,checksum=retain(queue,self.attempt,self.root/"archives")
        info,video=read_evidence(archive,checksum,self.attempt,final["hashes"])
        self.assertEqual(final,info)
        self.assertLessEqual(len(video),1024**2)
        self.assertEqual(hashlib.sha256(video).hexdigest(),final["sha256"])

    def test_oversize_after_retry_cannot_create_a_queue_receipt(self):
        queue=self.root/"queue"
        with self.assertRaisesRegex(ValueError,"vault limit"):
            self.capture(queue,896,560,queued=True)
        self.assertFalse((queue/"steps.json").exists())


if __name__=="__main__":
    main()
