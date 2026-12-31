"""Exercise the archive contract with synthetic session metadata and an encoded test pattern."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from aws_session_test import FILES, SUBJECT, complete, completion_record, deliver, digest, publish_once, retain, verify


def fixture(root,trial=None):
    trial=trial or uuid4()
    movie=root/"capture.mp4"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","testsrc2=size=160x90:rate=10",
                    "-frames:v","10","-c:v","libx264","-pix_fmt","yuv420p",movie],check=True,timeout=15)
    agent=dict(attempt=str(trial),actions=["ResetFixture","SaveFixture"],exitCode=0,transport="named-pipe")
    raw=json.dumps(agent,indent=2).encode()
    (root/"agent.json").write_bytes(raw)
    info=dict(attempt=str(trial),agent=agent,variant="Original",exitCode=0,progressUpdates=5,desktopDpi=96,
              outcome="保存失敗  ·  Draft title is empty.",decoded=10,durationMs=1000,sha256=digest(movie),
              epoch="2026-12-27T00:00:00Z",firstFrameMs=200,invokeMs=100,observedMs=800,
              endMs=1000,distinctDuringSave=6,
              frameMs=list(range(0,1000,100)),hashes={name:digest(SUBJECT/name) for name in FILES},
              sessions=dict(controller=0,desktop=2,attempt=str(trial),receipt=sha256(raw).hexdigest().upper()))
    (root/"steps.json").write_text(json.dumps(info),encoding="utf8")
    return trial


class Evidence(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.trial=fixture(self.root)
        self.out=self.root/"archives"

    def test_repeat_never_replaces_verified_record(self):
        path, expected=retain(self.root,self.trial,self.out)
        with self.assertRaises(FileExistsError):
            retain(self.root,self.trial,self.out)
        self.assertEqual(list(self.out.iterdir()),[path])
        with self.assertRaises(ValueError):
            verify(path,uuid4(),expected)
        with self.assertRaises(ValueError):
            verify(path,self.trial,"0"*64)
        self.assertEqual(verify(path,self.trial,expected)["decoded"],10)

    def test_attached_bytes_are_checked_independently(self):
        for name in ("capture.mp4","agent.json"):
            with self.subTest(name=name):
                file=self.root/name
                raw=file.read_bytes()
                file.write_bytes(raw+b" ")
                with self.assertRaises(ValueError):
                    retain(self.root,self.trial,self.out)
                self.assertEqual(list(self.out.iterdir()),[])
                file.write_bytes(raw)

    def test_mismatched_session_timing_and_build_fail(self):
        steps=self.root/"steps.json"
        data=json.loads(steps.read_bytes())
        for patch in [dict(sessions=dict(data["sessions"],desktop=0)),
                      dict(sessions=dict(data["sessions"],controller=False)),
                      dict(sessions=dict(data["sessions"],attempt=str(uuid4()))),
                      dict(decoded=11),dict(durationMs=600),dict(hashes={}),dict(progressUpdates=2)]:
            with self.subTest(patch=patch):
                steps.write_text(json.dumps(dict(data,**patch)),encoding="utf8")
                with self.assertRaises(ValueError):
                    retain(self.root,self.trial,self.out)
                self.assertEqual(list(self.out.iterdir()),[])

    def test_contradictory_frame_timeline_is_not_publishable(self):
        steps=self.root/"steps.json"
        data=json.loads(steps.read_bytes())
        for field,value in [
            ("frameMs",[]),("frameMs",[0,200,100,300,400,500,600,700,800,900]),
            ("frameMs",[False]+data["frameMs"][1:]),("frameMs",list(range(0,700,100))),
            ("frameMs",data["frameMs"][:-1]+[1001]),("frameMs",list(range(1,1001,100))),
            ("invokeMs",0),("invokeMs",800),("observedMs",400),("observedMs",1100),
            ("endMs",1151),("progressUpdates",10),("progressUpdates",4.5),
            ("distinctDuringSave",3),("distinctDuringSave",8),("decoded",10.0),
            ("exitCode",False),("durationMs",1000.0),("firstFrameMs",-1),
            ("epoch","2026-12-27T00:00:00"),("desktopDpi",True)
        ]:
            with self.subTest(field=field,value=value), TemporaryDirectory() as folder:
                steps.write_text(json.dumps(dict(data,**{field:value})),encoding="utf8")
                with self.assertRaises(ValueError):
                    retain(self.root,self.trial,Path(folder))
                self.assertEqual(list(Path(folder).iterdir()),[])

    def test_false_is_not_a_successful_exit_even_with_matching_receipt(self):
        steps=self.root/"steps.json"
        data=json.loads(steps.read_bytes())
        data["agent"]["exitCode"]=False
        raw=json.dumps(data["agent"]).encode()
        (self.root/"agent.json").write_bytes(raw)
        data["sessions"]["receipt"]=sha256(raw).hexdigest().upper()
        steps.write_text(json.dumps(data),encoding="utf8")
        with self.assertRaises(ValueError):
            retain(self.root,self.trial,self.out)

    def test_equal_bounds_for_frame_coverage_are_accepted(self):
        steps=self.root/"steps.json"
        data=json.loads(steps.read_bytes())
        data.update(endMs=1150,observedMs=1000,distinctDuringSave=9,progressUpdates=9)
        steps.write_text(json.dumps(data),encoding="utf8")
        retain(self.root,self.trial,self.out)

    def test_conflicting_counts_never_reach_inbox_or_queue(self):
        from session_vault import read_evidence
        steps=self.root/"steps.json"
        data=json.loads(steps.read_bytes())
        movie=(self.root/"capture.mp4").read_bytes()
        inbox=self.root/"delivery"
        inbox.mkdir()
        archive=self.root/"evidence.zip"
        def pack():
            with ZipFile(archive,"w") as bundle:
                for name in ("steps.json","agent.json","capture.mp4"):
                    bundle.write(self.root/name,name)
            return digest(archive)
        self.assertEqual(read_evidence(archive,pack(),self.trial,data["hashes"]),(data,movie))
        steps.write_text(json.dumps(dict(data,progressUpdates=10)),encoding="utf8")
        checksum=pack()
        complete(archive,self.trial,checksum)
        with self.assertRaisesRegex(ValueError,"progress counts"):
            deliver(archive,self.trial,checksum,inbox)
        self.assertEqual(list(inbox.iterdir()),[])
        with self.assertRaisesRegex(ValueError,"progress counts"):
            read_evidence(archive,checksum,self.trial,data["hashes"])

    def test_only_expected_files(self):
        for entries in [("agent.json","steps.json"),("steps.json","agent.json","capture.mp4","extra")]:
            archive=self.root/"invalid.zip"
            with ZipFile(archive,"w") as bundle:
                for name in entries:
                    bundle.writestr(name,b"x")
            with self.assertRaisesRegex(ValueError,"Unexpected evidence"):
                verify(archive,self.trial,digest(archive))

    def test_disconnect_before_marker_resumes_without_replacing_archive(self):
        archive,checksum=retain(self.root,self.trial,self.out)
        complete(archive,self.trial,checksum)
        inbox=self.root/"private drop"
        inbox.mkdir()
        target=inbox/archive.name
        marker=target.with_suffix(".sha256")
        def disconnect(path,data):
            if path==marker:
                self.assertEqual(digest(target),checksum)
                raise ConnectionError()
            publish_once(path,data)
        with patch("aws_session_test.publish_once",side_effect=disconnect),self.assertRaises(ConnectionError):
            deliver(archive,self.trial,checksum,inbox)
        self.assertEqual(list(inbox.iterdir()),[target])
        original=target.stat().st_ino
        for _ in range(2):
            deliver(archive,self.trial,checksum,inbox)
            self.assertEqual(target.stat().st_ino,original)
            self.assertEqual(marker.read_bytes(),checksum.encode())
            self.assertEqual(digest(archive),checksum)
            self.assertEqual(set(inbox.iterdir()),{target,marker})

    def test_conflicts_never_replace_data_or_publish_a_marker(self):
        archive,checksum=retain(self.root,self.trial,self.out)
        complete(archive,self.trial,checksum)
        inbox=self.root/"inbox"
        inbox.mkdir()
        target=inbox/archive.name
        marker=target.with_suffix(".sha256")
        for filename in (target,marker):
            filename.write_bytes(b"unrelated")
            with self.assertRaisesRegex(ValueError,"Conflicting inbox"):
                deliver(archive,self.trial,checksum,inbox)
            self.assertEqual(list(inbox.iterdir()),[filename])
            self.assertEqual(filename.read_bytes(),b"unrelated")
            filename.unlink()
        with self.assertRaises(ValueError):
            deliver(archive,self.trial,"0"*64,inbox)
        self.assertEqual(list(inbox.iterdir()),[])

    def test_unconfirmed_archive_can_be_verified_but_cannot_be_sent(self):
        archive,checksum=retain(self.root,self.trial,self.out)
        inbox=self.root/"inbox"
        inbox.mkdir()
        self.assertEqual(verify(archive,self.trial,checksum)["attempt"],str(self.trial))
        with self.assertRaisesRegex(ValueError,"Missing replay completion record"):
            deliver(archive,self.trial,checksum,inbox)
        self.assertEqual(list(self.out.iterdir()),[archive])
        self.assertEqual(list(inbox.iterdir()),[])

    def test_completion_record_is_bound_to_both_attempt_and_archive(self):
        archive,checksum=retain(self.root,self.trial,self.out)
        inbox=self.root/"inbox"
        inbox.mkdir()
        marker,receipt=completion_record(archive,self.trial,checksum)
        with self.assertRaisesRegex(ValueError,"archive mismatch"):
            complete(archive,self.trial,"0"*64)
        self.assertFalse(marker.exists())
        _,another_attempt=completion_record(archive,uuid4(),checksum)
        _,another_digest=completion_record(archive,self.trial,"0"*64)
        for incorrect in (another_attempt,another_digest,receipt+b"\n"):
            with self.subTest(receipt=incorrect):
                marker.write_bytes(incorrect)
                with self.assertRaisesRegex(ValueError,"Conflicting completion record"):
                    deliver(archive,self.trial,checksum,inbox)
                with self.assertRaisesRegex(ValueError,"Conflicting completion record"):
                    complete(archive,self.trial,checksum)
                self.assertEqual(marker.read_bytes(),incorrect)
                self.assertEqual(list(inbox.iterdir()),[])
        marker.unlink()
        complete(archive,self.trial,checksum)
        original=marker.stat().st_ino
        complete(archive,self.trial,checksum)
        self.assertEqual(marker.stat().st_ino,original)
        deliver(archive,self.trial,checksum,inbox)
        self.assertEqual(marker.read_bytes(),receipt)
        self.assertEqual(digest(inbox/archive.name),checksum)


def packaged(staging, env, shell):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        trial=fixture(root)
        archive,expected=retain(root,trial,root/"Demiglace/session-evidence")
        def run(checksum,*extra):
            return subprocess.run([shell,"-NoProfile","-NonInteractive","-File",
                staging/"ops/aws_session_portable.ps1","-VerifyTrial",str(trial),
                "-EvidenceSha256",checksum,*extra],env=dict(env,LOCALAPPDATA=str(root)),
                cwd=root,timeout=100,capture_output=True)
        result=run(expected.upper())
        if result.returncode or b"PASS evidence consistency" not in result.stdout or b"Ready" in result.stdout:
            raise RuntimeError(result.stderr)
        bad=run("0"*64)
        if not bad.returncode or b"Evidence archive mismatch" not in bad.stderr:
            raise RuntimeError("Wrong archive digest was not rejected")
        print("PASS bundled offline receipt and movie check with synthetic metadata")
        inbox=root/"local inbox"
        inbox.mkdir()
        pending=run(expected.upper(),"-Inbox",inbox)
        if not pending.returncode or b"Missing replay completion record" not in pending.stderr or list(inbox.iterdir()):
            raise RuntimeError("Unconfirmed archive was not rejected for delivery")
        completed=subprocess.run([staging/"python/python.exe","-B","-X","utf8",
            staging/"ops/aws_session_test.py","--complete",str(trial),expected],
            env=dict(env,LOCALAPPDATA=str(root)),cwd=root,timeout=20,capture_output=True)
        if completed.returncode or b"PASS Session 0 replay" not in completed.stdout:
            raise RuntimeError(completed.stderr)
        assert archive.with_suffix(".ready").read_bytes()==f"{trial}\n{expected}\n".encode("ascii")
        result=run(expected.upper(),"-Inbox",inbox)
        if result.returncode or b"PASS delivered session evidence" not in result.stdout:
            raise RuntimeError(result.stderr)
        assert digest(inbox/(trial.hex+".zip"))==expected
        assert (inbox/(trial.hex+".sha256")).read_bytes()==expected.encode()
        print("PASS bundled delivery to a separate local inbox without registration")


if __name__=="__main__":
    main()
