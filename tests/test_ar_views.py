"""Exercise the offline AR read models against independently constructed postings."""
from copy import deepcopy
from decimal import Decimal, localcontext
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_views import report, statement, work_queue


def sample():
    return {
        "invoices": {
            "A1": dict(customer="Saffron", currency="USD", issued="2026-01-01", due="2026-01-10",
                       amount=Decimal("90.25"), open=Decimal("62.25")),
            "B1": dict(customer="Indigo", currency="USD", issued="2026-01-01", due="2026-04-01",
                       amount=Decimal("40.00"), open=Decimal("40.00")),
            "A2": dict(customer="Saffron", currency="EUR", issued="2026-02-01", due="2026-03-10",
                       amount=Decimal("15"), open=Decimal("15")),
        },
        "receipts": {
            "R1": dict(kind="payment", customer="Saffron", currency="USD", date="2026-01-09",
                       amount=Decimal(30), unapplied=Decimal(5)),
            "C1": dict(kind="credit_note", customer="Saffron", currency="USD", date="2026-02-01",
                       amount=Decimal(5), unapplied=Decimal(2)),
            "R2": dict(kind="payment", customer="Indigo", currency="EUR", date="2026-02-03",
                       amount=Decimal(8), unapplied=Decimal(8)),
        },
        "applications": {
            "X1": dict(settlement="R1", invoice="A1", date="2026-01-11", amount=Decimal(25), reversed=None),
            "X2": dict(settlement="R1", invoice="A1", date="2026-01-12", amount=Decimal(5), reversed="2026-01-15"),
            "X3": dict(settlement="C1", invoice="A1", date="2026-02-01", amount=Decimal(3), reversed=None),
        },
        "disputes": {}, "promises": {}, "tasks": {}, "closes": {},
    }


CUTOFF = "2026-03-10"


