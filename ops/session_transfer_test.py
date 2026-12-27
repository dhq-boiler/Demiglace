from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from session_transfer import checked_transfer


class TransferTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.digest=sha256(b"kit").hexdigest()
        self.archive=Path(tmp.name)/f"session-lab-{self.digest[:12]}.zip"
        self.probe=self.archive.with_name(self.archive.stem+"-probe.ps1")
        self.probe.write_bytes(b"probe")
        self.host=dict(Kit=self.digest[:12],KitSpace="sufficient",ReplaySpace="sufficient",Session=3,WindowsUser="TEST",StandardUser=True,LogonBinding="a"*64,
                       DesktopOwner=True,RegistrationAttempted=False,KitChecked=False,Ready=False,
                       HostCheck="prerequisites-observed",RootAddFile="allowed",BatchAllow="matched",BatchDeny="none")
        self.sent=[]

    def stage(self,host,grant=False,**changes):
        def inspect(name,pin,host_only):
            self.assertEqual(name,self.probe.name)
            self.assertEqual(pin,sha256(b"probe").hexdigest())
            if host_only:
                self.assertEqual(self.sent,[self.probe])
                return host
            self.assertEqual(self.sent,[self.probe,self.archive])
            return dict(host,KitChecked=True,Ready=True,Missing=[]) | changes
        return checked_transfer(self.archive,self.digest,sha256(b"probe").hexdigest(),
                                self.sent.append,inspect,temporary_batch=grant)

    def test_no_archive_required_to_stop_before_transfer(self):
        for change in (dict(KitSpace="archive-short"),dict(KitSpace="temp-short"),dict(KitSpace=None),
                       dict(KitSpace="unknown"),dict(StandardUser=False),dict(DesktopOwner=False),dict(Session=0),
                       dict(RootAddFile="unknown"),dict(RegistrationAttempted=True),dict(Kit="wrong"),
                       dict(BatchAllow="none"),dict(BatchDeny="matched"),dict(BatchDeny="unknown")):
            with self.subTest(change=change):
                self.sent.clear()
                with self.assertRaises(ValueError):
                    self.stage(self.host | change)
                self.assertEqual(self.sent,[self.probe])

    def test_replay_capacity_required_in_both_phases(self):
        self.archive.write_bytes(b"kit")
        for status in ("install-short","capture-short","evidence-short","unknown",None):
            with self.subTest(status=status):
                self.sent.clear()
                with self.assertRaises(ValueError):
                    self.stage(dict(self.host,ReplaySpace=status))
                self.assertEqual(self.sent,[self.probe])
                self.sent.clear()
                with self.assertRaises(ValueError):
                    self.stage(self.host,ReplaySpace=status)
                self.assertEqual(self.sent,[self.probe,self.archive])
        del self.host["ReplaySpace"]
        self.sent.clear()
        with self.assertRaises(ValueError):
            self.stage(self.host)
        self.assertEqual(self.sent,[self.probe])

    def test_unknown_policy_requires_separate_grant_workflow(self):
        host=dict(self.host,HostCheck="rights-unknown",BatchAllow="unknown-C0000022",BatchDeny="unknown-C0000022")
        with self.assertRaises(ValueError):
            self.stage(host)
        self.assertEqual(self.sent,[self.probe])
        self.sent.clear()
        with self.assertRaises(ValueError):
            self.stage(dict(host,BatchDeny="matched"),True)
        self.assertEqual(self.sent,[self.probe])
        self.sent.clear()
        self.archive.write_bytes(b"kit")
        self.assertTrue(self.stage(host,True)["KitChecked"])

    def test_recheck_same_session_and_kit(self):
        self.archive.write_bytes(b"kit")
        self.assertTrue(self.stage(self.host)["Ready"])
        for change in (dict(KitSpace="temp-short"),dict(Session=4),dict(WindowsUser="other"),dict(Missing=["tool"]),dict(KitChecked=False)):
            self.sent.clear()
            with self.assertRaises(ValueError):
                self.stage(self.host,**change)

    def test_same_name_and_session_number_cannot_mask_logon_change(self):
        self.archive.write_bytes(b"kit")
        for value in (None, "a"*63, "a"*64+" ", "z"*64, 1):
            with self.subTest(value=value):
                self.sent.clear()
                with self.assertRaises(ValueError):
                    self.stage(dict(self.host,LogonBinding=value))
                self.assertEqual(self.sent,[self.probe])
        self.sent.clear()
        with self.assertRaisesRegex(ValueError,"Host changed"):
            self.stage(self.host,LogonBinding="b"*64)
        self.assertEqual(self.sent,[self.probe,self.archive])

    def test_new_probe_and_previous_companion_can_coexist(self):
        old=self.probe
        self.probe=self.archive.with_name(self.archive.stem+"-probe-"+sha256(b"probe").hexdigest()[:12]+".ps1")
        self.probe.write_bytes(b"probe")
        old.write_bytes(b"previous")
        self.archive.write_bytes(b"kit")
        self.assertTrue(self.stage(self.host)["Ready"])
        self.assertEqual(old.read_bytes(),b"previous")
        self.sent.clear()
        self.probe.write_bytes(b"wrong")
        with self.assertRaises(ValueError):
            self.stage(self.host)
        self.assertEqual(self.sent,[])

    def test_mismatched_files_never_sent(self):
        self.archive.write_bytes(b"wrong")
        with self.assertRaises(ValueError):
            self.stage(self.host)
        self.assertEqual(self.sent,[self.probe])
        self.sent.clear()
        self.probe.write_bytes(b"wrong")
        with self.assertRaises(ValueError):
            self.stage(self.host)
        self.assertEqual(self.sent,[])


if __name__=="__main__":
    unittest.main()
