"""Router completeness and safe local publication; synthetic data and static text checks only."""
import contextlib
import ctypes
import errno
import io
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "Blitz"
sys.path.insert(0, str(KIT / "setup"))
import build_context
import chatgpt_stage
import verify_archive
import verify_kit

ROUTER = (KIT / "skills/blitz/SKILL.md").read_text(encoding="utf-8")


class RouterTests(unittest.TestCase):
    def test_matrix_reaches_every_packaged_method(self):
        matrix = ROUTER.split("## Routing matrix", 1)[1].split("\n## ", 1)[0]
        methods = {path.parent.name for path in (KIT / "skills").glob("*/SKILL.md")} - {"blitz"}
        missing = {name for name in methods if not re.search(rf"(?<![\w-]){name}(?![\w-])", matrix)}
        self.assertEqual(missing, set())

    def test_named_kit_paths_start_at_the_kit_root(self):
        """Guard for the lookup rule that the router now states; the paths were already valid."""
        paths = set(re.findall(r"`((?:setup|profiles|templates|skills)/[^`<>]+|[A-Z]+\.md)`", ROUTER))
        self.assertIn("ENTRYPOINT.md", paths)
        self.assertGreater(len(paths), 5)
        for path in sorted(paths):
            with self.subTest(path=path):
                self.assertTrue((KIT / path).is_file())

    def test_ordinary_request_stays_short(self):
        """The router is read on every request. Stage and receipt rules belong in the reference pages."""
        self.assertLess(len(ROUTER), 12_500)
        order = ROUTER.split("## Read order", 1)[1].split("\n## ", 1)[0]
        for page in ("references/stage-work.md", "references/context-acquisition.md",
                     "references/operating-loop.md", "../../setup/operating-contract.md"):
            self.assertIn(f"]({page})", order)

    def test_router_reference_pages_resolve(self):
        folder = KIT / "skills/blitz"
        pages = [folder / "SKILL.md", *sorted((folder / "references").glob("*.md")),
                 KIT / "skills/legal-contract/references/review-checklist.md"]
        self.assertGreater(len(pages), 4)
        for page in pages:
            for link in re.findall(r"\]\(([^)#:]+\.md)\)", page.read_text(encoding="utf-8")):
                with self.subTest(page=page.name, link=link):
                    self.assertTrue((page.parent / link).is_file())

    def test_stage_page_keeps_the_stage_mechanics(self):
        stage = (KIT / "skills/blitz/references/stage-work.md").read_text(encoding="utf-8")
        for text in ("| Stage | Window | Gate to leave it | Evidence |", "Expected revision:", "Gate: [Proceed |",
                     "Never mark a failed gate passed to meet the clock."):
            self.assertIn(text, stage)

    def test_scope_wording_names_one_project_type(self):
        for path in (KIT / "skills/blitz/SKILL.md", ROOT / ".claude/skills/blitz/SKILL.md",
                     KIT / "setup/operating-contract.md"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"Blitz (?:project )?or Blitz", path)

    def test_generated_views_have_a_readable_title(self):
        files, _, _ = build_context.prepare(build_context.guard_path(KIT))
        titles = [data.decode("utf-8").split("\n", 1)[0] for name, data in files.items() if "_Method" in name]
        self.assertGreater(len(titles), 5)
        for title in titles:
            self.assertRegex(title, r"\A# Blitz v2\.1OAI-r1")


