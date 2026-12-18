"""Public CLI regression for point-in-time open-invoice evidence and gross movement."""
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "ar"]
FIX = ROOT / "Blitz/examples/company"
OLD_HEAD = "50083f9ad4bd3e87c17062a1fbe34eef07a6bd4af19fbb518325d75d23584200"


class OpenItemBridgeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.book = self.root / "book"
        self.run_ar("init", self.book)
        self.opening = FIX / "open-items-opening.json"
        self.closing = FIX / "open-items-closing.json"

    def run_ar(self, *args, code=0):
        result = subprocess.run([*CLI, *map(str, args)], capture_output=True, text=True, timeout=15)
        self.assertEqual((result.returncode, result.stderr), (code, ""), result.stdout)
        return json.loads(result.stdout)

    def post(self, path, revision, request, evidence):
        return self.run_ar("post", self.book, path, "--revision", revision, "--request", request,
                           "--actor", "operator", "--evidence", evidence)

    def bridge(self, opening=None, closing=None, workspace=None, pin=None, code=0):
        args = ["--expect-head", pin] if pin else []
        return self.run_ar("open-item-bridge", workspace or self.book, opening or self.opening,
                           closing or self.closing, *args, code=code)

    def write(self, name, obj):
        path = self.root / name
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path

    def test_previous_payout_head_cutoff_and_pinned_recovery(self):
        self.post(FIX / "ar-operations.json", 0, "practice", "synthetic-books")
        saved = self.run_ar("bank-record", self.book, FIX / "payout-statement.csv", "--payouts",
                            FIX / "processor-payouts.csv", "--decisions", FIX / "payout-decisions.json",
                            "--id", "P1", "--reviewed-on", "2026-04-09", "--revision", 1, "--request",
                            "april-payout", "--actor", "operator", "--evidence", "synthetic-comparison")
        self.assertEqual(saved["head"], OLD_HEAD)
        compared = self.bridge(pin=OLD_HEAD)
        self.assertEqual(compared["opening"]["book_total"], "80")
        self.assertEqual(compared["closing"]["book_total"], "80")
        self.assertEqual(compared["books_overdue"], dict(opening="0", entered="80", left="0",
                                                         increased="0", decreased="0", closing="80"))
        self.assertEqual(compared["opening"]["sha256"], hashlib.sha256(self.opening.read_bytes()).hexdigest())
        self.assertEqual(compared["closing"]["sha256"], hashlib.sha256(self.closing.read_bytes()).hexdigest())
        self.assertEqual(compared["activity_changes"], {"issued": "0", "cash_applied": "-15", "credit_applied": "0",
                                                       "cash_reversed": "15", "credit_reversed": "0"})
        row = compared["invoices"][0]
        self.assertEqual([a["id"] for a in row["activity"]], ["A-103", "A-103"])
        self.assertNotIn("I-201", json.dumps(compared))
        backup, restored = self.root / "backup", self.root / "restored"
        self.run_ar("backup", self.book, backup, "--expect-head", OLD_HEAD)
        self.run_ar("restore", backup, restored, "--expect-head", OLD_HEAD)
        self.assertEqual(self.bridge(workspace=restored, pin=OLD_HEAD), compared)
        self.bridge(pin="0" * 64, code=1)
        self.assertEqual(self.run_ar("verify", self.book)["head"], OLD_HEAD)

    def test_overdue_population_changes_despite_unchanged_totals_and_no_payments(self):
        issued, first, last = "2026-05-01", "2026-05-02", "2026-05-03"
        amount = "60.000001"
        common = dict(customer="Practice", currency="USD")
        events = [dict(type="invoice", date=issued, id=key, amount=amount, due=due, **common)
                  for key, due in [("A", issued), ("B", first)]]
        events.append(dict(events[0], id="Other", currency="EUR"))
        self.post(self.write("events.json", events), 0, "issue", "practice")
        terms = dict(schema_version=1, id="T", date=last, invoice="A", supersedes="A", previous_due=issued,
                     new_due=last, source="Fixture", reason="Agreed extension", **common)
        head = self.run_ar("terms-intake", self.book, self.write("terms.json", terms), "--revision", 1,
                           "--request", "extend", "--actor", "operator", "--evidence", "practice")["head"]

        def snapshot(cutoff, due):
            items = [dict(invoice=key, customer="Practice", due=when, open=amount)
                     for key, when in [("A", due), ("B", first)]]
            return self.write(cutoff + ".json", dict(schema_version=1, as_of=cutoff, currency="USD",
                              source="Fixture", items=items, item_count=2, open_total="120.000002"))

        opening = snapshot(first, issued)
        result = self.bridge(opening, snapshot(last, last), pin=head)
        self.assertEqual(set(result["activity_changes"].values()), {"0"})
        self.assertEqual(result["books_overdue"], dict(opening=amount, entered=amount, increased="0",
                                                       decreased="0", left="-60.000001", closing=amount))
        self.assertEqual([(r["invoice"], r["overdue_transition"], r["opening_overdue"], r["closing_overdue"])
                          for r in result["invoices"]], [("A", "left", amount, "0"), ("B", "entered", "0", amount)])
        stale = self.bridge(opening, snapshot(last, issued), pin=head, code=2)
        self.assertEqual(stale["closing"]["differences"][0]["fields"], ["due"])
        self.assertEqual(stale["books_overdue"], result["books_overdue"])
        self.assertEqual(self.run_ar("verify", self.book)["head"], head)

    def test_zero_net_substitutions_at_either_endpoint_require_item_level_repair(self):
        head = self.post(FIX / "ar-operations.json", 0, "book", "practice")["head"]
        for endpoint, original in (("opening", self.opening), ("closing", self.closing)):
            with self.subTest(endpoint=endpoint):
                source = json.loads(original.read_bytes())
                source["items"][0]["open"], source["items"][1]["open"] = "20", "60"
                source["items"][0]["due"] = "2026-04-03"
                source["items"][1]["customer"] = "Other person"
                path = self.write(endpoint + ".json", source)
                mismatch = self.bridge(**{endpoint: path}, pin=head, code=2)
                point = mismatch[endpoint]
                self.assertEqual(point["extract_minus_books"], "0")
                self.assertEqual([(d["invoice"], d["fields"]) for d in point["differences"]],
                                 [("I-101", ["due", "open"]), ("I-102", ["customer", "open"])])
                source["items"][0]["invoice"] = "Absent"
                extra = self.bridge(**{endpoint: self.write("extra.json", source)}, code=2)
                self.assertEqual([d["fields"] for d in extra[endpoint]["differences"]],
                                 [["only_in_extract"], ["only_in_books"], ["customer", "open"]])
        self.assertEqual(self.bridge(pin=head)["result"], "complete")
        self.assertEqual(self.run_ar("verify", self.book)["head"], head)

    def test_incomparable_or_bad_source_cannot_yield_comparison(self):
        for key, value in (("as_of", "2026-04-02"), ("currency", "EUR"), ("source", "Other export"),
                           ("open_total", "79.999999")):
            with self.subTest(key=key):
                bad = dict(json.loads(self.closing.read_bytes()), **{key: value})
                self.bridge(closing=self.write("other.json", bad), code=1)

    def test_integer_oracle_for_interval_only_invoice_credit_reversal_and_future_entries(self):
        # Values below are millionths. Assemble external controls without using the ledger calculator.
        until = "2026-05-04"
        def event(operation, date, **values):
            return dict(type=operation, date=date, **values)
        def snap(date):
            return dict(schema_version=1, as_of=date, currency="USD", source="Synthetic ERP",
                        items=[], item_count=0, open_total="0")
        first = self.write("empty-first.json", snap("2026-05-01"))
        last = self.write("empty-last.json", snap(until))
        common = dict(customer="Practice", currency="USD")
        events = [
            event("invoice", "2026-05-02", id="Transient", amount="12.000003", due=until, **common),
            event("receipt", "2026-05-02", id="Cash", amount="8.000002", kind="payment", **common),
            event("receipt", "2026-05-02", id="Credit", amount="4.000001", kind="credit_note", **common),
            event("apply", "2026-05-02", id="C1", invoice="Transient", settlement="Credit", amount="4.000001"),
            event("apply", "2026-05-03", id="P1", invoice="Transient", settlement="Cash", amount="8.000002"),
            event("reverse", until, application="C1", reason="Reclassify fixture"),
            event("apply", until, id="C2", invoice="Transient", settlement="Credit", amount="4.000001"),
            event("reverse", "2026-05-05", application="P1", reason="After cutoff"),
        ]
        self.post(self.write("events.json", events), 0, "book", "Synthetic invoice and slips")
        result = self.bridge(first, last)
        row, = result["invoices"]
        self.assertEqual(row["overdue_transition"], "neither")
        self.assertEqual((row["opening"], row["closing"], result["books_net_change"]), ("0", "0", "0"))
        self.assertEqual([(a["id"], a["kind"]) for a in row["activity"]],
                         [("Transient", "issued"), ("C1", "credit_applied"), ("P1", "cash_applied"),
                          ("C1", "credit_reversed"), ("C2", "credit_applied")])
        units = {k: int(Decimal(v) * 1000000) for k, v in result["activity_changes"].items()}
        self.assertEqual(units, dict(issued=12000003, credit_applied=-8000002, cash_applied=-8000002,
                                     credit_reversed=4000001, cash_reversed=0))
        self.assertEqual(sum(units.values()), 0)


if __name__ == "__main__":
    unittest.main()
