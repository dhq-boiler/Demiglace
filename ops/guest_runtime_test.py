"""Black-box checks of a local binary-only guest. No cloud, desktop or registration."""
from hashlib import sha256
import json
import mmap
import os
from pathlib import Path
import shutil
import subprocess
import time
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID, uuid4

import psutil

import guest_fixture as guest
import guest_fixture_build
import guest_runtime as runtime


class BinaryGuest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = TemporaryDirectory(dir="artifacts")
        cls.addClassCleanup(work.cleanup)
        cls.root = Path(work.name)
        cls.release = cls.root/"配布候補"
        guest_fixture_build.build(cls.root/"fixture")
        cls.pins = runtime.build(cls.release, cls.root/"fixture")

    def setUp(self):
        trial = TemporaryDirectory(dir=self.root)
        self.addCleanup(trial.cleanup)
        self.temp = Path(trial.name)
        self.folder = shutil.copytree(self.release, self.temp/"試行 1")
        self.attempt = uuid4()

    def refused(self, code, *args):
        scratch = self.temp/"empty"
        scratch.mkdir(exist_ok=True)
        system = os.environ["SystemRoot"]
        env = dict(SystemRoot=system, PATH=str(Path(system)/"System32"),
                   TMP=str(scratch.absolute()), TEMP=str(scratch.absolute()))
        proc = subprocess.run([self.folder.absolute()/runtime.EXE, *args], cwd=self.folder,
                              env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=45)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b"")
        self.assertEqual(proc.stderr.strip(), b"guest:"+code.encode())
        self.assertEqual(list(scratch.iterdir()), [])

    def test_invalid_attempt_or_commands_never_launch_the_fixture(self):
        self.refused("attempt", str(UUID(int=0)), "Original")
        self.refused("attempt", "../sample", "Original")
        self.refused("variant", str(self.attempt), "Exit")
        self.refused("arguments", str(self.attempt), "Fixed", "--check-layout")

    def test_controller_rejects_extra_files_and_unapproved_launcher(self):
        extra = self.folder/"unknown.dll"
        extra.write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "contents"):
            runtime.execute(self.folder, self.pins, self.attempt, "Original")
        extra.unlink()
        (self.folder/runtime.EXE).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Unapproved"):
            runtime.execute(self.folder, self.pins, self.attempt, "Original")

    def test_native_integrity_includes_both_runtime_and_pdb(self):
        image = self.folder/runtime.DATA
        with image.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as binary:
            pdb = (self.root/"fixture/Fixture.pdb").read_bytes()
            self.assertEqual(sha256(pdb).hexdigest(), guest.SYMBOLS)
            offset_pdb = binary.find(pdb)
            self.assertGreater(offset_pdb, 0)
            self.assertEqual(binary.rfind(pdb), offset_pdb)
        for offset in (0, offset_pdb, image.stat().st_size-1):
            with image.open("r+b") as handle:
                handle.seek(offset)
                first = handle.read(1)
                handle.seek(offset)
                handle.write(bytes([first[0]^1]))
            self.refused("digest", str(self.attempt), "Original")
            with image.open("r+b") as handle:
                handle.seek(offset)
                handle.write(first)
        self.assertEqual(runtime.inventory(self.folder), self.pins)
        with image.open("ab") as handle:
            handle.write(b"\0")
        self.refused("size", str(self.attempt), "Fixed")
        image.write_bytes(b"truncated")
        self.refused("size", str(self.attempt), "Original")

    def test_only_the_two_binary_files_are_needed_and_unchanged(self):
        self.assertEqual(set(self.pins), {"Demiglace-Guest.exe","runtime.bin"})
        self.assertEqual(self.pins[runtime.DATA], runtime.IMAGE_SHA256)
        for variant in ("Original","Fixed"):
            attempt = uuid4()
            path = self.temp/variant
            with TemporaryDirectory(dir=self.temp) as tmp:
                target = shutil.copytree(self.folder, Path(tmp)/"guest")
                reply = runtime.execute(target, self.pins, attempt, variant)
                self.assertEqual(runtime.inventory(target), self.pins)
            self.assertFalse(target.exists())
            info = runtime.receive(reply, attempt, variant, path)
            self.assertEqual(info["mode"], "offscreen")
            self.assertEqual(info["attempt"], str(attempt))
            self.assertEqual(info["variant"], variant)
            if variant == "Original":
                self.assertEqual(info["exception"]["line"], 4)
                self.assertEqual(info["exception"]["method"], "Original.Draft.Save")
            else:
                self.assertIsNone(info["exception"])
            self.assertEqual(set(os.listdir(path)), {"capture.mp4","steps.json"})
            self.assertEqual(json.loads((path/"steps.json").read_bytes()), info)
            self.assertEqual(sha256((path/"capture.mp4").read_bytes()).hexdigest(), info["sha256"])

    def test_controller_stop_waits_for_child_before_temp_cleanup(self):
        before = set(self.temp.iterdir())

        def started():
            return any(self.temp.glob("guest trial */dg-guest-*/subject/frame00.png"))

        with self.assertRaises(InterruptedError):
            runtime.execute(self.folder, self.pins, self.attempt, "Original", cancelled=started)
        self.assertEqual(set(self.temp.iterdir()), before)

    def test_interruption_stops_the_private_dotnet_and_preserves_other_directories(self):
        sentinel = self.temp/"unrelated"
        sentinel.write_bytes(b"keep")
        with TemporaryDirectory(dir=self.temp) as scratch:
            base = Path(scratch).resolve()
            system = os.environ["SystemRoot"]
            env = dict(SystemRoot=system, PATH=str(Path(system)/"System32"), TMP=str(base), TEMP=str(base),
                       DOTNET_ROOT="missing", DOTNET_STARTUP_HOOKS="missing", DOTNET_ROLL_FORWARD="Disable")
            with subprocess.Popen([self.folder.absolute()/runtime.EXE, str(self.attempt), "Original"],
                                  env=env, cwd=self.folder, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    launcher = psutil.Process(proc.pid)
                    deadline = time.monotonic()+35
                    while proc.poll() is None and time.monotonic() < deadline:
                        children = launcher.children()
                        if children and list(base.glob("dg-guest-*/subject/frame00.png")):
                            break
                        time.sleep(0.025)
                    else:
                        self.fail("No WPF frame from private runtime")
                    child, = children
                    exe = Path(child.exe()).resolve()
                    self.assertTrue(exe.is_relative_to(base))
                    self.assertEqual(exe.parts[-2:], ("dotnet","dotnet.exe"))
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    output, _ = proc.communicate(timeout=10)
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(output, b"")
                self.assertFalse(psutil.wait_procs(children, timeout=8)[1])
        self.assertFalse(base.exists())
        self.assertEqual(sentinel.read_bytes(), b"keep")

    def test_foreign_or_damaged_evidence_never_publishes_a_movie(self):
        reply = runtime.execute(self.folder, self.pins, self.attempt, "Original")
        path = self.temp/"result"

        def sealed(body):
            return body + sha256(body).digest()

        for attempt, variant, value in (
            (uuid4(), "Original", reply), (self.attempt, "Fixed", reply),
            (self.attempt, "Original", reply[:-1]),
            (self.attempt, "Original", sealed(reply[:-32]+b"x")),
            (self.attempt, "Original", sealed(reply[:-33])),
            (self.attempt, "Original", sealed(b"\xff"*4+reply[4:-32])),
            (self.attempt, "Original", sealed(reply[:-32].replace(b"Original.Draft.Save",b"Original.Draft.Load"))),
        ):
            with self.assertRaises(ValueError):
                runtime.receive(value, attempt, variant, path)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
