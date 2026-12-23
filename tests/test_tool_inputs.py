"""Handled failures for hostile or mistaken tool input; synthetic data only."""
import ast
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEEP = b"[" * 100000 + b"]" * 100000


def run(*args):
    return subprocess.run([sys.executable, "-B", *map(str, args)], capture_output=True, text=True)


class ToolInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_scope_inspect_reports_deeply_nested_receipt_as_failure(self):
        projection = self.root / "projection"
        projection.mkdir()
        (projection / "projected.csv").write_bytes(b"item_id\nSYNTHETIC-A\n")
        (projection / "provenance.json").write_bytes(DEEP)
        result = run(ROOT / "Blitz/setup/scope_csv.py", "inspect", projection,
                     "--expected-receipt-sha256", hashlib.sha256(DEEP).hexdigest())
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertEqual(report["result"], "fail")
        self.assertIn("nesting is too deep", report["error"])

    def test_update_manifest_help_and_unknown_arguments_do_not_write(self):
        # The updater locates the kit relative to itself. Give this test its own
        # checkout so concurrent readers never see an incomplete live inventory.
        shutil.copytree(ROOT / "Blitz", self.root / "Blitz")
        (self.root / "tools").mkdir()
        updater = self.root / "tools/update_manifest.py"
        shutil.copy2(ROOT / "tools/update_manifest.py", updater)
        manifest = self.root / "Blitz/manifest.json"
        stale = json.loads(manifest.read_bytes())
        stale["files"] = stale["files"][:-1]
        manifest.write_text(json.dumps(stale, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        marker = manifest.read_bytes()
        helped = run(updater, "--help")
        self.assertEqual(manifest.read_bytes(), marker, "--help rewrote the manifest")
        self.assertEqual(helped.returncode, 0)
        self.assertIn("usage:", helped.stdout)
        mistaken = run(updater, "--check")
        self.assertEqual(manifest.read_bytes(), marker, "an unknown argument rewrote the manifest")
        self.assertEqual(mistaken.returncode, 2)

    def test_report_streams_are_utf8_on_a_legacy_console(self):
        script = ROOT / "Blitz/skills/meta-skill/scripts/generate_report.py"
        data = json.dumps({"history": [{"iteration": 1, "passed": 1}], "original_description": "Owner\u2019s \u20ac5"}, ensure_ascii=False)
        result = subprocess.run([sys.executable, "-B", "-X", "utf8=0", str(script), "-"], input=data.encode("utf-8"),
                                capture_output=True, env=dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0"))
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertIn("Owner\u2019s \u20ac5", result.stdout.decode("utf-8"))

    def test_shipped_python_names_its_text_encoding(self):
        """Windows otherwise reads and writes a legacy code page, which corrupts or rejects UTF-8 text."""
        def implicit(call):
            if any(keyword.arg == "encoding" for keyword in call.keywords):
                return False
            if any(keyword.arg in ("text", "universal_newlines") for keyword in call.keywords):
                return True  # a subprocess whose pipes carry text
            if isinstance(call.func, ast.Attribute):
                return (call.func.attr == "read_text" and not call.args
                        or call.func.attr == "write_text" and len(call.args) == 1)
            if not isinstance(call.func, ast.Name) or call.func.id != "open":
                return False
            modes = [*call.args[1:2], *(k.value for k in call.keywords if k.arg == "mode")]
            return not (modes and isinstance(modes[0], ast.Constant) and "b" in modes[0].value)

        found = []
        for path in sorted([*(ROOT / "Blitz/setup").rglob("*.py"), *(ROOT / "Blitz/skills").rglob("*.py"),
                            *(ROOT / "tools").rglob("*.py")]):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            found += [f"{path.relative_to(ROOT).as_posix()}:{node.lineno}" for node in ast.walk(tree)
                      if isinstance(node, ast.Call) and implicit(node)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
