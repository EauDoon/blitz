"""Exercise advice intake, operator review, correction and recovery by CLI."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "ar"]
SAMPLES = ROOT / "Blitz/examples/company"
SCENARIO = json.loads((SAMPLES / "ar-operations.json").read_bytes())
ADVICE = json.loads((SAMPLES / "remittance-advice.json").read_bytes())
DECISIONS = json.loads((SAMPLES / "remittance-decisions.json").read_bytes())


class RemittanceWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.w = self.root / "work"
        self.call("init", self.w)
        self.book("post", SCENARIO, 0)

    def call(self, *args, good=True):
        p = subprocess.run(CLI + list(map(str, args)), text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0 if good else 1, (p.stdout, p.stderr))
        self.assertEqual(p.stderr, "")
        return json.loads(p.stdout)

    def book(self, mode, data, rev, key=None, good=True):
        file = self.root / "events.json"
        file.write_bytes(json.dumps(data).encode())
        return self.call(mode, self.w, file, "--request", key or f"request-{rev}",
                         "--actor", "fixture operator", "--evidence", "local example", "--revision", rev, good=good)

    def review(self, when="2026-04-11", *extra):
        return self.call("remittances", self.w, "--as-of", when, *extra)

    def balances(self, when="2026-04-11"):
        return self.call("report", self.w, "--as-of", when)["by_currency"]

    def test_fixture_intake_evidence_explanation_and_decisions(self):
        before = self.balances()
        receipt = self.book("intake", ADVICE, 1)
        sha = hashlib.sha256(json.dumps(ADVICE).encode()).hexdigest()
        self.assertEqual(self.book("intake", ADVICE, 1)["result"], "replayed")
        self.assertEqual(self.review("2026-04-08")["lines"], [])
        page = self.review("2026-04-09", "--limit", 1)
        self.assertEqual(page["next_after"], "ADV-101")
        first = page["lines"][0]
        self.assertEqual(first["input_sha256"], sha)
        self.assertEqual(first["reason"], "explicit_invoice_reference")
        self.assertEqual(first["suggestion"], [{"invoice": "I-102", "amount": "10"}])
        page2 = self.review("2026-04-09", "--after", page["next_after"])
        self.assertEqual([r["reason"] for r in page2["lines"]],
                         ["reference_balances_require_split", "no_unlinked_matching_cash"])
        self.assertEqual(self.balances(), before)
        self.book("post", DECISIONS, 2)
        self.assertEqual(self.balances()["USD"]["open"], "55")
        self.assertEqual(self.balances()["EUR"], before["EUR"])
        self.assertEqual(self.balances("2026-04-09"), before)
        self.assertEqual([r["status"] for r in self.review()["lines"]], ["accepted", "accepted", "deferred"])
        st = self.call("statement", self.w, "--as-of", "2026-04-10", "--customer", "Juniper Fixture")
        self.assertNotIn("LINE-011", str(st))
        self.assertEqual(self.call("audit", self.w, "--revision", 2)["batch"]["sha256"], receipt["head"])

    def test_matching_uses_entire_receipt_then_reopens_on_previous_application_reversal(self):
        self.book("intake", ADVICE, 1)
        self.book("post", DECISIONS, 2)
        row = self.review("2026-04-10", "--line", "ADV-101")["lines"][0]
        self.assertEqual(set(row["applications"]), {"A-101", "A-102", "A-104"})
        reversal = {"type": "reverse", "date": "2026-04-11", "application": "A-101", "reason": "Correction"}
        self.book("post", [reversal], 3)
        row = self.review("2026-04-11", "--line", "ADV-101")["lines"][0]
        self.assertEqual(row["unresolved_reversals"], ["A-101"])
        self.assertEqual(self.balances()["USD"]["unapplied_cash"], "20")
        self.assertEqual(self.review("2026-04-10", "--line", "ADV-101")["lines"][0]["unresolved_reversals"], [])
        correction = dict(DECISIONS[0], date="2026-04-11", action="correct",
                          allocations=[{"id": "correct", "invoice": "I-101", "amount": "20"}])
        committed = self.book("post", [correction], 4)
        backup, restored = self.root / "backup", self.root / "restored"
        self.call("backup", self.w, backup, "--expect-head", committed["head"])
        self.call("restore", backup, restored, "--expect-head", committed["head"])
        live = self.review("2026-04-11")
        self.assertEqual(live, self.call("remittances", restored, "--as-of", "2026-04-11"))
        self.assertEqual(live["lines"][0]["unresolved_reversals"], [])
        self.assertEqual(self.balances()["USD"]["unapplied_cash"], "0")

    def test_manual_allocations_then_evidence_only_link(self):
        self.book("intake", ADVICE, 1)
        partial = dict(SCENARIO[4], id="fully", date="2026-04-10", invoice="I-102", amount="10")
        self.book("post", [partial], 2)
        row = self.review("2026-04-10", "--line", "ADV-101")["lines"][0]
        self.assertEqual(row["reason"], "receipt_fully_applied")
        before = self.balances()
        link = {"type":"qualify-remittance","date":"2026-04-10","line":"ADV-101","action":"link",
                "settlement":"R-101","applications":["fully","A-101","A-102"],"reason":"Matched full allocation trail"}
        self.book("post", [dict(link, applications=["fully","A-101"])], 3, good=False)
        self.book("post", [link], 3)
        self.assertEqual(self.balances(), before)
        reverse = dict(SCENARIO[13], application="fully", date="2026-04-11")
        reapply = dict(partial, id="new", date="2026-04-11")
        relink = dict(link, date="2026-04-11", applications=["new","A-101","A-102"])
        self.book("post", [reverse,reapply,relink], 4)
        self.assertEqual(self.review()["lines"][0]["unresolved_reversals"], [])

    def test_ambiguous_amount_requires_an_operator_and_no_double_use(self):
        when = "2026-04-09"
        invoices = [dict(SCENARIO[0], id=name, date=when, due=when, amount="10") for name in ("X", "Y")]
        self.book("post", invoices, 1)
        row = dict(ADVICE["lines"][0], invoices=[])
        doc = dict(ADVICE, lines=[row])
        self.book("intake", doc, 2)
        self.assertEqual(self.review()["lines"][0]["reason"], "ambiguous_equal_balances")
        duplicate = dict(row, id="other", reference="another line")
        self.book("intake", dict(doc, lines=[duplicate]), 3)
        self.assertEqual(self.review()["lines"][0]["reason"], "multiple_advice_lines_reference_same_cash")
        decision = dict(DECISIONS[2], line="other", action="dismiss")
        self.book("post", [decision], 4)
        before = self.balances()
        self.book("post", [dict(decision, action="reopen"), dict(decision, action="defer")], 5)
        self.assertEqual(self.balances(), before)
        self.book("post", [DECISIONS[0]], 6)
        self.assertEqual(self.review()["lines"][1]["reason"], "no_unlinked_matching_cash")
        self.book("post", [dict(DECISIONS[0], line="other")], 7, good=False)

    def test_reject_duplicate_source_stale_review_invalid_or_cross_customer_evidence_atomically(self):
        staged = self.book("intake", ADVICE, 1)
        duplicate = dict(ADVICE["lines"][0], id="renamed")
        self.book("intake", dict(ADVICE, lines=[duplicate]), 2, good=False)
        self.book("post", DECISIONS, 1, good=False)
        malformed = dict(ADVICE["lines"][0], type="stage-remittance", source="different", date=ADVICE["date"],
                         input_sha256="0"*64)
        self.assertIn("through intake", str(self.book("post", [malformed], 2, good=False)))
        for invalid in [dict(DECISIONS[0], settlement="R-102"),
                        dict(DECISIONS[0], allocations=[{"id":"bad","invoice":"I-201","amount":"10"}]),
                        dict(DECISIONS[0], allocations=[{"id":"partial","invoice":"I-102","amount":"8"}])]:
            self.book("post", [DECISIONS[2], invalid], 2, good=False)
        self.assertEqual(self.call("verify", self.w)["head"], staged["head"])

    def test_init_backup_restore_refuse_nested_workspace_and_preserve_both_heads(self):
        new = self.root / "other"
        zero = self.call("init", new)["head"]
        head = self.call("verify", self.w)["head"]
        for command in ("init", "backup", "restore"):
            args = [new/"nested"] if command == "init" else [self.w, new/"nested", "--expect-head", head]
            self.assertIn("inside an existing AR workspace", str(self.call(command, *args, good=False)))
            self.assertFalse((new/"nested").exists())
            self.call("verify", new, "--expect-head", zero)
        self.call("verify", self.w, "--expect-head", head)

    def test_suggestions_are_scoped_by_customer_currency_receipt_kind_and_due_balance(self):
        row = dict(ADVICE["lines"][0], invoices=["I-201"])
        self.book("intake", dict(ADVICE, lines=[row]), 1)
        self.assertEqual(self.review()["lines"][0]["reason"], "invoice_reference_unavailable")
        dispute = dict(SCENARIO[6], id="hold", date="2026-04-09", invoice="I-101")
        duplicate = dict(ADVICE["lines"][1], invoices=["I-101"])
        self.book("post", [dispute], 2)
        self.book("intake", dict(ADVICE, lines=[duplicate]), 3)
        self.assertEqual(self.review()["lines"][1]["reason"], "referenced_invoice_disputed")
        missing = dict(ADVICE["lines"][2], currency="USD", received="2026-04-05", amount="15")
        self.book("intake", dict(ADVICE, lines=[missing]), 4)
        self.assertEqual(self.review()["lines"][2]["reason"], "no_unlinked_matching_cash")
