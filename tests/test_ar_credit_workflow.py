"""Drive the invoice ceiling through the public CLI on disposable, synthetic books."""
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
ACCOUNT = "Hawthorn Fixture"
WHEN = "2024-03-10"


def invoice(ident, amount, customer=ACCOUNT, currency="USD", date=WHEN):
    return dict(type="invoice", id=ident, amount=amount, customer=customer, currency=currency, date=date, due=date)


def policy(ident, value, previous=None, date=WHEN, **changes):
    return dict(dict(schema_version=1, id=ident, customer=ACCOUNT, currency="USD", action="set",
                     limit=value, supersedes=previous, date=date, source="Fixture register", reason="Test decision"),
                **changes)


class CreditWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.w = self.root / "books"
        self.state = self.cli("init", self.w)

    def cli(self, *args, code=0):
        result = subprocess.run(CLI + list(map(str, args)), capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, result.stderr), (code, ""), result.stdout)
        return json.loads(result.stdout)

    def write(self, action, body, key, code=0, revision=None):
        if isinstance(body, Path):
            path = body
        else:
            path = self.root / "input.json"
            path.write_text(json.dumps(body), encoding="utf-8")
        revision = self.state["revision"] if revision is None else revision
        result = self.cli(action, self.w, path, "--revision", revision, "--request", key,
                          "--actor", "operator", "--evidence", "books", code=code)
        if code:
            self.assertEqual(self.cli("verify", self.w)["head"], self.state["head"])
        else:
            self.state = result
        return result

    def register(self, when=WHEN, book=None, customer=ACCOUNT):
        return self.cli("credit-register", book or self.w, "--as-of", when, "--customer", customer)["accounts"]

    def test_scope_atomicity_cash_credit_reversal_and_restored_overage(self):
        self.write("post", [invoice("old", "80")], "opening")
        self.write("credit-intake", policy("P", "100"), "set")
        self.write("post", [invoice("partial", "15"), invoice("second", "15")], "pair", code=1)
        # Other customers and currencies share neither the ceiling nor the open exposure.
        self.write("post", [invoice("other", "900", customer="Other"), invoice("eu", "900", currency="EUR")], "others")
        receipts = [dict(type="receipt", id=i, kind=k, amount=a, date=WHEN, customer=ACCOUNT, currency="USD")
                    for i, k, a in (("R", "payment", "20"), ("C", "credit_note", "5.000001"))]
        self.write("post", receipts, "cash-credit")
        self.write("post", [invoice("too-much", "20.000001")], "reject", code=1)
        allocations = [dict(type="apply", id=i, date=WHEN, invoice="old", settlement=settlement, amount=value)
                       for i, settlement, value in (("AR", "R", "20"), ("AC", "C", "5.000001"))]
        self.write("post", allocations + [invoice("at-cap", "45.000001")], "apply-issue")
        snapshot, = self.register()
        self.assertEqual(tuple(Decimal(snapshot[k]) for k in ("open", "available", "over_limit")), (100, 0, 0))

        later = "2024-03-11"
        self.write("post", [dict(type="reverse", date=later, application="AC", reason="Fixture correction")], "reverse")
        self.write("post", [invoice("cannot", "0.000001", date=later)], "over", code=1)
        row, = self.register(later)
        self.assertEqual((Decimal(row["open"]), Decimal(row["over_limit"])), (Decimal("105.000001"), Decimal("5.000001")))
        # Independent integer oracle counts issued faces and the sole active allocation.
        self.assertEqual(int(Decimal(row["open"]) * 1_000_000), 80_000_000 + 45_000_001 - 20_000_000)
        self.assertEqual(self.register(), [snapshot])
        backup, restored = self.root / "backup", self.root / "fresh"
        head = self.state["head"]
        self.cli("backup", self.w, backup, "--expect-head", head)
        self.cli("restore", backup, restored, "--expect-head", head)
        for cutoff in (WHEN, later):
            self.assertEqual(self.register(cutoff, restored), self.register(cutoff))
        self.assertEqual(self.cli("verify", restored)["head"], head)

    def test_zero_ceiling_below_existing_then_release_and_reinstate(self):
        self.write("post", [invoice("old", "11.000003")], "opening")
        first = policy("one", "0")
        self.write("credit-intake", first, "lock")
        row, = self.register()
        self.assertEqual((row["available"], row["over_limit"]), ("0", "11.000003"))
        first_event = self.cli("audit", self.w, "--revision", 2)["batch"]["events"][0]
        self.assertEqual(sha256(first_event["source_json"].encode()).hexdigest(), row["history"][0]["source_sha256"])
        self.write("post", [dict(first_event, id="forge")], "generic", code=1)
        self.write("credit-intake", policy("duplicate", "14"), "missing-ancestor", code=1)
        self.write("credit-intake", policy("foreign", None, "one", action="release", currency="GBP"), "foreign", code=1)
        self.write("credit-intake", policy("two", "14", "one"), "raise")
        self.write("credit-intake", policy("stale", None, "one", action="release"), "stale", code=1)
        release = policy("three", None, "two", action="release")
        self.write("credit-intake", release, "allow")
        self.write("credit-intake", policy("invalid", None, "three", action="release"), "repeat", code=1)
        self.write("post", [invoice("released", "200")], "unlimited")
        row, = self.register()
        self.assertEqual((row["status"], row["open"], row["available"], row["over_limit"]),
                         ("released", "211.000003", None, None))
        self.assertEqual([p["id"] for p in row["history"]], ["one", "two", "three"])
        self.write("credit-intake", policy("four", "212", "three"), "reinstate")
        self.assertEqual(self.write("credit-intake", release, "allow", revision=3)["result"], "replayed")
        self.write("credit-intake", dict(first, reason="Altered paper"), "lock", code=1)
        self.write("post", [invoice("room", "0.999997")], "room")
        self.write("post", [invoice("beyond", "0.000001")], "past", code=1)

    def test_previous_certified_close_retains_original_digests_and_blocks_backdating(self):
        self.write("post", FIX / "invoice-vintages.json", "sample")
        self.assertEqual(self.state["head"], "8b2db98e7d2b466cbafa66c19974dd968131b76e0a6040b6283d93a8185265f4")
        extract = FIX / "subledger-close.json"
        review = self.cli("close-preview", self.w, extract)
        self.state = self.cli("close-record", self.w, extract, "--id", "MAR-09", "--expect-source",
                              review["source_sha256"], "--expect-head", review["head"], "--revision", 1,
                              "--request", "close-march", "--actor", "reviewer", "--evidence", "fixture-comparison")
        self.assertEqual(self.state["head"], "f36cae97cd014a1ca440faf8b60fd67566bf72d60b411fa02e066552f6619ad4")
        self.write("credit-intake", policy("late", "75", date="2024-03-09"), "old", code=1)
        self.write("credit-intake", FIX / "account-ceiling.json", "new")
        row, = self.register()
        self.assertEqual((row["open"], row["available"], row["limit"]), ("60", "15", "75"))
        self.assertEqual(self.register("2024-03-09"), [])
        self.assertEqual(self.register(customer="Other"), [])
        self.write("post", [invoice("equal", "15")], "boundary")
        self.write("post", [invoice("one-micro", "0.000001")], "reject", code=1)

    def test_accepting_existing_advice_releases_capacity_once(self):
        account = "Juniper Fixture"
        self.write("post", FIX / "ar-operations.json", "seed")
        self.write("credit-intake", policy("P", "80", date="2026-04-09", customer=account), "cap")
        self.write("intake", FIX / "remittance-advice.json", "stage")
        self.write("post", [invoice("too-early", "1", customer=account, date="2026-04-09")], "stage-only", code=1)
        self.write("post", FIX / "remittance-decisions.json", "accept")
        self.assertEqual(self.register("2026-04-10", customer=account)[0]["available"], "25")
        self.write("post", [invoice("use-room", "25", customer=account, date="2026-04-10")], "use")
        self.write("post", [invoice("no-double", "0.000001", customer=account, date="2026-04-10")], "again", code=1)
