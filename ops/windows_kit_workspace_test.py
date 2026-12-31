"""Real Windows process death, inherited leases and unrelated directory protection."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import windows_kit_workspace as kit


class Workspaces(unittest.TestCase):
    def setUp(self):
        profile = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=profile))
        self.base = kit.trial_base()

    def abandoned(self):
        with subprocess.Popen([sys.executable,"-c", """
from windows_kit_workspace import workspace
import time
with workspace() as (root,lock):
    (root/'capture.mp4').write_bytes(b'synthetic')
    print(root.name,flush=True)
    time.sleep(60)
"""],cwd=Path(__file__).parent,stdout=subprocess.PIPE, text=True) as child:
            name = child.stdout.readline().strip()
            child.kill()
            child.wait(timeout=10)
        self.assertRegex(name, r"^[0-9a-f]{32}$")
        return self.base/name

    def test_recover_dead_runner_only(self):
        old = self.abandoned()
        other = self.base/("e"*32)
        other.mkdir()
        with kit.workspace() as (active,_):
            self.assertEqual(kit.recover(),1)
            self.assertTrue(active.exists())
            self.assertFalse(old.exists())
            self.assertTrue(other.exists())
        self.assertEqual(kit.recover(),0)
        self.assertEqual(list(self.base.iterdir()),[other])

    def test_child_outlives_runner(self):
        # The child waits for our input independently of the parent's lifetime.
        program = """
from windows_kit_workspace import workspace,run_child
import sys
with workspace() as (root,lock):
    run_child(lock,[sys.executable,'-c',"import sys;print('ready',flush=True);sys.stdin.readline();print('done',flush=True)"],timeout=30)
"""
        with subprocess.Popen([sys.executable,"-c",program],cwd=Path(__file__).parent,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as parent:
            self.assertEqual(parent.stdout.readline().strip(),"ready")
            parent.kill()
            parent.wait(timeout=10)
            self.assertEqual(kit.recover(),0)
            self.assertEqual(len(list(self.base.glob("*.lease"))),1)
            parent.stdin.write("stop\n")
            parent.stdin.flush()
            self.assertEqual(parent.stdout.readline().strip(),"done")
            self.assertEqual(parent.stdout.read(),"")
        self.assertEqual(kit.recover(),1)
        self.assertFalse(list(self.base.iterdir()))

    def test_replaced_folder_and_invalid_marker_are_preserved(self):
        replaced = self.abandoned()
        replaced.rename(self.base/"original")
        replaced.mkdir()
        file = replaced/"keep.txt"
        file.write_text("untouched")
        corrupted = self.abandoned()
        corrupted.with_suffix(".lease").write_bytes(b"invalid")
        self.assertEqual(kit.recover(),0)
        self.assertEqual(file.read_text(),"untouched")
        self.assertTrue((corrupted/"capture.mp4").exists())

    def test_junction_is_preserved_without_following_it(self):
        root = self.abandoned()
        outside = self.base/"private"
        outside.mkdir()
        (outside/"keep.txt").write_text("private")
        import _winapi
        _winapi.CreateJunction(str(outside),str(root/"link"))
        try:
            self.assertEqual(kit.recover(),0)
            self.assertTrue((root/"capture.mp4").exists())
            self.assertTrue((outside/"keep.txt").exists())
        finally:
            (root/"link").rmdir()
        self.assertEqual(kit.recover(),1)

    def test_crash_after_removal_leaves_only_the_verified_marker_reclaimable(self):
        root = self.abandoned()
        (root/"capture.mp4").unlink()
        root.rmdir()
        other = self.base/("a"*32+".lease")
        other.write_bytes(b"not a trial")
        self.assertEqual(kit.recover(),1)
        self.assertEqual(kit.recover(),0)
        self.assertEqual(list(self.base.iterdir()), [other])

    def test_error_cleans_folder(self):
        with self.assertRaises(RuntimeError):
            with kit.workspace() as (root, lock):
                kit.run_child(lock,[sys.executable,"-c","pass"],timeout=10)
                raise RuntimeError()
        self.assertFalse(list(self.base.iterdir()))


if __name__=="__main__":
    unittest.main()
