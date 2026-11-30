"""Synthetic installment evidence, historical replay and operator queue contracts."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SETUP = Path(__file__).resolve().parents[1] / "Blitz/setup"
sys.path.insert(0, str(SETUP))
from ar_events import MAX_PROMISE_APPLICATIONS, apply, empty
from ar_journal import FORMAT, ZERO, journal, post, publish_copy


def event(operation, date="2026-05-01", **values):
    return {"type": operation, "date": date, **values}


def invoice(id="I", amount="80"):
    return event("invoice", id=id, customer="Example Keel", currency="USD", amount=amount, due="2026-05-10")


def promise(amount="40"):
    return event("promise", id="P", owner="Desk", invoice="I", amount=amount, due="2026-05-10")


def cash(suffix, amount, date="2026-05-01", kind="payment", invoice_id="I"):
    return [event("receipt", date, id="R"+suffix, kind=kind, customer="Example Keel", currency="USD", amount=amount),
            event("apply", date, id="A"+suffix, invoice=invoice_id, settlement="R"+suffix, amount=amount)]


def kept(date="2026-05-01", **basis):
    return event("promise-outcome", date, promise="P", outcome="kept", **basis)


def replay(events):
    scope = empty()
    for item in events:
        apply(scope, item)
    return scope


class InstallmentEvidenceTest(unittest.TestCase):
    def test_explicit_allocations_can_cover_exact_promise_across_receipts(self):
        events = [invoice(), promise("50.000001"), *cash("1", "30"), *cash("2", "20.000001")]
        scope = replay(events)
        apply(scope, kept(applications=["A2", "A1"]))
        self.assertEqual(scope["promises"]["P"]["outcome"], "kept")
        self.assertEqual(scope["promises"]["P"]["basis"], ["A2", "A1"])
        self.assertEqual(scope["promise_basis"], {"A1": "P", "A2": "P"})
        self.assertEqual(scope["invoices"]["I"]["open"], Decimal("29.999999"))

    def test_citation_shape_duplicates_and_insufficiency_leave_evidence_unclaimed(self):
        scope = replay([invoice(), promise("45.000001"), *cash("1", "25"), *cash("2", "20")])
        original = deepcopy(scope)
        cases = [{"applications": []}, {"applications": "A1"}, {"applications": {"A1": True}},
                 {"applications": ["A1", {}]}, {"applications": ["A1", "missing"]},
                 {"applications": ["A1", "A1"]}, {"applications": ["A1", "A2"]},
                 {"applications": ["A1"] * (MAX_PROMISE_APPLICATIONS + 1)},
                 {"application": "A1", "applications": ["A2"]}, {}]
        for basis in cases:
            with self.subTest(basis=basis), self.assertRaises(ValueError):
                apply(scope, kept(**basis))
            self.assertEqual(scope, original)

    def test_exactly_one_hundred_distinct_small_applications_are_supported(self):
        scope = replay([invoice(), promise("1")])
        ids = []
        for i in range(100):
            for op in cash(str(i), "0.01"):
                apply(scope, op)
            ids.append("A"+str(i))
        apply(scope, kept(applications=ids))
        self.assertEqual(len(scope["promise_basis"]), 100)
        self.assertEqual(scope["invoices"]["I"]["open"], Decimal(79))

    def test_all_cited_evidence_must_qualify_even_when_other_payments_suffice(self):
        for reason in ["credit", "wrong_invoice", "late", "advance", "reversed"]:
            with self.subTest(reason=reason):
                prior = cash("x", "5")
                events = [invoice(), invoice("Other")]
                if reason == "advance":
                    events.append(prior[0])
                events.extend([promise("20"), *cash("1", "20")])
                if reason == "advance":
                    events.append(prior[1])
                else:
                    events.extend(cash("x", "5", date="2026-05-11" if reason == "late" else "2026-05-01",
                                       kind="credit_note" if reason == "credit" else "payment",
                                       invoice_id="Other" if reason == "wrong_invoice" else "I"))
                if reason == "reversed":
                    events.append(event("reverse", application="Ax", reason="Correction"))
                scope = replay(events)
                with self.assertRaises(ValueError):
                    apply(scope, kept(scope["last_date"], applications=["A1", "Ax"]))
                self.assertEqual(scope["promise_basis"], {})
                self.assertIsNone(scope["promises"]["P"]["closed"])

    def test_retained_single_application_journal_replays_with_its_original_head_and_basis(self):
        events = [invoice(), promise(), *cash("", "45"), kept(application="A")]
        head = "cf4250ad8616d75c7345e5d09c9a9c70807980cb53b8909d6497db3a0e97cfc6"
        record = {"revision": 1, "format": FORMAT, "previous": ZERO, "request": "legacy-run",
                  "actor": "Desk", "evidence": "fixture", "source_sha256": None, "events": events, "sha256": head}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger"
            publish_copy(path, [record])
            old = journal(path)
            self.assertEqual(old["head"], head)
            self.assertEqual(old["view"]["promises"]["P"]["basis"], "A")
            self.assertEqual(post(path, 0, "legacy-run", "Desk", "fixture", events)["result"], "replayed")
            changed = [*events[:-1], kept(applications=["A"])]
            with self.assertRaisesRegex(ValueError, "reused"):
                post(path, 0, "legacy-run", "Desk", "fixture", changed)

    def test_each_reversal_requires_new_review_in_a_fresh_process_with_date_scoped_evidence(self):
        events = [invoice(), promise("20"), *cash("1", "10"), *cash("2", "25"),
                  kept(applications=["A1", "A2"])]
        events.extend([
            event("reverse", "2026-05-02", application="A1", reason="Wrong allocation"),
            event("review-promise", "2026-05-03", promise="P", outcome="Second receipt inspected"),
            event("reverse", "2026-05-04", application="A2", reason="Allocation corrected"),
            event("review-promise", "2026-05-05", promise="P", outcome="Owner recorded disposition"),
        ])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger"
            publish_copy(path, [])
            committed = post(path, 0, "installments", "Desk", "fixture", events)

            def queue(date):
                cli = [sys.executable, "-B", str(SETUP / "company.py"), "ar", "queue", str(path), "--as-of", date]
                result = json.loads(subprocess.run(cli, check=True, capture_output=True, text=True).stdout)
                self.assertEqual(result["head"], committed["head"])
                return [row for row in result["items"] if row["case"] == "P"]

            self.assertEqual(queue("2026-05-01"), [])
            first, = queue("2026-05-02")
            self.assertEqual((first["status"], first["remaining_evidence_amount"]), ("review_reversed_evidence", "25"))
            self.assertEqual(first["reversed_applications"], [
                {"application": "A1", "settlement": "R1", "date": "2026-05-02", "amount": "10"}])
            self.assertEqual(queue("2026-05-03"), [])
            second, = queue("2026-05-04")
            self.assertEqual(second["remaining_evidence_amount"], "0")
            self.assertEqual([r["application"] for r in second["reversed_applications"]], ["A1", "A2"])
            self.assertEqual(queue("2026-05-05"), [])
            self.assertEqual([op for op in journal(path)["history"][0]["events"] if op["type"] == "review-promise"],
                             [events[-3], events[-1]])


if __name__ == "__main__":
    unittest.main()
