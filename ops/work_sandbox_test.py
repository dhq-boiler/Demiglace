import subprocess
import time
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from work_sandbox import WorkRejected, run_work


class WorkSandboxTest(unittest.TestCase):
    def setUp(self):
        self.order = {
            "id": str(uuid4()),
            "state": "active",
            "allowed": ["src/"],
            "denied": ["src/private/"],
            "deadline": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat(),
        }
        self.sources = {"src/keep.txt": "そのまま\r\n", "src/edit.txt": "old\n"}

    def run_python(self, code, cancelled=lambda: False):
        return run_work(self.order, self.sources, ["python", "-c", code], cancelled)

    def assert_clean(self):
        name = "demiglace-work-" + self.order["id"].replace("-", "")
        containers = subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", f"name={name}"], timeout=5,
        )
        self.assertEqual(containers, b"")

    def test_returns_only_sorted_text_changes(self):
        changes = self.run_python(
            "from pathlib import Path\n"
            "Path('src/new.txt').write_bytes('追加\\r\\n'.encode('utf-8'))\n"
            "Path('src/edit.txt').write_bytes(b'updated\\n')\n"
        )
        self.assertEqual(changes, [
            {"path": "src/edit.txt", "content": "updated\n"},
            {"path": "src/new.txt", "content": "追加\r\n"},
        ])
        self.assertEqual(self.sources["src/edit.txt"], "old\n")
        self.assert_clean()

    def test_worker_has_no_capabilities_or_external_interface(self):
        self.assertEqual(self.run_python(
            "import errno, os, socket\n"
            "from pathlib import Path\n"
            "status = dict(line.split(':', 1) for line in Path('/proc/self/status')"
            ".read_text().splitlines())\n"
            "assert os.geteuid() == 65534 and int(status['CapEff'], 16) == 0\n"
            "assert int(status['NoNewPrivs']) == 1\n"
            "assert not Path('/var/run/docker.sock').exists()\n"
            "assert {name for _, name in socket.if_nameindex()} <= {'lo'}\n"
            "try:\n"
            "    Path('/tmp/work-sandbox-test').touch()\n"
            "except OSError as error:\n"
            "    assert error.errno == errno.EROFS\n"
            "else:\n"
            "    raise AssertionError('writable root filesystem')\n"
        ), [])
        self.assert_clean()

    def test_invalid_inputs_never_create_containers(self):
        for sources in (
            {"../src/edit.txt": "bad"},
            {"src/private/draft.txt": "bad"},
            {"src/.env.local": "bad"},
            {"src/NUL.txt": "bad"},
            {"src/a.txt": "a", "src/A.txt": "b"},
        ):
            with self.subTest(sources=sources), self.assertRaises(WorkRejected):
                run_work(self.order, sources, ["python", "-c", ""], lambda: False)
        self.order["state"] = "pending"
        with self.assertRaisesRegex(WorkRejected, "inactive"):
            self.run_python("")
        self.assert_clean()

    def test_rejects_unrepresentable_work_trees(self):
        cases = {
            "outside": ("Path('outside').mkdir()", "outside allowed"),
            "denied": ("Path('src/Private').mkdir()", "denied"),
            "secret": ("Path('src/.env').touch()", "sensitive"),
            "deletion": ("Path('src/edit.txt').unlink()", "deletion"),
            "symlink": ("Path('src/link').symlink_to('/etc/passwd')", "invalid work tree"),
            "hardlink": ("os.link('src/edit.txt', 'src/link')", "invalid work tree"),
            "fifo": ("os.mkfifo('src/pipe')", "invalid work tree"),
            "binary": ("Path('src/binary').write_bytes(bytes([255]))", "invalid work tree"),
            "command failure": ("raise SystemExit(3)", "command failed"),
        }
        for name, (code, reason) in cases.items():
            with self.subTest(name=name), self.assertRaisesRegex(WorkRejected, reason):
                self.run_python("import os\nfrom pathlib import Path\n" + code)
        self.assert_clean()

    def test_background_process_does_not_keep_container_alive(self):
        self.assertEqual(self.run_python(
            "import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], "
            "start_new_session=True)\n"
        ), [])
        self.assert_clean()

    def test_cancel_after_worker_starts(self):
        name = "demiglace-work-" + self.order["id"].replace("-", "")

        def is_running():
            return bool(subprocess.check_output(
                ["docker", "ps", "-q", "--filter", f"name={name}"], timeout=5,
            ))

        with self.assertRaisesRegex(WorkRejected, "cancelled"):
            self.run_python("import time; time.sleep(120)", is_running)
        self.assert_clean()

    def test_deadline_interrupts_work_and_cleans_up(self):
        self.order["deadline"] = (datetime.now(timezone.utc) + timedelta(seconds=2)).isoformat()
        started = time.monotonic()
        with self.assertRaisesRegex(WorkRejected, "timed out"):
            self.run_python("import time; time.sleep(120)")
        self.assertLess(time.monotonic() - started, 10)
        self.assert_clean()


if __name__ == "__main__":
    unittest.main()
