"""Fully installed layout runner against a disposable loopback project. No desktop capture."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import guest_runtime as runtime
import guest_vault as vault
from windows_kit_bootstrap_test import install, portable_environment


class PortablePreparation(unittest.TestCase):
    def setUp(self):
        self.profile = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=self.profile))
        self.client = Mock(server="https://127.0.0.1:5188")
        self.state = dict(device=str(uuid4()), server=self.client.server)

    def test_nonlocal_or_unpaired_destination_stops_before_recovery_or_contact(self):
        for target in ("https://test.invalid", "https://127.0.0.1:5199"):
            self.client.server = target
            with self.assertRaises(vault.kit.KitPreflightError):
                vault.run_portable(self.client, self.state, 0)
        self.assertFalse(self.client.mock_calls)
        self.assertFalse(list(Path(self.profile).iterdir()))

    def test_recovery_stops_before_preparing_another_batch(self):
        with patch.object(vault.kit, "reconcile", return_value=True) as reconcile, \
                patch.object(vault, "prepare_portable") as prepare:
            vault.run_portable(self.client, self.state, 0)
        reconcile.assert_called_once_with(self.client, self.state)
        prepare.assert_not_called()

    def test_insufficient_space_never_registers_or_claims_a_trial(self):
        with patch.object(vault.kit, "available_bytes", return_value=0), \
                self.assertRaisesRegex(vault.kit.KitPreflightError, "空き容量"):
            vault.run_portable(self.client, self.state, 0)
        self.assertFalse(self.client.mock_calls)
        self.assertFalse(list(vault.kit.trial_base().iterdir()))

    def test_missing_fixture_never_falls_back_to_developer_tools(self):
        with patch.object(vault.kit, "DIAGNOSTICS", Path(self.profile)/"missing"), \
                patch.object(runtime, "build") as build, \
                patch.object(vault.kit, "available_bytes", return_value=10**10), \
                self.assertRaisesRegex(vault.kit.KitPreflightError, "検体"):
            vault.run_portable(self.client, self.state, 0)
        build.assert_not_called()
        self.assertFalse(self.client.mock_calls)
        self.assertFalse(list(vault.kit.trial_base().iterdir()))

    def test_invalid_encoder_is_not_replaced_from_path(self):
        folder = Path(self.profile)
        (folder/"ffmpeg.exe").write_bytes(b"changed")
        with patch.object(runtime.shutil, "which") as lookup, self.assertRaises(ValueError):
            runtime.controller_media(folder)
        lookup.assert_not_called()


def exercise_portable(compose, folder, server, cert, api, project, reader):
    issue = api(project+"/issues", "POST", dict(fields=dict(title="Portable layout")))["id"]
    base = project+"/issues/"+issue+"/recipes"
    saved = []

    with TemporaryDirectory(dir=folder) as tmp:
        root = Path(tmp)
        (folder/"Start-Demiglace.zip").rename(root/"Start-Demiglace.zip")
        state, _ = install(server, cert, api, project, root)
        profile = root/"empty local data"
        target = profile/"Demiglace/WindowsKit"
        env = portable_environment(profile)
        for command in ("docker.exe", "cargo.exe", "python.exe", "dotnet.exe", *runtime.MEDIA):
            assert not shutil.which(command, path=env["PATH"]), command
        assert not list(target.rglob(runtime.DATA)) and not (target/"ops/guest_fixture_build.py").exists()
        identity = (target/"device.bin").read_bytes()

        def launch(*args, refusal=None):
            result = subprocess.run([target/"Run.exe", *args], cwd=root, env=env, input=b"",
                                    capture_output=True, timeout=150)
            if refusal:
                assert result.returncode and refusal.encode() in result.stderr+result.stdout, result
            else:
                assert result.returncode == 0, result
            assert not list((profile/"Demiglace/Trials").iterdir())
            assert not list((profile/"Demiglace").glob("pending-*.bin"))
            assert (target/"device.bin").read_bytes() == identity
            return result.stdout.decode("utf-8")

        def reserve(variant):
            generation = api(base)["generation"]
            recipe = api(base+"/fixture?kit=1&variant="+variant)
            api(base+"/draft", "PUT", dict(generation=generation, recipe=recipe))
            published = api(base+"/publish", "POST", dict(generation=generation+1))
            queue = base+f"/{published['version']}/queue"
            batch = api(queue, "POST", dict(count=1, requestId=str(uuid4()), digest=published["digest"],
                                           deviceId=state["device"]))
            return queue, batch

        assert "予約なし" in launch("--layout-once")
        print("PASS installed kit registers a signed layout probe without developer tools or a queued trial")
        for variant in ("OriginalLayout", "FixedLayout"):
            queue, batch = reserve(variant)
            if variant == "OriginalLayout":
                launch("--layout-once", "external", refusal="起動オプション")
                for path in (target/"artifacts"/runtime.EXE, target/"ops/guest_vault.py"):
                    original = path.read_bytes()
                    try:
                        path.write_bytes(bytes([original[0]^1])+original[1:])
                        launch("--layout-once", refusal="配布版と一致しません")
                    finally:
                        path.write_bytes(original)
                    assert api(queue)["batch"] == batch
                print("PASS modified launcher or controller and extra arguments rejected before claim")

            output = launch("--layout" if variant == "OriginalLayout" else "--layout-once")
            current = api(queue)
            assert current["batch"]["state"] == "completed" and current["batch"]["id"] == batch["id"]
            run, = current["batch"]["runs"]
            movie, = current["movies"]
            assert run["id"] == movie["id"] and run["deviceId"] == state["device"]
            assert run["cleanup"] == "released" and run["collection"] == "collected"
            assert movie["available"] and movie["offscreen"] and 0 <= movie["stepMs"] < movie["durationMs"]
            if variant == "OriginalLayout":
                assert run["verdict"] == "reproduced" and run["trace"]["line"] == 4
            else:
                assert run["verdict"] == "notReproduced" and run.get("trace") is None
            assert f"{run['id']} completed {run['verdict']}" in output
            url = f"{queue}/{batch['id']}/runs/{run['id']}/video"
            digest = sha256(api(url)).hexdigest()
            saved.append((url, queue, current["batch"], digest))
            print("PASS", variant, run["verdict"], run["id"], digest)

        queue, batch = reserve("OriginalTrace")
        assert "予約なし" in launch("--layout-once")
        assert api(queue)["batch"] == batch
        assert api(queue+"/"+batch["id"]+"/cancel", "POST")["state"] == "cancelled"
        print("PASS portable layout leaves an interactive reservation unclaimed")

    assert not root.exists() and len({entry[-1] for entry in saved}) == 2
    compose("up", "-d", "--no-deps", "--force-recreate", "--wait", "web")
    for url, queue, batch, digest in saved:
        api(url, expect=403, user=reader)
        data = api(url)
        assert sha256(data).hexdigest() == digest and api(queue)["batch"] == batch
        assert api(url, partial=True, expect=206) == data[16:48]
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", "pipe:0", "-f", "null", "-"],
                       input=data, check=True, timeout=15)
    print("PASS both MP4s after kit deletion and Web replacement, digest, decode, seek and read permissions")
