"""Contract redline scripts keep every character in order; synthetic documents only."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / "Blitz/skills/legal-contract/scripts"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
HAS_LXML = importlib.util.find_spec("lxml") is not None
NOTE = "\u203b"  # stands for a footnote reference in the expected text


def write_docx(path, body):
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("[Content_Types].xml", "<Types/>")
        bundle.writestr("word/document.xml",
                        f'<w:document xmlns:w="{W}"><w:body>{body}<w:sectPr/></w:body></w:document>')


def run(script, *args):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8")


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source.docx"


class GateExits(Workspace):
    def test_structure_gate_exit_code_follows_its_verdict(self):
        write_docx(self.source, "<w:p><w:r><w:t>Clause</w:t></w:r></w:p>")
        changed = self.root / "changed.docx"
        write_docx(changed, "<w:p><w:r><w:t>Clause</w:t></w:r></w:p><w:tbl><w:tr><w:tc/></w:tr></w:tbl>")
        same = run("structure_gate.py", self.source, self.source)
        self.assertEqual((same.returncode, "STRUCTURE PASS" in same.stdout), (0, True), same.stderr)
        different = run("structure_gate.py", self.source, changed)
        self.assertEqual((different.returncode, "STRUCTURE FAIL" in different.stdout), (1, True))

    def test_gates_fail_on_an_unreadable_input(self):
        for script in ("structure_gate.py", "page_gate.py", "align_gate.py"):
            with self.subTest(script=script):
                result = run(script, self.root / "absent", self.root / "absent")
                self.assertEqual(result.returncode, 1)
                self.assertIn(" FAIL: ", result.stderr)
                self.assertNotIn("Traceback", result.stderr)


@unittest.skipUnless(HAS_LXML, "amend.py needs lxml; CI installs it")
class Redlines(Workspace):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("amend", SCRIPTS / "amend.py")
        cls.amend = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.amend)

    def text(self, path, accept):
        """Paragraph text, tabs, breaks and note references after accepting or rejecting every tracked change."""
        q = self.amend.q
        with zipfile.ZipFile(path) as bundle:
            root = self.amend.etree.fromstring(bundle.read("word/document.xml"))
        hidden = q("del") if accept else q("ins")
        marks = {q("tab"): "\t", q("br"): "\n", q("footnoteReference"): NOTE}
        paragraphs = []
        for p in root.iter(q("p")):
            runs = [r for r in p.iter(q("r")) if not any(a.tag == hidden for a in r.iterancestors())]
            paragraphs.append("".join((c.text or "") if c.tag in (q("t"), q("delText")) else marks.get(c.tag, "")
                                      for r in runs for c in r))
        return paragraphs

    def edit(self, plan):
        redline, clean = self.root / "redline.docx", self.root / "clean.docx"
        with contextlib.redirect_stdout(io.StringIO()):
            self.amend.do_track(str(self.source), str(redline), plan, "Synthetic Author")
            self.amend.do_apply(str(self.source), str(clean), plan)
        return redline, clean

    def test_text_beside_a_tab_keeps_its_place(self):
        write_docx(self.source, '<w:p><w:r><w:t xml:space="preserve">Fee: USD 100</w:t><w:tab/>'
                                "<w:t>due monthly</w:t></w:r></w:p>")
        redline, clean = self.edit({"replacements": [{"id": 1, "old": "USD 100", "new": "USD 250"}]})
        self.assertEqual(self.text(redline, accept=True), ["Fee: USD 250\tdue monthly"])
        self.assertEqual(self.text(redline, accept=False), ["Fee: USD 100\tdue monthly"])
        self.assertEqual(self.text(clean, accept=True), ["Fee: USD 250\tdue monthly"])

    def random_paragraph(self, rng):
        """Return XML and its pieces as (text, origin); origin is live, inserted or deleted earlier, or note."""
        letters = (chr(code) for code in range(0x4E00, 0x9000))  # every letter differs, so any span is unique
        xml, pieces = "", []
        for _ in range(rng.randint(1, 5)):
            wrapper = rng.choice(["{}", "{}", "{}", "<w:hyperlink>{}</w:hyperlink>",
                                  "<w:sdt><w:sdtContent>{}</w:sdtContent></w:sdt>", "<w:ins>{}</w:ins>", "<w:del>{}</w:del>"])
            origin = {"<w:ins>": "inserted", "<w:del>": "deleted"}.get(wrapper[:7], "live")
            run = rng.choice(["", "<w:rPr><w:b/></w:rPr>"])
            for _ in range(rng.randint(1, 4)):
                kind = rng.random()
                if origin != "deleted" and kind < .1:
                    run += '<w:footnoteReference w:id="2"/>'
                    pieces.append((NOTE, "note" if origin == "live" else "inserted note"))
                elif origin != "deleted" and kind < .3:
                    text = rng.choice("\t\n")
                    run += {"\t": "<w:tab/>", "\n": "<w:br/>"}[text]
                    pieces.append((text, origin))
                else:
                    text = "".join(next(letters) for _ in range(rng.randint(1, 4)))
                    tag = "delText" if origin == "deleted" else "t"
                    run += f"<w:{tag}>{text}</w:{tag}>"
                    pieces.append((text, origin))
            xml += wrapper.format(f"<w:r>{run}</w:r>")
        return f"<w:p>{xml}</w:p>", pieces

    def test_accept_equals_clean_copy_and_reject_restores_the_original(self):
        """The expected text comes from the generated pieces, not from the script's own reading of the file."""
        rng = random.Random(20261223)
        checked = 0
        for case in range(300):
            xml, pieces = self.random_paragraph(rng)
            searchable = "".join(text for text, origin in pieces if origin in ("live", "inserted"))
            words = list(re.finditer(r"[^\t\n]+", searchable))
            if not words:
                continue
            word = rng.choice(words)
            start = rng.randint(word.start(), word.end() - 1)
            old = searchable[start:rng.randint(start + 1, word.end())]
            accepted = rejected = ""
            for text, origin in pieces:
                for letter in text:
                    if origin != "deleted":
                        accepted += "[NEW]" if letter == old[0] else "" if letter in old else letter
                    if not origin.startswith("inserted"):
                        rejected += letter
            with self.subTest(case=case, xml=xml, old=old):
                write_docx(self.source, xml)
                redline, clean = self.edit({"replacements": [{"id": 1, "old": old, "new": "[NEW]"}]})
                self.assertEqual(self.text(redline, accept=True), [accepted])
                self.assertEqual(self.text(redline, accept=False), [rejected])
                self.assertEqual(self.text(clean, accept=True), [accepted])
            checked += 1
        self.assertGreater(checked, 250)

    def test_a_span_across_a_tab_is_refused_in_both_copies(self):
        write_docx(self.source, "<w:p><w:r><w:t>Fee</w:t><w:tab/><w:t>USD 100</w:t></w:r></w:p>")
        plan = {"replacements": [{"id": 1, "old": "Fee\tUSD", "new": "Cost"}]}
        for command in (lambda out: self.amend.do_track(str(self.source), out, plan, "Synthetic Author"),
                        lambda out: self.amend.do_apply(str(self.source), out, plan)):
            with self.assertRaisesRegex(SystemExit, "crosses a tab"):
                command(str(self.root / "out.docx"))
        self.assertFalse((self.root / "out.docx").exists())

    def test_tracked_paragraph_deletion_covers_linked_and_inserted_text(self):
        write_docx(self.source, "<w:p><w:r><w:t>Notice to </w:t></w:r><w:hyperlink><w:r><w:t>the agent</w:t></w:r>"
                                "</w:hyperlink><w:ins><w:r><w:t> by post</w:t></w:r></w:ins></w:p>"
                                "<w:p><w:r><w:t>Kept</w:t></w:r></w:p>")
        redline = self.root / "redline.docx"
        with contextlib.redirect_stdout(io.StringIO()):
            self.amend.do_track(str(self.source), str(redline),
                                {"paragraphs": [{"delete": "Notice to the agent by post"}]}, "Synthetic Author")
        self.assertEqual(self.text(redline, accept=True), ["", "Kept"])

    def test_plan_is_read_as_utf8_on_every_platform(self):
        write_docx(self.source, "<w:p><w:r><w:t>Tenant pays</w:t></w:r></w:p>")
        plan, output = self.root / "plan.json", self.root / "output.docx"
        new = "Tenant\u2019s agent pays \u20ac5"
        for encoding in ("utf-8", "utf-8-sig"):
            plan.write_text(json.dumps({"replacements": [{"id": 1, "old": "Tenant pays", "new": new}]},
                                       ensure_ascii=False), encoding=encoding)
            result = subprocess.run([sys.executable, "-B", "-X", "utf8=0", str(SCRIPTS / "amend.py"), "apply",
                                     str(self.source), str(output), str(plan)], capture_output=True, text=True,
                                    env={"LC_ALL": "C", "PYTHONCOERCECLOCALE": "0", "PATH": "",
                                         **{k: v for k, v in os.environ.items() if k == "SYSTEMROOT"}})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.text(output, accept=True), [new])

    def test_bad_arguments_and_files_are_explained(self):
        notes, damaged, other = self.root / "notes.txt", self.root / "damaged.docx", self.root / "other.docx"
        notes.write_text("not a document", encoding="utf-8")
        with zipfile.ZipFile(damaged, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("word/document.xml", "synthetic " * 200)
        data = bytearray(damaged.read_bytes())
        data[30 + len("word/document.xml")] |= 0b110  # a reserved block type, an error for zlib
        damaged.write_bytes(data)
        with zipfile.ZipFile(other, "w") as bundle:
            bundle.writestr("readme.txt", "synthetic")
        for script, args in (("amend.py", ["scan"]), ("amend.py", ["scan", notes]), ("amend.py", ["scan", damaged]),
                             ("amend.py", ["scan", other]), ("structure_gate.py", [damaged, damaged]),
                             ("amend.py", ["apply", "a", "b", self.root / "absent.json"])):
            with self.subTest(script=script, args=args):
                result = run(script, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(result.stderr.strip())
                self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
