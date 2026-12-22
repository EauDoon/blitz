"""Exercise the operator CLI and durable AR workflow in isolated directories."""
import concurrent.futures
import copy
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
FIXTURES = ROOT / "Blitz/examples/company"
SCENARIO = json.loads((FIXTURES / "ar-operations.json").read_text())


class ARWorkflow(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "operations"
        self.call("init", self.folder)

    def call(self, *args, good=True):
        process = subprocess.run(CLI + list(map(str, args)), capture_output=True, text=True, timeout=10)
        self.assertEqual(process.returncode, 0 if good else 1, (process.stdout, process.stderr))
        self.assertEqual(process.stderr, "")
        return json.loads(process.stdout)

    def args(self, file, revision, request):
        return (self.folder, file, "--request", request, "--revision", revision,
                "--actor", "fixture-operator", "--evidence", "synthetic-run-01")

    def post(self, ops, revision=0, request="batch", good=True):
        file = self.root / "batch.json"
        file.write_text(json.dumps(ops))
        return self.call("post", *self.args(file, revision, request), good=good)

    def view(self, date):
        return self.call("report", self.folder, "--as-of", date)

    def test_queue_handoff_preserves_other_owners_holds_and_unassigned_amounts(self):
        batch = copy.deepcopy(SCENARIO[:9])
        batch[6]["owner"], batch[7]["owner"] = "North", "South"
        self.post(batch)
        args = ("queue", self.folder, "--as-of", "2026-04-04")
        baseline = self.call(*args)
        result = self.call(*args, "--owner", "South", "--by-invoice")
        self.assertEqual(result["owner"], "South")
        self.assertEqual(result["by_currency"], {"EUR": {"case_count": 1, "invoice_count": 1, "open": "90"}})
        case, = result["invoices"][0]["cases"]
        self.assertEqual((case["status"], case["blocking_disputes"]), ("on_hold", ["D-201"]))
        self.assertEqual(self.call(*args, "--owner", "south")["items"], [])
        self.assertEqual([row["kind"] for row in self.call(*args, "--unassigned")["items"]],
                         ["invoice", "promise_residual"])
        self.call(*args, "--owner", " ", good=False)
        self.assertEqual(self.call(*args), baseline)

    def test_company_drafts_leave_journal_and_backup_readable(self):
        self.post(SCENARIO)
        before = self.view("2026-04-06")
        backup = self.root / "backup"
        self.call("backup", self.folder, backup, "--expect-head", before["head"])

        def draft(path):
            return subprocess.run(CLI[:-1] + ["init", "--out", str(path), "--name", "Example",
                                              "--owner", "Practice lead"],
                                  capture_output=True, text=True, timeout=10)

        for books in (self.folder, backup):
            with self.subTest(books=books.name):
                result = draft(books / "plan")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("existing AR workspace", json.loads(result.stdout)["errors"][0])
                self.assertFalse((books / "plan").exists())
                self.assertEqual(self.call("report", books, "--as-of", "2026-04-06"), before)
        self.assertEqual(draft(self.root / "plan").returncode, 0)
        self.assertEqual(self.view("2026-04-06"), before)

    def test_overdue_balance_outside_a_later_promise_is_visible_until_assigned(self):
        self.post([dict(SCENARIO[0], amount="100.000001"),
                   dict(SCENARIO[8], date="2026-04-02", amount="40"),
                   dict(SCENARIO[7], invoice="I-101", date="2026-04-04"),
                   dict(SCENARIO[15], date="2026-04-05")])

        def queue(date):
            return self.call("queue", self.folder, "--as-of", date)["items"]

        self.assertEqual([row["kind"] for row in queue("2026-04-02")], ["promise"])
        residual, promise = queue("2026-04-03")
        self.assertEqual((residual["kind"], residual["status"], residual["owner"], residual["due"]),
                         ("promise_residual", "review_outside_promise", None, "2026-04-02"))
        self.assertEqual((residual["work_amount"], residual["open"], residual["case"]),
                         ("60.000001", "100.000001", "P-101"))
        self.assertEqual((promise["status"], promise["promised"]), ("upcoming", "40"))
        self.assertEqual({row["kind"] for row in queue("2026-04-04")}, {"task", "promise"})
        self.assertEqual(queue("2026-04-05"), [residual, promise])
        self.assertEqual(self.view("2026-04-05")["by_currency"]["USD"]["open"], "100.000001")

    def test_invoice_queue_counts_each_balance_once_and_keeps_all_work(self):
        receipt = self.post(SCENARIO)
        args = ("queue", self.folder, "--as-of", "2026-04-04")
        rows = self.call(*args)["items"]
        self.assertEqual(len(rows), 5)
        grouped = self.call(*args, "--by-invoice")
        self.assertEqual(grouped["by_currency"], {
            "EUR": {"invoice_count": 1, "case_count": 2, "open": "90"},
            "USD": {"invoice_count": 2, "case_count": 3, "open": "80"}})
        self.assertEqual([r["invoice"] for r in grouped["invoices"]], ["I-201", "I-102", "I-101"])
        for row in grouped["invoices"]:
            shared = {k: row[k] for k in ("invoice", "customer", "currency", "open")}
            self.assertTrue(all(shared.keys().isdisjoint(c) for c in row["cases"]))
            self.assertEqual([{**shared, **case} for case in row["cases"]],
                             [r for r in rows if r["invoice"] == row["invoice"]])
        empty = self.call("queue", self.folder, "--as-of", "2026-04-01", "--by-invoice")
        self.assertEqual((empty["invoices"], empty["by_currency"]), ([], {}))
        self.assertEqual(self.call("verify", self.folder)["head"], receipt["head"])

    def test_invoice_queue_includes_zero_balance_reconciliation_and_excludes_idle_open(self):
        self.post([dict(SCENARIO[0], amount="20.000001"), dict(SCENARIO[1], due="2026-05-01"),
                   SCENARIO[3], dict(SCENARIO[7], invoice="I-101", date="2026-04-02"),
                   dict(SCENARIO[4], amount="20.000001")])
        queue = self.call("queue", self.folder, "--as-of", "2026-04-04", "--by-invoice")
        self.assertEqual(queue["by_currency"]["USD"]["open"], "0")
        self.assertEqual(len(queue["invoices"]), 1)
        self.assertEqual(queue["invoices"][0]["cases"][0]["status"], "reconcile_closed_balance")

    def test_full_workflow_across_processes_and_close(self):
        first = self.post(SCENARIO[:13])
        self.assertEqual(first["events"], 13)
        closed = self.view("2026-04-06")
        self.assertEqual(closed["by_currency"]["USD"]["open"], "65")
        self.assertEqual(closed["closes"]["APR-06"]["controls"]["USD"]["unapplied_cash"], "10")
        q = self.call("queue", self.folder, "--as-of", "2026-04-06")["items"]
        self.assertEqual({r["status"] for r in q}, {"on_hold", "resolve_dispute", "needs_assignment"})
        self.assertEqual(next(r for r in q if r["case"] == "T-201")["blocking_disputes"], ["D-201"])
        prohibited = dict(SCENARIO[13], date="2026-04-06")
        self.assertIn("closed period", str(self.post([prohibited], 1, "late", False)))
        self.post(SCENARIO[13:16], 1, "correction")
        self.assertEqual(self.view("2026-04-06")["by_currency"], closed["by_currency"])
        q = self.call("queue", self.folder, "--as-of", "2026-04-07")["items"]
        self.assertIn("review_reversed_evidence", {r["status"] for r in q})
        self.post(SCENARIO[16:], 2, "review")
        q = self.call("queue", self.folder, "--as-of", "2026-04-08")["items"]
        self.assertEqual({r["status"] for r in q}, {"needs_assignment"})
        after = self.view("2026-04-08")
        self.assertEqual((after["by_currency"]["USD"]["open"], after["by_currency"]["USD"]["unapplied_cash"]),
                         ("80", "25"))
        self.assertEqual(closed["closes"], after["closes"])
        statement = self.call("statement", self.folder, "--customer", "Juniper Fixture", "--as-of", "2026-04-08")
        self.assertEqual(set(statement["by_currency"]), {"USD"})
        self.assertIn("reversal", {r["kind"] for r in statement["document_trail"]})
        self.assertNotIn("reviewer", str(statement))
        self.assertNotIn("Alder Fixture", str(statement))

    def test_invalid_batch_has_no_partial_financial_or_case_effect(self):
        head = self.post(SCENARIO[:5])
        invalid = [dict(SCENARIO[5], amount="41"), dict(SCENARIO[5], invoice="I-201"),
                   dict(SCENARIO[5], settlement="missing"), dict(SCENARIO[5], amount="1e2"),
                   dict(SCENARIO[5], currency="USD"), dict(SCENARIO[5], invoice="I-101", amount="61")]
        for event in invalid:
            with self.subTest(event=event):
                self.post([dict(SCENARIO[8], date="2026-04-02"), event], 1, "bad", False)
        self.assertEqual(self.call("verify", self.folder)["head"], head["head"])
        wrong = copy.deepcopy(SCENARIO[5:13])
        wrong[-1]["controls"]["USD"]["open"] = "64"
        self.assertIn("control mismatch", str(self.post(wrong, 1, "wrong-close", False)))
        self.assertEqual(self.call("verify", self.folder)["head"], head["head"])

    def test_reversed_or_historical_payments_cannot_prove_a_new_promise(self):
        self.post([*SCENARIO[:8], dict(SCENARIO[8], amount="5")])
        case = dict(SCENARIO[11], date="2026-04-04", application="later")
        app = dict(SCENARIO[4], date="2026-04-04", id="later", amount="5")
        self.post([app, case], 1, "old-receipt", False)
        new_promise = dict(SCENARIO[8], id="another", invoice="I-102", amount="3", date="2026-04-05")
        app = dict(SCENARIO[10], id="same-day-app", invoice="I-102", amount="5")
        old_same_day = dict(SCENARIO[11], promise="another", application="same-day-app")
        self.post([SCENARIO[9], app, new_promise, old_same_day], 1, "already-applied", False)
        self.post([SCENARIO[9], new_promise, app, old_same_day], 1, "already-received", False)
        reversal = dict(SCENARIO[13], date="2026-04-05")
        self.post([*SCENARIO[9:11], reversal, SCENARIO[11]], 1, "reversed", False)
        self.post(SCENARIO[9:12], 1, "valid")

    def test_migration_as_of_parity_and_provenance(self):
        file = FIXTURES / "receivables.json"
        raw = file.read_bytes()
        self.call("migrate", *self.args(file, 0, "legacy"))
        for date in ("2025-12-31", "2026-02-10", "2026-03-01", "2026-03-15"):
            process = subprocess.run(CLI[:-1] + ["receivables", str(file), "--as-of", date],
                                     capture_output=True, text=True, check=True)
            v1 = json.loads(process.stdout)
            v2 = self.view(date)
            for curr in v1["by_currency"]:
                self.assertEqual({k: Decimal(v) for k, v in v1["by_currency"][curr].items()},
                                 {k: Decimal(v) for k, v in v2["by_currency"][curr].items()})
            self.assertEqual(set(v2["by_currency"]), set(v1["by_currency"]))
        audit = self.call("audit", self.folder, "--revision", 1)
        self.assertEqual(audit["batch"]["source_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(file.read_bytes(), raw)
        self.assertEqual(self.call("migrate", *self.args(file, 0, "legacy"))["result"], "replayed")
        self.call("migrate", *self.args(file, 1, "second"), good=False)

    def test_backup_restore_and_lost_response(self):
        record = self.post(SCENARIO)
        self.assertEqual(self.post(SCENARIO)["result"], "replayed")
        self.post(SCENARIO[:-1], good=False)
        backup = self.root / "backup"
        restored = self.root / "restored"
        self.call("backup", self.folder, backup, "--expect-head", record["head"])
        saved = self.call("restore", backup, restored, "--expect-head", record["head"])
        self.assertEqual(saved["head"], record["head"])
        self.assertEqual(self.view("2026-04-08"), self.call("report", restored, "--as-of", "2026-04-08"))
        self.call("restore", backup, restored, "--expect-head", record["head"], good=False)

    def test_two_operators_same_revision(self):
        file = self.root / "race.json"
        file.write_text(json.dumps(SCENARIO[:1]))
        def race(req):
            return subprocess.run(CLI + list(map(str, ("post", *self.args(file, 0, req)))),
                                  text=True, capture_output=True, timeout=10)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            first, second = list(pool.map(race, ["first", "second"]))
        self.assertEqual(sorted([first.returncode, second.returncode]), [0, 1])
        self.assertEqual(self.call("verify", self.folder)["events"], 1)
        winner = self.call("audit", self.folder)["batches"][0]["request"]
        self.assertEqual(json.loads(race(winner).stdout)["result"], "replayed")


if __name__ == "__main__":
    unittest.main()
