"""Source-bound partial dispute lifecycle exercised through the installed kit's public CLI."""
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "Blitz/examples/company"
CLI = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "ar"]
OLD_HEAD = "e951cd2ac362a89e65ce4ce94e727d044c50f5e19ce569e8fb0e11b3e15a15be"


class ClaimWorkflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.w = self.root / "books"
        self.call("init", self.w)
        self.claim = json.loads((FIX / "partial-dispute.json").read_bytes())

    def call(self, *args, code=0):
        p = subprocess.run(CLI + list(map(str, args)), capture_output=True, text=True, timeout=20)
        self.assertEqual((p.returncode, p.stderr), (code, ""), p.stdout)
        return json.loads(p.stdout)

    def send(self, command, source, revision, request, code=0):
        if not isinstance(source, Path):
            path = self.root / "input.json"
            path.write_text(json.dumps(source), encoding="utf-8")
            source = path
        return self.call(command, self.w, source, "--revision", revision, "--request", request,
                         "--actor", "operator", "--evidence", "practice", code=code)

    def view(self, cutoff, customer="Sage Fixture", workspace=None):
        return self.call("dispute-register", workspace or self.w, "--as-of", cutoff, "--customer", customer)

    def test_raw_notice_to_conflict_reversal_amendment_resolution_and_restore(self):
        self.send("post", FIX / "claim-books.json", 0, "book")
        before = self.call("report", self.w, "--as-of", "2026-06-03")["by_currency"]
        raw = b"\xef\xbb\xbf" + (FIX / "partial-dispute.json").read_bytes().replace(b"\n", b"\r\n")
        source = self.root / "original.json"
        source.write_bytes(raw)
        posted = self.send("claim-intake", source, 1, "notice")
        self.assertEqual(self.send("claim-intake", source, 1, "notice")["head"], posted["head"])
        self.assertEqual(self.call("report", self.w, "--as-of", "2026-06-03")["by_currency"], before)
        entry = self.call("audit", self.w, "--revision", 2)["batch"]["events"][0]
        self.assertEqual(entry["source_json"].encode(), raw)
        pin = self.send("post", FIX / "claim-followup.json", 2, "follow")["head"]
        # Independently calculated integer controls. Outside and excess are separate quantities.
        cases = [(3, 100, 30, 70, 0), (4, 20, 20, 0, 10), (5, 0, 0, 0, 30),
                 (6, 80, 30, 50, 0), (7, 80, 12, 68, 0), (8, 80, 0, 80, 0)]
        for day, outstanding, held, outside, excess in cases:
            with self.subTest(day=day):
                cutoff = f"2026-06-{day:02}"
                result = self.view(cutoff)
                row, = result["invoices"]
                self.assertEqual([Decimal(row[key]) for key in ("open", "held", "outside_claim", "excess_claim")],
                                 [outstanding, held, outside, excess])
                self.assertEqual(row["needs_claim_review"], bool(excess))
                self.assertNotIn("Maple Fixture", json.dumps(result))
                self.assertNotIn("events", result)
                self.assertNotIn("head", result)
                self.assertNotIn("source_json", json.dumps(result))
                self.assertEqual(row["cases"][0]["source_sha256"], sha256(raw).hexdigest())
                queue = [r for r in self.call("queue", self.w, "--as-of", cutoff)["items"] if r["invoice"] == "B-100"]
                self.assertEqual([Decimal(r["work_amount"]) for r in queue if r["status"] == "review_outside_claim"],
                                 [outside] if outside and day < 8 else [])
                self.assertEqual(any(r["status"] == "review_claim_excess" for r in queue), bool(excess))
        history = self.view("2026-06-08")["invoices"][0]["cases"][0]
        self.assertEqual(history["amendments"][0]["evidence"], "Revised fixture notice 08")
        self.assertEqual(history["resolution_evidence"], "Fixture resolution record 09")
        self.assertEqual(self.view("2026-06-03", "Maple Fixture")["invoices"][0]["cases"], [])
        self.assertEqual(self.call("statement", self.w, "--as-of", "2026-06-08", "--customer", "Sage Fixture")
                         ["by_currency"]["USD"]["open"], "80")
        backup, target = self.root / "backup", self.root / "restored"
        self.call("backup", self.w, backup, "--expect-head", pin)
        self.call("restore", backup, target, "--expect-head", pin)
        for day in ("2026-06-05", "2026-06-08"):
            self.assertEqual(self.view(day, workspace=target), self.view(day))
        self.assertEqual(self.call("audit", target, "--revision", 2)["batch"]["events"][0], entry)

    def test_stale_duplicate_wrong_identity_and_partial_batch_rejection_are_atomic(self):
        pin = self.send("post", FIX / "claim-books.json", 0, "book")["head"]
        for changes in ({"customer": "Maple Fixture"}, {"currency": "EUR"}, {"invoice": "B-200"},
                        {"amount": "100.000001"}, {"amount": "0"}, {"schema_version": True}, {"amount": "-1"}):
            self.send("claim-intake", dict(self.claim, **changes), 1, "bad", code=1)
        forged = {"type": "record-dispute-claim", "id": self.claim["id"], "date": self.claim["date"],
                  "source_json": json.dumps(self.claim)}
        self.send("post", [forged], 1, "forged", code=1)
        self.send("claim-intake", self.claim, 0, "stale", code=1)
        self.assertEqual(self.call("verify", self.w)["head"], pin)
        pin = self.send("claim-intake", self.claim, 1, "notice")["head"]
        self.send("claim-intake", dict(self.claim, id="D-new", reference="Another"), 2, "overlap", code=1)
        self.send("claim-intake", dict(self.claim, amount="33"), 1, "notice", code=1)
        follow = json.loads((FIX / "claim-followup.json").read_bytes())
        self.send("post", [follow[0], dict(follow[3], amount="20.000001")], 2, "excess", code=1)
        self.send("post", [dict(follow[3], amount="30")], 2, "unchanged", code=1)
        missing = deepcopy(follow[-1])
        del missing["evidence"]
        self.send("post", [missing], 2, "unsupported-resolution", code=1)
        self.assertEqual(self.call("verify", self.w)["head"], pin)
        later = self.send("post", [follow[-1]], 2, "resolved")["head"]
        self.send("claim-intake", dict(self.claim, date="2026-06-09", id="Replay"), 3, "repeat-source", code=1)
        self.send("post", [dict(follow[3], date="2026-06-10")], 3, "after-resolution", code=1)
        self.assertEqual(self.call("verify", self.w)["head"], later)

    def test_unchanged_old_journal_bridge_and_whole_invoice_holds(self):
        pin = self.send("post", FIX / "ar-operations.json", 0, "books")["head"]
        self.assertEqual(pin, OLD_HEAD)
        old = self.view("2026-04-06", "Alder Fixture")["invoices"][0]
        self.assertEqual((old["scope"], old["held"], old["outside_claim"], old["nominal"]),
                         ("whole_invoice", "90", "0", None))
        self.assertEqual(self.view("2026-04-07", "Alder Fixture")["invoices"][0]["held"], "0")
        bridge = self.call("open-item-bridge", self.w, FIX / "open-items-opening.json",
                           FIX / "open-items-closing.json", "--expect-head", pin)
        self.assertEqual((bridge["opening"]["book_total"], bridge["closing"]["book_total"]), ("80", "80"))
        self.call("dispute-register", self.w, "--as-of", "2026-04-09", "--customer", "Unknown", code=1)


if __name__ == "__main__":
    unittest.main()
