"""Local rehearsal tests. Synthetic evidence is ineligible for live acceptance or billing."""
import json
import os
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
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

    def test_g2_incoming_receipt_must_match_the_movie_before_and_after_removal(self):
        archive = shutil.copytree(self.archive, self.scratch / "archive")
        path = archive / "evidence.json"
        original = json.loads(path.read_bytes())
        for decode in (False, True):
            for key in ("covered", "before", "observed", "invoked", "end"):
                receipt = json.loads(azure_wpf.encode(original))
                if key == "invoked":
                    receipt["movie"]["stepMs"] = receipt["steps"]["invoked"] = receipt["steps"]["before"]
                else:
                    receipt["steps"][key] += 1
                    if key == "end":
                        receipt["movie"]["durationMs"] = receipt["steps"]["end"]
                raw = azure_wpf.encode(receipt)
                path.write_bytes(raw)
                with self.subTest(step=key, decode=decode), self.assertRaises(ValueError):
                    azure_wpf.read_archive(archive, self.binding, sha256(raw).hexdigest(), decode=decode)

    def test_g2_an_incoming_digest_does_not_authorize_a_different_receipt_format(self):
        archive = shutil.copytree(self.archive, self.scratch / "archive")
        path = archive / "evidence.json"
        original = json.loads(path.read_bytes())
        steps, movie = original["steps"], original["movie"]
        for changes in (dict(steps=dict(steps, before=float(steps["before"]))),
                        dict(steps=dict(steps, extra=1)), dict(steps={"invoked":steps["invoked"], "end":steps["end"]}),
                        dict(movie=dict(movie, frames=8.0)), dict(movie=dict(movie, extra=1)), dict(extra=1)):
            raw = azure_wpf.encode(dict(original, **changes))
            path.write_bytes(raw)
            with self.subTest(field=next(iter(changes))), self.assertRaises(ValueError):
                azure_wpf.read_archive(archive, self.binding, sha256(raw).hexdigest(), decode=False)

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


@unittest.skipUnless(os.name == "nt", "The synthetic WPF fixture requires Windows")
class AzureBundledWpfTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(cls.enterClassContext(TemporaryDirectory(prefix="azure-wpf-bundled-")))
        cls.out, cls.kit = azure_wpf.build(cls.root / "build", self_contained=True)

    def test_g1_bundled_release_identifies_runtime_and_portable_symbols(self):
        self.assertEqual(azure_wpf.identify(self.out), self.kit)
        self.assertEqual(set(self.kit), {"Artifact", "Symbols", "Recipe"})
        self.assertEqual(self.kit["Symbols"], sha256((self.out / "Guest.pdb").read_bytes()).hexdigest())
        options = json.loads((self.out / "Guest.runtimeconfig.json").read_bytes())["runtimeOptions"]
        self.assertEqual(options["includedFrameworks"], [
            dict(name="Microsoft.NETCore.App", version="10.0.16"),
            dict(name="Microsoft.WindowsDesktop.App", version="10.0.16"),
        ])

    def test_g1_rejects_missing_extra_and_changed_runtime_files(self):
        runtime = self.out / "hostfxr.dll"
        data = runtime.read_bytes()
        runtime.unlink()
        try:
            with self.assertRaisesRegex(ValueError, "Unexpected guest files"):
                azure_wpf.identify(self.out)
            runtime.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            with self.assertRaisesRegex(ValueError, "runtime content mismatch"):
                azure_wpf.identify(self.out)
        finally:
            runtime.write_bytes(data)
        extra = self.out / "extra.dll"
        extra.write_bytes(data)
        try:
            with self.assertRaisesRegex(ValueError, "Unexpected guest files"):
                azure_wpf.identify(self.out)
        finally:
            extra.unlink()

    def test_g1_bundled_release_rejects_another_runtime_version(self):
        config = self.out / "Guest.runtimeconfig.json"
        data = config.read_bytes()
        value = json.loads(data)
        value["runtimeOptions"]["includedFrameworks"][1]["version"] = "10.0.0"
        try:
            config.write_bytes(azure_wpf.encode(value))
            with self.assertRaisesRegex(ValueError, "Unexpected bundled desktop framework"):
                azure_wpf.identify(self.out)
        finally:
            config.write_bytes(data)

    def test_g1_rejects_bundled_release_stripped_to_legacy_files(self):
        with TemporaryDirectory(dir=self.root) as stripped:
            for name in azure_wpf.FILES:
                shutil.copyfile(self.out / name, Path(stripped) / name)
            with self.assertRaisesRegex(ValueError, "Missing bundled desktop runtime"):
                azure_wpf.identify(Path(stripped))

    def test_g1_bundled_apphost_has_no_shared_runtime_fallback(self):
        runtime = self.out / "hostfxr.dll"
        data = runtime.read_bytes()
        dotnet = Path(shutil.which("dotnet"))
        runtime.unlink()
        try:
            env = dict(os.environ, DOTNET_ROOT=str(dotnet.parent), DOTNET_ROOT_X64=str(dotnet.parent),
                       DOTNET_DISABLE_GUI_ERRORS="1")
            proc = subprocess.run([self.out / "Guest.exe", uuid4().hex], cwd=self.root, env=env,
                                  capture_output=True, timeout=15)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(b"search options: [ app_local ]", proc.stderr)
        finally:
            runtime.write_bytes(data)

    def test_g2_bundled_guest_records_and_replays_after_release_and_work_removal(self):
        binding = dict(provider="azure", attempt=str(uuid4()), run=str(uuid4()), kit=self.kit)
        archive = self.root / "bundled-archive"
        path_without_dotnet = os.pathsep.join(
            folder for folder in os.environ["PATH"].split(os.pathsep)
            if not shutil.which("dotnet", path=folder))
        with TemporaryDirectory(dir=self.root) as guest:
            guest = Path(guest)
            release = shutil.copytree(self.out, guest / "release")
            work = guest / "work"
            with patch.dict(os.environ, PATH=path_without_dotnet, DOTNET_ROOT=str(guest / "missing"),
                            AZURE_CLIENT_SECRET="synthetic-canary", CORECLR_ENABLE_PROFILING="0"), \
                 patch.object(subprocess, "run", wraps=subprocess.run) as started:
                self.assertIsNone(shutil.which("dotnet"))
                pin = azure_wpf.protect(release, work, archive, binding)
            launch, = [call for call in started.call_args_list if call.args[0][0] == release/"Guest.exe"]
            self.assertEqual(launch.kwargs["cwd"], work)
            env = {key.upper() for key in launch.kwargs["env"]}
            self.assertTrue({"PROGRAMDATA", "SYSTEMROOT"} <= env)
            self.assertFalse(env & {"PATH", "DOTNET_ROOT", "AZURE_CLIENT_SECRET", "CORECLR_ENABLE_PROFILING"})
            self.assertTrue((work / "progress.bin").read_bytes().endswith(b"SVF"))
        self.assertFalse(release.exists())
        self.assertFalse(work.exists())
        receipt = azure_wpf.read_archive(archive, binding, pin, decode=True)
        self.assertIs(receipt["simulationOnly"], True)
        self.assertEqual(receipt["binding"], binding)
        self.assertEqual(receipt["fault"], dict(method="SaveDraft", exception="InvalidOperationException", count=1))
        self.assertEqual(receipt["movie"]["frames"], 8)


if __name__ == "__main__":
    unittest.main()