class ReceivablesViewsTest(unittest.TestCase):
    def test_balances_reconcile_each_currency_and_age_separately(self):
        scope = sample()
        original = deepcopy(scope)
        result = report(scope, CUTOFF)
        self.assertEqual(scope, original)
        self.assertEqual(result["by_currency"]["USD"], {
            "invoiced": Decimal("130.25"), "open": Decimal("102.25"), "overdue": Decimal("62.25"),
            "cash_received": 30, "cash_applied": 25, "unapplied_cash": 5,
            "credit_notes": 5, "credit_applied": 3, "unapplied_credit": 2})
        self.assertEqual(result["age_buckets"]["USD"]["31_60"], Decimal("62.25"))
        self.assertEqual(result["age_buckets"]["USD"]["not_due"], 40)
        self.assertEqual(result["age_buckets"]["EUR"]["due_today"], 15)
        self.assertEqual(result["by_currency"]["EUR"]["unapplied_cash"], 8)

    def test_tieout_detects_offsetting_invoice_or_receipt_errors(self):
        scope = sample()
        scope["invoices"]["A1"]["open"] += 1
        scope["invoices"]["B1"]["open"] -= 1
        with self.assertRaisesRegex(ValueError, "invoice balance"):
            report(scope, CUTOFF)
        scope = sample()
        scope["receipts"]["C1"]["unapplied"] = Decimal(3)
        with self.assertRaisesRegex(ValueError, "settlement balance"):
            report(scope, CUTOFF)

    def test_currency_and_customer_mismatch_fail(self):
        for field, bad in (("currency", "CAD"), ("customer", "Indigo")):
            with self.subTest(field=field):
                scope = sample()
                scope["receipts"]["R1"][field] = bad
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    report(scope, CUTOFF)

    def test_statement_identifies_record_dates_and_reversal_without_other_customer(self):
        scope = sample()
        scope["disputes"]["private-case"] = dict(invoice="A1", date=CUTOFF, owner="operator",
                                                  reason="internal note", resolved=None)
        result = statement(scope, CUTOFF, "Saffron")
        payload = json.dumps(result, default=str)
        for hidden in ("Indigo", "B1", "R2", "private-case", "internal note"):
            self.assertNotIn(hidden, payload)
        self.assertEqual(result["by_currency"]["USD"]["open"], Decimal("62.25"))
        self.assertEqual(result["by_currency"]["EUR"]["unapplied_cash"], 0)
        self.assertEqual([(r["date"], r["kind"]) for r in result["document_trail"] if r["id"] == "X2"],
                         [("2026-01-12", "application"), ("2026-01-15", "reversal")])
        reversal = next(r for r in result["document_trail"] if r["kind"] == "reversal")
        self.assertEqual((reversal["invoice"], reversal["settlement"], reversal["amount"]),
                         ("A1", "R1", Decimal(5)))

    def test_unknown_or_unspecified_customer_fails_and_receipt_only_customer_can_review(self):
        scope = sample()
        for name in (None, "", "saffron"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                statement(scope, CUTOFF, name)
        del scope["invoices"]["B1"]
        result = statement(scope, CUTOFF, "Indigo")
        self.assertEqual(result["by_currency"]["EUR"]["unapplied_cash"], 8)
        self.assertEqual(len(result["document_trail"]), 1)

    def test_dispute_holds_work_until_resolved_and_completed_tasks_leave_queue(self):
        scope = sample()
        scope["disputes"]["D"] = dict(invoice="A1", date="2026-02-02", reason="quantity",
                                      owner="Desk North", resolved=None)
        scope["tasks"]["T"] = dict(invoice="A1", date="2026-02-03", due="2026-02-06",
                                   note="review count", owner="Desk South", done=None)
        queue = work_queue(scope, CUTOFF)["items"]
        self.assertEqual([(r["case"], r["status"], r["owner"]) for r in queue],
                         [("D", "resolve_dispute", "Desk North"), ("T", "on_hold", "Desk South")])
        self.assertEqual(queue[-1]["blocking_disputes"], ["D"])
        scope["disputes"]["D"]["resolved"] = CUTOFF
        self.assertEqual(work_queue(scope, CUTOFF)["items"][0]["status"], "overdue")
        scope["tasks"]["T"]["done"] = CUTOFF
        self.assertEqual(work_queue(scope, CUTOFF)["items"][0]["status"], "needs_assignment")

    def test_promise_review_uses_current_open_and_defers_to_a_dispute(self):
        scope = sample()
        scope["promises"]["P"] = dict(invoice="A1", date="2026-02-05", amount=Decimal("7.000001"),
                                      owner="Desk", due="2026-04-01")
        before = deepcopy(scope)
        with localcontext() as ctx:
            ctx.prec = 4
            residual, promise = work_queue(scope, CUTOFF)["items"]
            self.assertEqual(residual["work_amount"], Decimal("55.249999"))
            self.assertEqual(promise["status"], "upcoming")
            self.assertEqual(ctx.prec, 4)
        self.assertEqual(scope, before)
        scope["disputes"]["D"] = dict(invoice="A1", owner="Desk", reason="Fixture", date=CUTOFF,
                                      claim_amount=Decimal(20))
        held = work_queue(scope, CUTOFF)["items"]
        self.assertEqual([r["kind"] for r in held], ["dispute", "claim_residual", "promise"])
        self.assertEqual(held[-1]["status"], "on_hold")
        scope["disputes"]["D"]["resolved"] = CUTOFF
        for balance in ("7.000001", "7", "0"):
            scope["invoices"]["A1"]["open"] = Decimal(balance)
            self.assertEqual([r["kind"] for r in work_queue(scope, CUTOFF)["items"]], ["promise"])
        scope["invoices"]["A1"]["open"] = Decimal("40")
        scope["promises"]["P"].update(closed=CUTOFF, outcome="evidence_reversed", basis="X2")
        self.assertEqual([r["status"] for r in work_queue(scope, CUTOFF)["items"]], ["review_reversed_evidence"])

    def test_due_today_and_overdue_promises_remain_distinct(self):
        scope = sample()
        scope["promises"]["P"] = dict(invoice="A1", date="2026-02-05", amount=Decimal(7),
                                      due=CUTOFF, owner="Desk West", closed=None)
        self.assertEqual(work_queue(scope, CUTOFF)["items"][0]["status"], "due_today")
        scope["promises"]["P"]["due"] = "2026-03-09"
        row = work_queue(scope, CUTOFF)["items"][0]
        self.assertEqual((row["status"], row["promised"]), ("unconfirmed_past_due", 7))
        scope["promises"]["P"].update(closed=CUTOFF, outcome="kept")
        self.assertEqual(work_queue(scope, CUTOFF)["items"][0]["status"], "needs_assignment")
        scope["promises"]["P"].update(outcome="evidence_reversed", basis="X2")
        row = work_queue(scope, CUTOFF)["items"][0]
        self.assertEqual((row["status"], row["basis"]), ("review_reversed_evidence", "X2"))
        scope["promises"]["P"].update(reviewed=CUTOFF, review_outcome="Invoice reassigned")
        queue = work_queue(scope, CUTOFF)["items"]
        self.assertEqual([(r["kind"], r["status"]) for r in queue], [("invoice", "needs_assignment")])

    def test_case_on_settled_invoice_remains_for_reconciliation(self):
        scope = sample()
        scope["invoices"]["A1"]["open"] = Decimal(0)
        scope["tasks"]["T"] = dict(invoice="A1", date="2026-02-01", due="2026-03-09", note="review",
                                   owner="Desk South", done=None)
        self.assertEqual(work_queue(scope, CUTOFF)["items"][0]["status"], "reconcile_closed_balance")

    def test_empty_workspace_produces_empty_reports(self):
        scope = {key: {} for key in sample()}
        self.assertEqual(report(scope, CUTOFF)["by_currency"], {})
        self.assertEqual(work_queue(scope, CUTOFF)["items"], [])


if __name__ == "__main__":
    unittest.main()
