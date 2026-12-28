"""Exercise an isolated, credential-free Windows review distribution."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from justice_ai import fingerprint
from justice_candidate_check import verify_worker
from justice_env import child_env
from justice_stage import stage


def check(full):
    cases = [
        ("justice_env_test.py", "-v"),
        ("justice_test.py", "--stop", "--local-stop"),
        ("issue_agents_test.py", "--replay-stop"),
    ]
    if full:
        cases.extend([
            ("work_usage_test.py",),
            ("justice_scope.py", "4"),
            ("justice_scope.py", "8", "--archive-check"),
            ("verify.py",),
        ])
    with TemporaryDirectory(prefix="dg-security-") as tmp:
        candidate = Path(tmp) / "review"
        expected = stage(candidate)
        suite = candidate / "suite"
        verify_worker(candidate)
        print("Suite", expected, flush=True)
        for script, *flags in cases:
            env = dict(child_env(), DOCKER_CONTEXT="desktop-linux", DG_TEST_UUID=uuid4().hex,
                       DG_WORK_UI="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
            subprocess.run([sys.executable, "-B", "-u", "-X", "utf8", "ops/" + script, *flags],
                           env=env, cwd=suite, check=True)
            verify_worker(candidate)
            if fingerprint(suite) != expected:
                raise RuntimeError("Review suite changed during " + script)
            print("PASS unchanged suite after", script, *flags, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="Include usage, device, offline audit and UI recovery tests")
    check(parser.parse_args().full)
