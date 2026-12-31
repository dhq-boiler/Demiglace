"""Use the real synthetic Save method, with no desktop, agent, or user data."""
from hashlib import sha256
from datetime import datetime, timedelta, timezone
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

import requests
from cryptography.hazmat.primitives import hashes as algorithms

from aws_guest_test import Binding, issue, serve
from aws_recorder import prepare_subject
from aws_transfer import collect
import guest_fixture as guest
import guest_fixture_build as builder
import guest_render


class OffscreenResults(unittest.TestCase):
    def setUp(self):
        self.attempt = uuid4()
        self.data = dict(attempt=str(self.attempt),mode="offscreen",variant="Original",
                         actions=["ResetFixture","SaveFixture"],epoch="2026-01-01T00:00:00+00:00",
                         times=[0,*range(350,1051,70),1058],invoked=350,observed=1058,
                         outcome="保存失敗  ·  Draft title is empty.")

    def test_offscreen_report_is_bound_to_its_trial_and_cannot_claim_a_desktop_receipt(self):
        guest_render.validate_layout(self.data,self.attempt,"Original")
        for key,value in (("attempt",str(uuid4())),("variant","Fixed"),("mode","desktop"),("agent",{}),
                          ("actions",["SaveFixture"]),("outcome","保存完了  ·  無題"),("epoch","2000-01-01")):
            with self.subTest(field=key), self.assertRaises(ValueError):
                guest_render.validate_layout({**self.data,key:value},self.attempt,"Original")

    def test_incomplete_or_inconsistent_frame_times_cannot_be_used_for_seeking(self):
        times = self.data["times"]
        for key,value in (("observed",1057),("invoked",125),("times",[False,*times[1:]]),
                          ("times",times[:-1]),("times",[0,350,350,*times[3:]]),
                          ("times",[0,350,370,*times[3:]]),("times",[0,350,430.0,*times[3:]])):
            with self.subTest(field=key, value=value), self.assertRaises(ValueError):
                guest_render.validate_layout({**self.data,key:value},self.attempt,"Original")


def headless(folder, attempt, variant, payload):
    if variant not in ("Original","Fixed"):
        raise ValueError("No desktop exit simulation here")
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        subject = Path(scratch)/"subject"
        hashes = prepare_subject(subject,attempt,variant,payload)
        subprocess.run(["pwsh","-NoProfile","-NonInteractive","-File",Path(__file__).with_name("Test-GuestSave.ps1"),
                        "-Directory",subject,"-Attempt",str(attempt),"-Variant",variant],check=True,timeout=10)
        trace = guest.observation(subject,attempt,variant)
    clip = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
        "testsrc2=s=360x180:r=8","-t","1","-an","-c:v","libx264","-bf","0","-movflags",
        "frag_keyframe+empty_moov+default_base_moof","-f","mp4","pipe:1"],timeout=8)
    receipt = dict(attempt=str(attempt),transport="named-pipe",actions=["ResetFixture","SaveFixture"],exitCode=0)
    info = dict(attempt=str(attempt),variant=variant,exception=trace,agent=receipt,exitCode=0,hashes=hashes,
                outcome="保存失敗  ·  Draft title is empty." if trace else "保存完了  ·  無題",
                sha256=sha256(clip).hexdigest(),epoch="2026-01-01T00:00:00Z",
                firstFrameMs=0,invokeMs=125,observedMs=250,endMs=1000,durationMs=1000)
    (folder/"steps.json").write_text(json.dumps(info),encoding="utf-8")
    (folder/"capture.mp4").write_bytes(clip)


class GuestFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        target = Path(temp.name)/"payload"
        builder.build(target)
        cls.payload = guest.load(target)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.subject = self.root/"subject"

    def test_offscreen_entry_rejects_extra_arguments_invalid_trials_and_reused_results(self):
        attempt = uuid4()
        prepare_subject(self.subject,attempt,"Fixed",self.payload)
        trial = self.subject/"trial.txt"
        result = self.subject/(attempt.hex+".txt")
        for args,body,code in ((["--check-layout","extra"],f"{attempt}\nFixed",2),
                               (["--unknown"],f"{attempt}\nFixed",2),
                               (["--check-layout"],f"{attempt}\nExit",4),
                               (["--check-layout"],f"{attempt}\nFixed\nextra",4),
                               (["--check-layout"],f"{attempt}\nFixed",4)):
            with self.subTest(args=args,body=body):
                trial.write_text(body,encoding="ascii")
                if code==4 and body==f"{attempt}\nFixed":
                    result.write_text("previous",encoding="ascii")
                app = subprocess.run([self.subject/"Fixture.exe",*args],cwd=self.subject,
                                     stdin=subprocess.DEVNULL,timeout=15)
                self.assertEqual(app.returncode,code)
                self.assertFalse((self.subject/"layout.json").exists())
                self.assertFalse(list(self.subject.glob("frame*.png")))
        self.assertEqual(result.read_text(encoding="ascii"),"previous")

    def test_unknown_or_truncated_payload_stops_before_creating_a_subject(self):
        package, pdb = self.payload
        for contents in ((package[:-1],pdb),(package,b""),(package,pdb+b"x"),
                         (pdb,package),(bytes(len(package)),pdb),(package,bytes(len(pdb)))):
            with self.assertRaises(ValueError):
                guest.stage(self.subject,*contents)
            self.assertFalse(self.subject.exists())

    def test_header_conflicts_and_large_requests_rejected_before_reading(self):
        attempt = uuid4()
        content = guest.envelope(attempt,"Original",*self.payload)
        for key,value in (("Content-Length","0"),("Content-Type",guest.MIME),
                          ("Transfer-Encoding","chunked"),("Content-Encoding","gzip"),("oversize","999999")):
            headers = Message()
            headers["Content-Type"] = guest.MIME
            if key=="oversize":
                headers["Content-Length"] = value
            else:
                headers["Content-Length"] = str(len(content))
                headers[key] = value
            stream = BytesIO(content)
            with self.assertRaises(ValueError):
                guest.receive(attempt,"Original",headers,stream)
            self.assertEqual(stream.tell(),0)

    def test_legacy_empty_replay_and_bound_one_shot_delivery(self):
        ca = issue(self.root,"ca")
        issue(self.root,"guest",ca)
        caller,_ = issue(self.root,"controller",ca)
        pin = caller.fingerprint(algorithms.SHA256()).hex()
        session = self.enterContext(requests.Session())
        session.trust_env = False
        session.verify = str(self.root/"ca")
        session.cert = (str(self.root/"controller"),str(self.root/"controller.key"))
        for variant in (None,"Original","Fixed","Exit"):
            attempt = uuid4()
            binding = Binding(attempt,datetime.now(timezone.utc)+timedelta(minutes=1),pin,self.root,variant)
            calls = []
            def accept(folder,timeout,*,payload=None):
                calls.append(payload)
            with serve(binding,accept) as url:
                def post(body):
                    return session.post(url,data=body,headers={"Content-Type":guest.MIME},timeout=5,
                                        allow_redirects=False).status_code
                if variant is None:
                    self.assertEqual(post(b"x"),400)
                    body = b""
                else:
                    body = guest.envelope(attempt,variant,*self.payload)
                    other = "Original" if variant=="Exit" else "Exit"
                    for bad in (b"",body[:-1],body+b"x",guest.envelope(attempt,other,*self.payload),
                                guest.envelope(uuid4(),variant,*self.payload)):
                        self.assertEqual(post(bad),400)
                self.assertFalse(calls)
                self.assertEqual(post(body),204)
                self.assertEqual(post(body),409)
                self.assertEqual(calls,[self.payload if variant else None])

    def test_destination_is_never_reused_and_missing_or_replaced_files_are_rejected(self):
        guest.stage(self.subject,*self.payload)
        with self.assertRaises(FileExistsError):
            guest.stage(self.subject,*self.payload)
        for name in guest.FILES:
            file = self.subject/name
            original = file.read_bytes()
            file.unlink()
            with self.assertRaises(ValueError):
                guest.verify(self.subject)
            file.write_bytes(original[:-1]+bytes([original[-1]^1]))
            with self.assertRaises(ValueError):
                guest.verify(self.subject)
            file.write_bytes(original)
        (self.subject/"Program.cs").write_bytes(b"fake source")
        with self.assertRaises(ValueError):
            guest.verify(self.subject)

    def test_wrong_portable_pdb_rejected_by_codeview_identity(self):
        guest.stage(self.subject,*self.payload)
        file = self.subject/"Fixture.pdb"
        content = bytearray(file.read_bytes())
        header = content.index(b"#Pdb\0")
        offset = int.from_bytes(content[header-8:header-4],"little")
        content[offset] ^= 1
        file.write_bytes(content)
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            builder.inspect(self.subject)
        self.assertIn(b"Symbol identity mismatch",failure.exception.stderr)

    def test_real_save_exception_bound_to_attempt_release_location_and_only_permitted_fields(self):
        attempt = uuid4()
        headless(self.root,attempt,"Original",self.payload)
        info = json.loads((self.root/"steps.json").read_bytes())
        trace = info["exception"]
        self.assertEqual(trace,dict(attempt=str(attempt),type="InvalidOperationException",line=4,
            method="Original.Draft.Save",build=guest.FILES["Fixture.dll"],symbols=guest.SYMBOLS))
        for changes in (dict(attempt=str(uuid4())),dict(line=3),dict(line=4.0),dict(build="0"*64),
                        dict(symbols="0"*64),dict(method="Fixed.Draft.Save"),dict(message="private")):
            with self.assertRaises(ValueError):
                guest.validate_trace(dict(trace,**changes),attempt,"Original")
        for variant in ("Fixed","Exit"):
            with self.assertRaises(ValueError):
                guest.validate_trace(trace,attempt,variant)
        self.assertEqual(set(self.root.iterdir()),{self.root/"steps.json",self.root/"capture.mp4"})

    def test_fixed_does_not_report_an_exception(self):
        headless(self.root,uuid4(),"Fixed",self.payload)
        self.assertIsNone(json.loads((self.root/"steps.json").read_bytes())["exception"])

    def test_missing_foreign_or_unfinished_trace_cannot_identify_a_save(self):
        attempt = uuid4()
        prepare_subject(self.subject,attempt,"Original",self.payload)
        trace = dict(attempt=str(attempt),type="InvalidOperationException",method="Original.Draft.Save",
                     line=4,build=guest.FILES["Fixture.dll"],symbols=guest.SYMBOLS)
        expected = self.subject/(attempt.hex+".trace.json")
        with self.assertRaises(ValueError):
            guest.observation(self.subject,attempt,"Original")
        expected.write_text(json.dumps(trace),encoding="utf-8")
        self.assertEqual(guest.observation(self.subject,attempt,"Original"),trace)
        with self.assertRaises(ValueError):
            guest.observation(self.subject,uuid4(),"Original")
        for extra in (uuid4().hex+".trace.json",expected.name+".tmp"):
            path = self.subject/extra
            path.write_bytes(expected.read_bytes())
            with self.assertRaises(ValueError):
                guest.observation(self.subject,attempt,"Original")
            path.unlink()

    def test_invalid_evidence_or_recipe_sends_no_event_or_movie(self):
        attempt = uuid4()
        headless(self.root,attempt,"Original",self.payload)
        info = json.loads((self.root/"steps.json").read_bytes())
        clip = (self.root/"capture.mp4").read_bytes()
        env = dict(fixtureHash=guest.ARTIFACT,buildHash=guest.FILES["Fixture.dll"])
        sent = []
        def record(*args,**kwargs):
            sent.append((args,kwargs))
        for evidence,recipe in ((dict(info,exception=None),env),
                                (dict(info,exception=dict(info["exception"],symbols="0"*64)),env),
                                (info,dict(env,fixtureHash="1"*64)),(info,dict(env,buildHash="2"*64))):
            with self.assertRaises(ValueError):
                collect(record,evidence,clip,attempt,"Original",guest.FILES,recipe,record)
        self.assertEqual(sent,[])


if __name__=="__main__":
    unittest.main()
