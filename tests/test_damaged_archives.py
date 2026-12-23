"""A damaged or unsupported ZIP gets a reported failure, never a traceback; synthetic data only."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "Blitz/setup"
CHECKS = ROOT / "Blitz/skills/skill-package-check/references"


def archive(name, method=zipfile.ZIP_DEFLATED):
    """One member whose compressed bytes start with a reserved block type, an error for zlib."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as bundle:
        bundle.writestr(name, "synthetic payload " * 200)
    data = bytearray(buffer.getvalue())
    if method == zipfile.ZIP_DEFLATED:
        data[30 + len(name)] |= 0b110
    return bytes(data)


class DamagedArchives(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_on(self, data, script, *args, name="damaged.zip"):
        path = self.root / name
        path.write_bytes(data)
        result = subprocess.run([sys.executable, "-B", str(script), *args, str(path)],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def reported(self, result):
        report = json.loads(result.stdout)
        self.assertEqual(report["result"], "fail")
        return report["errors"][0]

    def test_fixture_reaches_the_decompressor(self):
        """Guard on the fixture: without this error the tests below would prove nothing."""
        import zlib
        with zipfile.ZipFile(io.BytesIO(archive("a/SKILL.md"))) as bundle, self.assertRaises(zlib.error):
            bundle.read("a/SKILL.md")

    def test_openers_report_damaged_compressed_data(self):
        self.assertIn("decompressing", self.reported(self.run_on(
            self.with_second_member("Blitz/manifest.json", "Blitz/README.md"), SETUP / "verify_archive.py")))
        self.assertIn("decompressing", self.reported(self.run_on(
            self.with_second_member("manifest.json", "README.md", "PROJECT_INSTRUCTIONS.md"),
            SETUP / "export_item.py", "inspect")))

    def with_second_member(self, damaged, *others):
        buffer = io.BytesIO(archive(damaged))
        with zipfile.ZipFile(buffer, "a") as bundle:
            for name in others:
                bundle.writestr(name, "synthetic")
        return buffer.getvalue()

    def test_openers_refuse_compression_the_kit_never_writes(self):
        for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            def members(*names):
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w", method) as bundle:
                    for name in names:
                        bundle.writestr(name, "{}")
                return buffer.getvalue()
            with self.subTest(method=method):
                self.assertIn("unsupported compression", self.reported(self.run_on(
                    members("Blitz/manifest.json", "Blitz/README.md"), SETUP / "verify_archive.py")))
                self.assertIn("unsupported_compression", self.reported(self.run_on(
                    members("manifest.json", "README.md", "PROJECT_INSTRUCTIONS.md"),
                    SETUP / "export_item.py", "inspect")))

    def test_package_checkers_report_a_damaged_skill(self):
        result = self.run_on(archive("sample/SKILL.md"), CHECKS / "build-check.py", name="sample.skill")
        self.assertIn("corrupt data in zip", result.stdout + result.stderr)
        manifest = self.root / "manifest.json"
        manifest.write_text('{"skills": [{"name": "alpha", "description": "Synthetic."}]}', encoding="utf-8")
        for data in (archive("sample/SKILL.md"), self.changed_text("sample/SKILL.md", zipfile.ZIP_STORED),
                     self.changed_text("sample/SKILL.md", zipfile.ZIP_LZMA)):
            result = self.run_on(data, CHECKS / "suite-budget.py",
                                 "--manifest", str(manifest), "--host", "1000", name="sample.skill")
            self.assertIn("cannot read the package", result.stderr)

    def changed_text(self, name, method):
        """A member whose bytes no longer match its checksum, or its LZMA stream."""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", method) as bundle:
            bundle.writestr(name, "synthetic payload " * 200)
        data = bytearray(buffer.getvalue())
        data[30 + len(name) + 20] ^= 0xFF
        return bytes(data)

    def test_package_checker_stops_at_a_failed_checksum(self):
        for method in (zipfile.ZIP_STORED, zipfile.ZIP_LZMA):
            with self.subTest(method=method):
                result = self.run_on(self.changed_text("sample/SKILL.md", method), CHECKS / "build-check.py",
                                     name="sample.skill")
                self.assertRegex(result.stderr, "FAIL  corrupt (member|data) in zip")

    def test_package_checker_reads_windows_line_ends(self):
        folder = self.root / "sample"
        folder.mkdir()
        (folder / "SKILL.md").write_bytes(b"---\r\nname: sample\r\ndescription: >-\r\n  Use when: asked.\r\n---\r\n\r\nBody.\r\n")
        result = subprocess.run([sys.executable, "-B", str(CHECKS / "build-check.py"), str(folder)],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_package_checker_explains_every_refusal(self):
        self.assertIn("not a zip archive", self.run_on(b"plain", CHECKS / "build-check.py").stderr)
        empty = self.root / "empty"
        empty.mkdir()
        result = subprocess.run([sys.executable, "-B", str(CHECKS / "build-check.py"), str(empty)],
                                capture_output=True, text=True)
        self.assertEqual((result.returncode, "FAIL  no files" in result.stderr), (1, True))

    def test_identity_scan_reports_a_damaged_artifact(self):
        artifacts = self.root / "artifacts"
        artifacts.mkdir()
        (artifacts / "release.zip").write_bytes(archive("a.txt"))
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/check_identity.py"),
                                 "--artifacts", "--root", str(artifacts)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"result": "fail", "error": "error"})
        (artifacts / "release.zip").write_bytes(self.changed_text("a.txt", zipfile.ZIP_LZMA))
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/check_identity.py"),
                                 "--artifacts", "--root", str(artifacts)], capture_output=True, text=True)
        self.assertEqual((result.returncode, json.loads(result.stdout)["result"]), (1, "fail"), result.stderr)


if __name__ == "__main__":
    unittest.main()
