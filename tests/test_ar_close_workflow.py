"""Exercise the evidence-backed close against independent synthetic document controls."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "ar"]
FIX = ROOT / "Blitz/examples/company"
VINTAGE_HEAD = "8b2db98e7d2b466cbafa66c19974dd968131b76e0a6040b6283d93a8185265f4"


class EvidenceClose(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.w = self.root / "books"
        self.cli("init", self.w)
        self.source = FIX / "subledger-close.json"
        self.data = json.loads(self.source.read_bytes())

    def cli(self, *args, code=0):
        p = subprocess.run(CLI + list(map(str, args)), capture_output=True, text=True, timeout=30)
        self.assertEqual((p.returncode, p.stderr), (code, ""), p.stdout)
        return json.loads(p.stdout)

    def write_source(self, obj, name="extract.json"):
        path = self.root / name
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path

    def post(self, events, rev, key, book=None, evidence="books", code=0):
        path = events if isinstance(events, Path) else self.write_source(events, "batch.json")
        return self.cli("post", book or self.w, path, "--revision", rev, "--request", key,
                        "--actor", "operator", "--evidence", evidence, code=code)

    def book_vintages(self):
        self.assertEqual(self.post(FIX / "invoice-vintages.json", 0, "sample")["head"], VINTAGE_HEAD)

    def preview(self, path=None, book=None, code=0):
        return self.cli("close-preview", book or self.w, path or self.source, code=code)

    def record(self, preview, path=None, book=None, ident="CLOSE-09", code=0):
        return self.cli("close-record", book or self.w, path or self.source, "--id", ident,
                        "--revision", preview["revision"], "--expect-head", preview["head"], "--expect-source",
                        preview["source_sha256"], "--request", "freeze-" + ident, "--actor", "reviewer",
                        "--evidence", "local fixture review", code=code)

    def test_freeze_recovery_next_period_and_byte_exact_request_replay(self):
        self.book_vintages()
        raw = b"\xef\xbb\xbf" + self.source.read_bytes().replace(b"\n", b"\r\n")
        path = self.root / "original.json"
        path.write_bytes(raw)
        reviewed = self.preview(path)
        self.assertEqual(reviewed["source_sha256"], sha256(raw).hexdigest())
        self.assertEqual((reviewed["book_item_count"], reviewed["differences"]), (5, []))
        self.assertEqual(reviewed["by_currency"]["EUR"]["books"], dict(open="0", unapplied_cash="0", unapplied_credit="0"))
        committed = self.record(reviewed, path)
        self.assertEqual(self.record(reviewed, path)["result"], "replayed")
        receipt = self.cli("audit", self.w)["closes"]["CLOSE-09"]
        self.assertEqual((receipt["type"], receipt["item_count"], receipt["reviewed_head"]),
                         ("record-subledger-close", 5, VINTAGE_HEAD))
        self.assertNotIn("source_json", receipt)
        event, = self.cli("audit", self.w, "--revision", 2)["batch"]["events"]
        self.assertEqual(event["source_json"].encode("utf-8"), raw)
        pre = self.cli("report", self.w, "--as-of", "2024-03-09")
        reversal = {"type": "reverse", "application": "APP-B", "reason": "Correction to fixture"}
        self.post([dict(reversal, date="2024-03-09")], 2, "backdate", code=1)
        self.assertEqual(self.cli("verify", self.w)["head"], committed["head"])
        later = self.post([dict(reversal, date="2024-03-10")], 2, "later")["head"]
        self.assertEqual(self.record(reviewed, path)["head"], later)
        historical = self.cli("report", self.w, "--as-of", "2024-03-09")
        self.assertEqual((pre["by_currency"], pre["closes"]), (historical["by_currency"], historical["closes"]))
        after = self.cli("report", self.w, "--as-of", "2024-03-10")["by_currency"]["USD"]
        self.assertEqual((after["open"], after["unapplied_cash"]), ("160", "140"))
        prior = self.preview(path, code=2)
        self.assertEqual(prior["differences"], [])
        self.assertEqual(set(prior["date_blockers"]), {"later_dated_events_already_posted", "period_already_closed"})
        backup, restored = self.root / "backup", self.root / "restored"
        self.cli("backup", self.w, backup, "--expect-head", later)
        self.cli("restore", backup, restored, "--expect-head", later)
        self.assertEqual(self.cli("audit", restored, "--revision", 2)["batch"]["events"][0], event)
        self.assertEqual(self.preview(path, restored, code=2), prior)
        self.assertEqual(self.cli("audit", restored)["closes"], historical["closes"])

    def test_offsetting_identity_amount_missing_zero_currency_and_extra_rows_fail(self):
        self.book_vintages()
        cases = []
        wrong_customer = deepcopy(self.data)
        wrong_customer["items"][0]["customer"], wrong_customer["items"][1]["customer"] = (
            wrong_customer["items"][1]["customer"], wrong_customer["items"][0]["customer"])
        cases.append((wrong_customer, ["FEB-A", "FEB-B"]))
        shifted = deepcopy(self.data)
        shifted["items"][0]["outstanding"], shifted["items"][1]["outstanding"] = "59.999999", "30.000001"
        cases.append((shifted, ["FEB-A", "FEB-B"]))
        credits = deepcopy(self.data)
        credits["items"][3]["id"], credits["items"][4]["id"] = credits["items"][4]["id"], credits["items"][3]["id"]
        cases.append((credits, ["CASH-A", "NOTE-B"]))
        missing = deepcopy(self.data)
        del missing["controls"]["EUR"]
        cases.append((missing, ["EUR"]))
        extra = deepcopy(self.data)
        extra["items"][-1]["id"] = "Invented-credit"
        cases.append((extra, ["Invented-credit", "NOTE-B"]))
        for data, ids in cases:
            with self.subTest(ids=ids):
                path = self.write_source(data)
                preview = self.preview(path, code=2)
                self.assertEqual([row.get("id", row.get("currency")) for row in preview["differences"]], ids)
                self.assertFalse(preview["ready_to_close"])
                self.record(preview, path, code=1)
        self.assertEqual(self.cli("verify", self.w)["head"], VINTAGE_HEAD)
        self.assertTrue(self.preview()["ready_to_close"])

    def test_stale_review_and_divergent_same_revision_cannot_be_committed(self):
        self.book_vintages()
        original = self.preview()
        edited = self.root / "whitespace.json"
        edited.write_bytes(self.source.read_bytes() + b"\n")
        self.record(original, edited, code=1)
        alternative = self.root / "parallel"
        self.cli("init", alternative)
        fork = self.post(FIX / "invoice-vintages.json", 0, "sample", alternative, "other fixture basis")["head"]
        self.assertNotEqual(fork, VINTAGE_HEAD)
        self.assertEqual(self.preview(book=alternative)["differences"], [])
        self.record(original, book=alternative, code=1)
        self.assertEqual(self.cli("verify", alternative)["head"], fork)
        pin = self.post([{"type": "task", "id": "Review", "date": "2024-03-08", "due": "2024-03-09",
                          "invoice": "FEB-A", "owner": "Local", "note": "Check item"}], 1, "task")["head"]
        self.record(original, code=1)
        self.record(dict(original, revision=2), code=1)
        self.assertEqual(self.cli("verify", self.w)["head"], pin)
        forged = {"type": "record-subledger-close", "id": "Shortcut", "date": "2024-03-09",
                  "source_json": self.source.read_text(), "source_sha256": original["source_sha256"], "reviewed_head": pin}
        self.post([forged], 2, "shortcut", code=1)
        self.assertEqual(self.record(self.preview())["result"], "committed")

    def test_old_aggregate_close_remains_replayable_and_identifiable(self):
        self.book_vintages()
        close = {"type": "close", "date": self.data["as_of"], "controls": self.data["controls"], "id": "Legacy"}
        head = self.post([close], 1, "legacy")["head"]
        stored = self.cli("audit", self.w)["closes"]["Legacy"]
        self.assertEqual(stored["type"], "close")
        self.assertNotIn("source_sha256", stored)
        checked = self.preview(code=2)
        self.assertEqual((checked["differences"], checked["date_blockers"]), ([], ["period_already_closed"]))
        self.record(checked, ident="duplicate", code=1)
        self.assertEqual(self.cli("verify", self.w)["head"], head)
        vintage = self.cli("cash-vintages", self.w, "--issued-from", "2024-02-01", "--issued-through", "2024-03-01",
                           "--as-of", "2024-03-07", "--days", 30, "--expect-head", head)
        self.assertEqual(vintage["cohorts"][0]["horizons"][0]["cash_rate_pct"], "60.000000")

    def test_independent_integer_ledger_comparator_across_receipt_kinds_and_reversals(self):
        def money(units):
            return f"{units // 1000000}.{units % 1000000:06d}"
        rng = random.Random(90370)
        events, items, totals = [], [], {}
        def add(operation, **row):
            events.append(dict(type=operation, date="2024-03-01", **row))
        for i in range(16):
            currency = ("CHF", "USD", "CAD")[i % 3]
            customer = "Participant-" + str(i % 4)
            face = rng.randrange(9000000, 18000000)
            cash = rng.randrange(100, 6000000)
            credit = rng.randrange(100, 2000000)
            applied_cash = rng.randrange(1, cash)
            applied_credit = rng.randrange(1, credit)
            inv, rec, note = (p + str(i) for p in ("Invoice-", "Receipt-", "Credit-"))
            shared = {"customer": customer, "currency": currency}
            add("invoice", id=inv, due="2024-03-10", amount=money(face), **shared)
            add("receipt", kind="payment", id=rec, amount=money(cash), **shared)
            add("receipt", kind="credit_note", id=note, amount=money(credit), **shared)
            add("apply", id="A" + str(i), settlement=rec, invoice=inv, amount=money(applied_cash))
            add("apply", id="B" + str(i), settlement=note, invoice=inv, amount=money(applied_credit))
            if i % 3 == 0:
                add("reverse", application="A" + str(i), reason="Fixture correction")
                applied_cash = 0
            columns = totals.setdefault(currency, dict(open=0, unapplied_cash=0, unapplied_credit=0))
            for ident, kind, column, size in [(inv,"invoice","open",face-applied_cash-applied_credit),
                                             (rec,"payment","unapplied_cash",cash-applied_cash),
                                             (note,"credit_note","unapplied_credit",credit-applied_credit)]:
                items.append(dict(id=ident, kind=kind, outstanding=money(size), **shared))
                columns[column] += size
        self.post(events, 0, "oracle")
        data = dict(schema_version=1, source="Independent fixture totals", as_of="2024-03-03", item_count=len(items),
                    controls={c: {k: money(v) for k,v in values.items()} for c,values in totals.items()}, items=items)
        path = self.write_source(data)
        preview = self.preview(path)
        self.assertEqual((preview["book_item_count"], preview["differences"]), (48, []))
        self.record(preview, path)
        self.assertEqual(self.cli("audit", self.w)["closes"]["CLOSE-09"]["item_count"], 48)


if __name__ == "__main__":
    unittest.main()
