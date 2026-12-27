"""Run the A04 read-only command acceptance tests with Python."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest


ENTRY_POINT = Path(__file__).resolve().with_name("kata_readonly.py")

COMMON_FILES = {
    "Sample.slnx": '<Solution><Project Path="Sample.csproj" /></Solution>',
    "Sample.csproj": """<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup>
  <TargetFramework>net10.0</TargetFramework>
  <OutputType>Exe</OutputType>
  <Nullable>enable</Nullable>
  <ImplicitUsings>enable</ImplicitUsings>
</PropertyGroup>

</Project>
""",
}
BEFORE_FILES = {
    **COMMON_FILES,
    "Invoice.cs": """namespace A04;
internal static class Invoice
{
    public static int Total(int price, int tax, int shipping, int insurance, int discount, int credit)
        => price + tax + shipping + insurance - discount - credit;
}
""",
    "Program.cs": """namespace A04;
internal static class Program
{
    static int Main()
    {
        return Invoice.Total(100, 10, 5, 3, 20, 1) == 97 && Invoice.Total(8, 0, 0, 0, 0, 0) == 8 ? 0 : 1;
    }
}
""",
}
AFTER_FILES = {
    **COMMON_FILES,
    "Invoice.cs": """namespace A04;
internal static class Invoice
{
    public static int Total(int price, int tax, (int shipping, int insurance) delivery, int discount, int credit)
        => price + tax + delivery.shipping + delivery.insurance - discount - credit;
}
""",
    "Program.cs": """namespace A04;
internal static class Program
{
    static int Main()
    {
        return Invoice.Total(100, 10, (5, 3), 20, 1) == 97 && Invoice.Total(8, 0, (0, 0), 0, 0) == 8 ? 0 : 1;
    }
}
""",
}


def snapshot_hash(files):
    snapshot = {
        name: hashlib.sha256(source.encode("utf-8")).hexdigest()
        for name, source in files.items()
    }
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return result


class ReadOnlyAcceptance(unittest.TestCase):
    def run_command(self, *args, timeout):
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(ENTRY_POINT), *args],
            cwd=ENTRY_POINT.parent.parent,
            capture_output=True,
            encoding="utf-8",
            timeout=timeout,
        )

    def assert_no_source_or_local_details(self, output):
        fragments = (
            *BEFORE_FILES,
            "namespace A04",
            "internal static class",
            "int Total(",
            "Invoice.Total(",
            "price + tax +",
            "<Project Sdk=",
            "<Solution>",
            "acceptance-private-path",
        )
        for fragment in fragments:
            if fragment.casefold() in output.casefold():
                self.fail("Output contains a source or local-path fragment")
        if re.search(r"[a-z]:[\\/]|\\\\[^\s\\]+[\\/]|(?<![\w/])/(?:[^/\s]+/)+[^/\s]+", output, re.I):
            self.fail("Output contains an absolute path")

    def test_without_arguments_reports_only_the_expected_summary(self):
        result = self.run_command(timeout=900)
        self.assert_no_source_or_local_details(result.stdout)
        self.assert_no_source_or_local_details(result.stderr)
        self.assertEqual(result.returncode, 0)

        try:
            report = json.loads(result.stdout, object_pairs_hook=unique_object)
        except ValueError:
            self.fail("Expected exactly one JSON object on standard output")

        expected = {
            "schema": "demiglace.kata.readonly.v1",
            "commit": "b7600673f5c309f1025dc19afa721f0bbd627cc9",
            "type": "A04.Invoice",
            "member": "Total",
            "category": "LongParameterList",
            "before": 1,
            "after": 0,
            "unchanged": True,
            "beforeHash": snapshot_hash(BEFORE_FILES),
            "afterHash": snapshot_hash(AFTER_FILES),
        }
        self.assertIsInstance(report, dict)
        if report.keys() != expected.keys():
            self.fail("Unexpected JSON keys")
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertIs(type(report[key]), type(value))
                self.assertTrue(report[key] == value, f"Unexpected value for {key}")

    def test_rejects_path_arguments(self):
        relative = Path("acceptance-private-path") / "unrequested.slnx"
        absolute = ENTRY_POINT.parent / relative
        for path in (relative, absolute):
            with self.subTest(absolute=path.is_absolute()):
                result = self.run_command(str(path), timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assert_no_source_or_local_details(result.stdout)
                self.assert_no_source_or_local_details(result.stderr)


if __name__ == "__main__":
    unittest.main()
