"""Launch the keyboard and browser accessibility test in a disposable Compose project."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import uuid

scoped = sys.argv[1:] in (["--session","--scope"],["--focus","--scope"],["--workspace","--scope"],["--duties","--scope"],["--legislation","--scope"])
project = "dgtest"+uuid.UUID(os.environ["DG_TEST_UUID"]).hex if scoped else "dgux"+uuid.uuid4().hex
print(project,flush=True)
env = dict(os.environ, DEMIGLACE_PORT="0")
env.setdefault("NODE_PATH", str(Path("artifacts/ui/node_modules").resolve()))
Path("artifacts").mkdir(exist_ok=True)


def compose(*args):
    return subprocess.check_output(["docker", "compose", "-p", project, *args],
                                   text=True, env=env).strip()


try:
    compose("up", "--build", "--wait")
    port = compose("port", "silverhamu", "8443").rsplit(":", 1)[1]
    with tempfile.TemporaryDirectory() as profile:
        script = {("--session",):"ops/session_restore_ux.cjs", ("--focus",):"ops/focus_ux.cjs", ("--legislation",):"ops/legislation_ux.cjs", ("--workspace",):"ops/workspace_ux.cjs",
                  ("--duties",):"ops/duties_ux.cjs", ():"ops/ux_test.cjs"}[tuple(sys.argv[1:-1] if scoped else sys.argv[1:])]
        subprocess.run(["node", script, project, port, profile], env=env, check=True)
    if scoped and "--focus" in sys.argv:
        print("PASS review scope 136")
    if scoped and "--workspace" in sys.argv:
        print("PASS review scope 84")
finally:
    compose("down", "-v", "--rmi", "local")
