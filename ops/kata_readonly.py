"""Verify A04 using only the read-only Kata inspection tools."""

import difflib
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def stage(root, fixture):
    archive = root / "source.zip"
    projects = ["Core", "Roslyn", "Mcp", "Cpp", "Razor", "WebForms"]
    subprocess.run(
        ["git", "-C", fixture.HERE.parents[1] / "ClassDesign", "archive", "--format=zip",
         "--output", archive, fixture.COMMIT, *[f"src/Kata.{project}" for project in projects]],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
    )
    with zipfile.ZipFile(archive) as source:
        source.extractall(root)

    probe = root / "probe"
    probe.mkdir()
    references = '<ItemGroup><ProjectReference Include="../src/Kata.Mcp/Kata.Mcp.csproj" /></ItemGroup>'
    fixture.write(probe, "Probe.csproj", fixture.PROJECT.format(references=references))
    shutil.copyfile(fixture.HERE / "KataReadOnly.cs", probe / "Program.cs")

    before = root / "before"
    candidate = root / "candidate"
    before.mkdir()
    fixture.write(before, "Sample.slnx", '<Solution><Project Path="Sample.csproj" /></Solution>')
    fixture.write(before, "Sample.csproj", fixture.PROJECT.format(references=""))
    fixture.write(before, "Invoice.cs", fixture.SOURCE)
    fixture.write(before, "Program.cs", fixture.CALLER)
    shutil.copytree(before, candidate)

    invoice = fixture.SOURCE.replace(
        "int shipping, int insurance", "(int shipping, int insurance) delivery"
    ).replace("shipping + insurance", "delivery.shipping + delivery.insurance")
    caller = fixture.CALLER.replace("10, 5, 3, 20", "10, (5, 3), 20").replace(
        "8, 0, 0, 0, 0, 0", "8, 0, (0, 0), 0, 0"
    )
    fixture.write(candidate, "Invoice.cs", invoice)
    fixture.write(candidate, "Program.cs", caller)

    changed = ("Invoice.cs", "Program.cs")
    delta = "".join(
        line
        for name in changed
        for line in difflib.unified_diff(
            (before / name).read_text(encoding="utf-8").splitlines(keepends=True),
            (candidate / name).read_text(encoding="utf-8").splitlines(keepends=True),
            "a/" + name, "b/" + name, n=0,
        )
    )
    if delta != (fixture.HERE / "kata-expected.diff").read_text(encoding="utf-8"):
        raise ValueError("Fixture mismatch")
    return before, candidate, probe / "Probe.csproj"


def inspect(solution, probe, parameter_count):
    def run(project, *args):
        return subprocess.run(
            ["dotnet", "run", "--project", project, "-p:NuGetAudit=false", *args],
            cwd=probe.parent.parent, check=True, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=180,
        ).stdout

    run(solution / "Sample.csproj")
    output = run(probe, "--", solution / "Sample.slnx", str(parameter_count))
    count, = (
        int(line.removeprefix(b"A04-READONLY "))
        for line in output.splitlines()
        if line.startswith(b"A04-READONLY ")
    )
    return count


def snapshot_hash(snapshot):
    serialized = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def main():
    if len(sys.argv) != 1:
        print("Kata read-only check takes no arguments.", file=sys.stderr)
        return 2

    try:
        sys.dont_write_bytecode = True
        import kata_test as fixture

        with tempfile.TemporaryDirectory(prefix="dg-a04-readonly-") as folder:
            before, candidate, probe = stage(Path(folder), fixture)
            initial = fixture.snapshot(before), fixture.snapshot(candidate)
            try:
                before_count = inspect(before, probe, 6)
                after_count = inspect(candidate, probe, 5)
            finally:
                if initial != (fixture.snapshot(before), fixture.snapshot(candidate)):
                    raise ValueError("Fixture changed")
            if (before_count, after_count) != (1, 0):
                raise ValueError("Unexpected findings")
            result = {
                "schema": "demiglace.kata.readonly.v1",
                "commit": fixture.COMMIT,
                "type": fixture.TARGET,
                "member": "Total",
                "category": "LongParameterList",
                "before": before_count,
                "after": after_count,
                "unchanged": True,
                "beforeHash": snapshot_hash(initial[0]),
                "afterHash": snapshot_hash(initial[1]),
            }
        print(json.dumps(result, separators=(",", ":")))
    except (Exception, KeyboardInterrupt):
        print("Kata read-only check failed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
