"""Check the published Blitz entry paths. Behavioral cases are in docs/VERIFICATION.md."""
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
START = ROOT / "Blitz/START.md"
LEAN = ROOT / "Blitz/profiles/lean.md"
ENTRYPOINT = ROOT / "Blitz/ENTRYPOINT.md"
CONTRACT = ROOT / "Blitz/setup/operating-contract.md"


def local_links(page):
    targets = set()
    for href in re.findall(r"\[[^\]\n]*\]\(([^)\s]+)\)", page.read_text(encoding="utf-8")):
        url = urlsplit(href)
        if url.path and not url.scheme and not url.netloc:
            targets.add((page.parent / unquote(url.path)).resolve())
    return targets


class InitiativeEntryTest(unittest.TestCase):
    def test_pasted_setup_prompt_has_neutral_reading_list(self):
        readme = README.read_text(encoding="utf-8")
        block = re.search(r"^```text[ \t]*\n(.*?)^```[ \t]*$", readme, re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(block, "The Quick Start needs a copyable setup prompt")
        prompt = block.group(1)
        sources = set(re.findall(r"Blitz/[\w./-]+\.md", prompt))
        self.assertIn(START.relative_to(ROOT).as_posix(), sources)
        self.assertIn(CONTRACT.relative_to(ROOT).as_posix(), sources)
        self.assertNotIn("Blitz/profiles/company.md", sources)

    def test_manual_start_reaches_lean_and_the_ordinary_contract(self):
        for page in (README, ROOT / "Blitz/README.md"):
            with self.subTest(page=page.relative_to(ROOT)):
                self.assertIn(START, local_links(page))
        start_links = local_links(START)
        self.assertIn(CONTRACT, start_links)
        self.assertTrue(CONTRACT.is_file())
        if LEAN not in start_links:
            self.assertIn(ENTRYPOINT, start_links)
            self.assertIn(LEAN, local_links(ENTRYPOINT))
        self.assertIn(CONTRACT, local_links(LEAN))