class PublicationTests(unittest.TestCase):
    def setUp(self):
        # The host may alias its temporary directory (macOS does); the tools refuse aliases.
        temp = tempfile.TemporaryDirectory(dir=os.path.realpath(tempfile.gettempdir()))
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.stage, self.out = self.root / "stage", self.root / "out"
        self.stage.mkdir()
        (self.stage / "file.txt").write_text("new", encoding="utf-8")

    def test_native_rename_publishes_once_and_never_replaces(self):
        """Guard: runs the real rename of each system, macOS included, in CI."""
        verify_archive.publish_directory(self.stage, self.out)
        self.assertEqual((self.out / "file.txt").read_text(encoding="utf-8"), "new")
        self.assertFalse(self.stage.exists())
        self.stage.mkdir()
        for occupied in (self.out, self.root / "empty"):
            occupied.mkdir(exist_ok=True)
            # Skip the early check so that the rename itself must refuse the target.
            with patch.object(verify_archive.os.path, "lexists", return_value=False), self.assertRaises(OSError):
                verify_archive.publish_directory(self.stage, occupied)
        self.assertEqual((self.out / "file.txt").read_text(encoding="utf-8"), "new")

    def test_macos_uses_the_exclusive_rename_and_reports_its_error(self):
        calls = []

        def renamex_np(source, target, flags):
            calls.append((source, target, flags))
            ctypes.set_errno(errno.EEXIST)
            return -1 if len(calls) > 1 else 0

        class Library:
            pass
        Library.renamex_np = staticmethod(renamex_np)
        with patch.object(verify_archive.sys, "platform", "darwin"), \
                patch.object(verify_archive.os, "name", "posix"), \
                patch.object(verify_archive.ctypes, "CDLL", return_value=Library):
            verify_archive.publish_directory(self.stage, self.out)
            with self.assertRaises(FileExistsError):
                verify_archive.publish_directory(self.stage, self.out)
        self.assertEqual([Path(os.fsdecode(path)) for path in calls[0][:2]], [self.stage, self.out])
        self.assertEqual(calls[0][2], 4)

    def test_macos_runs_apart_from_pushes_and_pull_requests(self):
        """GitHub cancels a job when no Mac is free, which marked good pushes as failed."""
        workflows = {path.name: path.read_text(encoding="utf-8")
                     for path in (ROOT / ".github/workflows").glob("*.yml")}
        for name, text in workflows.items():
            triggers = text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
            on_change = "push:" in triggers or "pull_request:" in triggers
            self.assertFalse(on_change and "macos-latest" in text, name)
        self.assertIn("windows-latest", workflows["verify.yml"])
        for expected in ("schedule:", "workflow_dispatch:", "runs-on: macos-latest", "tools/run_tests.py"):
            self.assertIn(expected, workflows["macos.yml"])

    def test_interrupted_stage_leaves_no_partial_output(self):
        """A copy in place fails half way; one rename either happens or does not."""
        out = self.root / "candidates"
        with patch.object(shutil, "copystat", side_effect=OSError("injected")), \
                patch.object(chatgpt_stage, "publish_directory", side_effect=OSError("injected"), create=True), \
                patch.object(sys, "argv", ["chatgpt_stage.py", "--out", str(out)]), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(chatgpt_stage.main(), 1)
        self.assertEqual({path.name for path in self.root.iterdir()}, {"stage"})

    def test_generators_refuse_every_live_configuration_path(self):
        for part in verify_archive.LIVE_PARTS:
            folder = self.root / part
            folder.mkdir()
            for check in (lambda: build_context.validate_output(folder / "new", KIT),
                          lambda: chatgpt_stage.validate_output(folder / "new"),
                          lambda: verify_archive.validate_destination(folder / "new")):
                with self.subTest(part=part), self.assertRaises(ValueError):
                    check()

    def test_kit_check_explains_a_leftover_cache(self):
        clone = self.root / "Blitz"
        shutil.copytree(KIT, clone)
        for extra, expected in (("setup/__pycache__/company.cpython-312.pyc", True), ("setup/notes.txt", False)):
            path = clone / extra
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"synthetic")
            fails = []
            with patch.object(verify_kit, "KIT", str(clone)):
                verify_kit.check_integrity(fails)
            self.assertEqual(len(fails), 1)
            self.assertIn("not in manifest " + extra, fails[0])
            self.assertEqual("delete " + extra in fails[0], expected)
            path.unlink()


if __name__ == "__main__":
    unittest.main()
