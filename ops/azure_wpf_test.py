"""G2/G4 local rehearsal tests. Synthetic evidence is ineligible for live acceptance or billing."""
import json
import os
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

import azure_wpf


@unittest.skipUnless(os.name == "nt", "The synthetic WPF fixture requires Windows")
class AzureWpfTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(TemporaryDirectory(prefix="azure-wpf-test-")))
        cls.out, kit = azure_wpf.build(root / "build")
        cls.binding = dict(provider="azure", attempt=str(uuid4()), run=str(uuid4()), kit=kit)
        cls.archive = root / "archive"
        with TemporaryDirectory(dir=root) as guest:
            cls.work = Path(guest) / "work"
            cls.pin = azure_wpf.protect(cls.out, cls.work, cls.archive, cls.binding)
            cls.guest_files = {path.name: path.read_bytes() for path in cls.work.iterdir()}

    def setUp(self):
        self.scratch = Path(self.enterContext(TemporaryDirectory(prefix="azure-wpf-case-")))

    def guest_copy(self):
        work = self.scratch / "guest"
        work.mkdir()
        for name, data in self.guest_files.items():
            (work / name).write_bytes(data)
        return work

    def test_g2_guest_progress_rejects_another_attempt(self):
        work = self.guest_copy()
        with self.assertRaisesRegex(ValueError, "Different trial"):
            azure_wpf.extract(work, str(uuid4()))

    def test_g2_guest_progress_rejects_stopping_before_exception_verification(self):
        work = self.guest_copy()
        progress = work / "progress.bin"
        complete = progress.read_bytes()
        self.assertTrue(complete.endswith(b"SVF"))
        progress.write_bytes(complete[:-2])
        with self.assertRaisesRegex(ValueError, "missing SaveDraft exception"):
            azure_wpf.extract(work, self.binding["attempt"])

    def test_g2_guest_rejects_timing_inconsistent_with_video(self):
        work = self.guest_copy()
        timing = work / "steps.json"
        steps = json.loads(timing.read_bytes())
        steps["observed"] += 1
        timing.write_bytes(azure_wpf.encode(steps))
        with self.assertRaisesRegex(ValueError, "Invalid synthetic WPF movie"):
            azure_wpf.extract(work, self.binding["attempt"])

    def test_g2_guest_rejects_mismatched_symbol_identity(self):
        out = shutil.copytree(self.out, self.scratch / "out")
        pdb = out / "Guest.pdb"
        data = pdb.read_bytes()
        stream = data.index(b"#Pdb\0")
        offset = int.from_bytes(data[stream - 8:stream - 4], "little")
        changed = bytearray(data)
        changed[offset] ^= 1
        pdb.write_bytes(changed)
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            azure_wpf.identify(out)
        self.assertIn(b"Symbol identity mismatch", raised.exception.stderr)

    def test_g4_archive_rejects_different_release_or_symbol_digest(self):
        for field in ("Artifact", "Symbols"):
            kit = self.binding["kit"]
            changed = dict(kit, **{field: ("1" if kit[field][0] == "0" else "0") + kit[field][1:]})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Different trial or release"):
                azure_wpf.read_archive(self.archive, dict(self.binding, kit=changed), self.pin, decode=False)

    def test_g4_archive_rejects_corrupt_or_missing_video(self):
        archive = shutil.copytree(self.archive, self.scratch / "archive")
        movie = archive / "capture.mp4"
        data = bytearray(movie.read_bytes())
        data[-1] ^= 1
        movie.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "Changed recording"):
            azure_wpf.read_archive(archive, self.binding, self.pin, decode=False)
        movie.unlink()
        with self.assertRaises(FileNotFoundError):
            azure_wpf.read_archive(archive, self.binding, self.pin, decode=False)

    def test_g4_archive_rejects_a_receipt_from_another_attempt(self):
        archive = shutil.copytree(self.archive, self.scratch / "archive")
        path = archive / "evidence.json"
        receipt = json.loads(path.read_bytes())
        alternate = dict(self.binding, attempt=str(uuid4()), run=str(uuid4()))
        receipt["binding"] = alternate
        data = azure_wpf.encode(receipt)
        path.write_bytes(data)
        alternate_pin = sha256(data).hexdigest()
        azure_wpf.read_archive(archive, alternate, alternate_pin, decode=False)
        with self.assertRaisesRegex(ValueError, "Changed recording receipt"):
            azure_wpf.read_archive(archive, self.binding, self.pin, decode=False)
        with self.assertRaisesRegex(ValueError, "Different trial or release"):
            azure_wpf.read_archive(archive, self.binding, alternate_pin, decode=False)

    def test_g4_archive_outputs_refuse_overwrite(self):
        archive = shutil.copytree(self.archive, self.scratch / "archive")
        for path in sorted(archive.iterdir()):
            with self.subTest(output=path.name), self.assertRaises(FileExistsError):
                azure_wpf.write_once(path, b"replacement")
        azure_wpf.read_archive(archive, self.binding, self.pin, decode=False)

    def test_g4_archive_decodes_with_ffmpeg_after_guest_workspace_removal(self):
        self.assertFalse(self.work.exists())
        receipt = azure_wpf.read_archive(self.archive, self.binding, self.pin, decode=True)
        self.assertIs(receipt["simulationOnly"], True)
        self.assertEqual(receipt["binding"], self.binding)
        self.assertEqual(receipt["fault"], dict(method="SaveDraft", exception="InvalidOperationException", count=1))
        self.assertEqual(receipt["movie"]["frames"], 8)


if __name__ == "__main__":
    unittest.main()
