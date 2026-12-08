"""Compare cash-vintage timelines through the AR CLI against externally calculated controls."""
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "ar"]
FIX = ROOT / "Blitz/examples/company"
CLAIM_HEAD = "007193fcdd5fa10978352a784d182e8313092b6ed071c8491be801385043c587"


class CashVintageCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.w = self.root / "book"
        self.cli("init", self.w)

    def cli(self, *args, code=0):
        run = subprocess.run(CLI + list(map(str, args)), capture_output=True, text=True, timeout=20)
        self.assertEqual((run.returncode, run.stderr), (code, ""), run.stdout)
        return json.loads(run.stdout)

    def post(self, ws, source, revision=0, request="sample", evidence="books", command="post"):
        return self.cli(command, ws, source, "--revision", revision, "--request", request,
                        "--actor", "operator", "--evidence", evidence)["head"]

    def view(self, *extras, workspace=None, cutoff="2024-03-07", issue_from="2024-02-01",
             issue_through="2024-03-01", ages=(0, 7, 30, 35), code=0):
        return self.cli("cash-vintages", workspace or self.w, "--issued-from", issue_from,
                        "--issued-through", issue_through, "--as-of", cutoff, "--days", *ages, *extras, code=code)

    def test_actual_cutoffs_differ_by_invoice_and_future_reversal_cannot_rewrite_them(self):
        pin = self.post(self.w, FIX / "invoice-vintages.json")
        result = self.view("--details", "--expect-head", pin)
        usd, eur = result["cohorts"]
        self.assertEqual((usd["issued_month"], usd["currency"], usd["invoice_count"], usd["face"]),
                         ("2024-02", "USD", 3, "200"))
        actual = [(r["mature_count"], int(r["immature_face"]), int(r["net_cash"]), int(r["net_credit"]),
                   int(r["open"]), Decimal(r["cash_rate_pct"])) for r in usd["horizons"]]
        self.assertEqual(actual, [(3, 0, 30, 30, 140, 15), (3, 0, 90, 30, 80, 45),
                                  (1, 100, 60, 40, 0, 60), (1, 100, 0, 40, 60, 0)])
        self.assertEqual([r["cash_rate_pct"] for r in eur["horizons"]], ["100.000000", None, None, None])
        self.assertEqual(usd["horizons"][-1]["cash_reversed"], "60")
        items = {r["invoice"]: r for r in result["invoices"]}
        self.assertEqual(items["FEB-B"]["horizons"][1]["observed_through"], "2024-03-07")
        self.assertFalse(items["FEB-B"]["horizons"][2]["mature"])
        self.assertNotIn("2024-03-08", json.dumps(result))
        earlier = self.view(cutoff="2024-03-02")
        self.assertEqual(earlier["cohorts"][0]["horizons"][2], usd["horizons"][2])
        later = self.view("--details", cutoff="2024-04-30")
        self.assertEqual(later["cohorts"][0]["horizons"][1], usd["horizons"][1])
        self.assertEqual(later["cohorts"][0]["horizons"][2]["credit_reversed"], "30")
        scoped = self.view("--details", "--customer", "Hawthorn Fixture")
        self.assertNotIn("Linden", json.dumps(scoped))
        self.assertEqual([r["invoice"] for r in scoped["invoices"]], ["FEB-A"])
        self.assertEqual(self.cli("verify", self.w)["head"], pin)

    def test_equal_open_books_with_different_settlement_evidence_and_clean_restore(self):
        events = json.loads((FIX / "invoice-vintages.json").read_bytes())
        pin = self.post(self.w, FIX / "invoice-vintages.json")
        other = self.root / "other"
        self.cli("init", other)
        for row in events:
            if row.get("id") == "CASH-A":
                row["kind"] = "credit_note"
            elif row.get("id") == "NOTE-A":
                row["kind"] = "payment"
        revised = self.root / "reclassified.json"
        revised.write_text(json.dumps(events))
        self.post(other, revised)
        original = self.view("--details")["cohorts"][0]["horizons"][2]
        alternate = self.view(workspace=other)["cohorts"][0]["horizons"][2]
        self.assertEqual(original["open"], alternate["open"])
        self.assertEqual((original["cash_rate_pct"], alternate["cash_rate_pct"]), ("60.000000", "40.000000"))
        backup, restored = self.root / "backup", self.root / "restored"
        self.cli("backup", self.w, backup, "--expect-head", pin)
        self.cli("restore", backup, restored, "--expect-head", pin)
        self.assertEqual(self.view("--details", workspace=restored), self.view("--details"))
        self.view("--expect-head", "0" * 64, workspace=restored, code=1)

    def test_invalid_windows_horizons_and_empty_population(self):
        pin = self.post(self.w, FIX / "invoice-vintages.json")
        for ages in ((0, 0), (-1,), (3651,), tuple(range(13))):
            self.view(ages=ages, code=1)
        self.view(issue_from="2024-03-02", code=1)
        self.view(issue_through="2024-05-01", code=1)
        self.view(issue_from="2024-02-30", code=1)
        self.view("--customer", "Absent", code=1)
        empty = self.view(issue_from="2024-01-01", issue_through="2024-01-31")
        self.assertEqual(empty["cohorts"], [])
        self.assertNotIn("invoices", empty)
        self.assertEqual(self.cli("verify", self.w)["head"], pin)

    def test_detail_paging_keeps_whole_cohort_denominator_and_scope(self):
        pin = self.post(self.w, FIX / "invoice-vintages.json")
        all_items = self.view("--details", "--customer", "Linden Fixture")
        after = []
        seen = []
        for _ in range(3):
            page = self.view("--details", "--limit", 1, "--customer", "Linden Fixture", "--expect-head", pin, *after)
            self.assertEqual(page["cohorts"], all_items["cohorts"])
            seen += page["invoices"]
            after = ["--after-invoice", page["next_after_invoice"]]
        self.assertEqual(seen, all_items["invoices"])
        self.assertIsNone(after[-1])
        self.view("--details", "--customer", "Linden Fixture", "--after-invoice", "FEB-A", code=1)
        self.view("--limit", 1, code=1)
        self.view("--details", "--limit", 501, code=1)

    def test_legacy_claim_journal_pins_and_existing_claim_report(self):
        for step, (command, fixture, key, evidence) in enumerate([
            ("post", "claim-books", "books", "fixture-books"),
            ("claim-intake", "partial-dispute", "notice-07", "fixture-notice"),
            ("post", "claim-followup", "followup", "fixture-review"),
        ]):
            pin = self.post(self.w, FIX / (fixture + ".json"), step, key, evidence, command)
        self.assertEqual(pin, CLAIM_HEAD)
        result = self.view("--expect-head", pin, cutoff="2026-06-08", issue_from="2026-06-01",
                           issue_through="2026-06-01", ages=(4, 5))
        self.assertEqual([r["net_cash"] for r in result["cohorts"][0]["horizons"]], ["100", "20"])
        row = self.cli("dispute-register", self.w, "--as-of", "2026-06-05",
                       "--customer", "Sage Fixture")["invoices"][0]
        self.assertEqual((row["open"], row["excess_claim"]), ("0", "30"))


if __name__ == "__main__":
    unittest.main()
