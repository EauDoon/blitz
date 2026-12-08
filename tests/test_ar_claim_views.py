"""Independent integer-micro-unit tests for the date-scoped dispute register."""
from copy import deepcopy
from decimal import Decimal, localcontext
import json
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_claim_views import exposure, register_view
from ar_events import empty

DAY = "2026-11-30"
SCALE = 10**6


def money(units):
    whole, part = divmod(units, SCALE)
    return Decimal(f"{whole}.{part:06d}")


def micros(value):
    if not isinstance(value, Decimal):
        raise AssertionError("expected exact Decimal value")
    n, d = value.as_integer_ratio()
    total, remainder = divmod(n * SCALE, d)
    if remainder:
        raise AssertionError("unsupported precision")
    return total


def invoice(scope, key, customer="Example", currency="USD", opened=10*SCALE):
    scope["invoices"][key] = {"customer": customer, "currency": currency, "due": DAY, "open": money(opened)}


def dispute(scope, ident, invoice_id, **values):
    scope["disputes"][ident] = {"invoice": invoice_id, "owner": "Review desk", "reason": "Quantity query",
                                "date": DAY, "resolved": None, **values}


class ClaimRegisterTest(unittest.TestCase):
    def test_integer_oracle_across_sources_currencies_and_active_scopes(self):
        rng = random.Random(614955)
        keys = ("open", "held", "outside_claim", "excess_claim")
        for trial in range(40):
            with self.subTest(trial=trial):
                scope = empty()
                expected, totals = {}, {}
                for n in range(50):
                    ident = f"invoice-{n}"
                    customer, currency = ("Example Lime", "Example Limeleaf")[n % 2], ("CAD", "EUR", "USD")[n % 3]
                    opened = rng.choice((0, rng.randrange(1, 10**18)))
                    invoice(scope, ident, customer=customer, currency=currency, opened=opened)
                    state = rng.choice(("none", "legacy", "amount", "resolved"))
                    nominal = None
                    held = excess = 0
                    if state == "legacy":
                        dispute(scope, "case-"+str(n), ident)
                        held = opened
                    elif state == "amount":
                        nominal = rng.randrange(1, 10**18)
                        dispute(scope, "case-"+str(n), ident, claim_amount=money(nominal))
                        held = min(nominal, opened)
                        excess = nominal-held
                    elif state == "resolved":
                        dispute(scope, "case-"+str(n), ident, resolved=DAY, claim_amount=money(1))
                    if not opened and state == "none":
                        continue
                    values = (opened, held, opened-held, excess)
                    expected[ident] = (values, nominal, state in ("legacy", "amount"))
                    sums = totals.setdefault(currency, [0] * len(keys))
                    for i, value in enumerate(values):
                        sums[i] += value
                before = deepcopy(scope)
                with localcontext() as ctx:
                    ctx.prec = 5
                    result = register_view(scope, DAY)
                    self.assertEqual(ctx.prec, 5)
                self.assertEqual(scope, before)
                self.assertEqual([row["invoice"] for row in result["invoices"]], sorted(expected))
                for row in result["invoices"]:
                    values, nominal, active = expected[row["invoice"]]
                    self.assertEqual(tuple(micros(row[k]) for k in keys), values)
                    self.assertEqual(micros(row["nominal"]) if row["nominal"] is not None else None, nominal)
                    self.assertEqual(row["active_dispute"] is not None, active)
                    self.assertEqual(row["needs_claim_review"], values[3] > 0)
                self.assertEqual({c: [micros(r[k]) for k in keys] for c, r in result["by_currency"].items()}, totals)

    def test_all_exposure_shapes_and_zero_balance_flag(self):
        open_amount = Decimal("50.000001")
        self.assertEqual(exposure(open_amount, None), {"scope": "no_claim", "nominal": None, "held": 0,
                                                     "outside_claim": open_amount, "excess_claim": 0})
        self.assertEqual(exposure(open_amount, {}), {"scope": "whole_invoice", "nominal": None, "held": open_amount,
                                                     "outside_claim": 0, "excess_claim": 0})
        self.assertEqual(exposure(open_amount, {"claim_amount": open_amount}),
                         {"scope": "amount", "nominal": open_amount, "held": open_amount,
                          "outside_claim": 0, "excess_claim": 0})
        scope = empty()
        invoice(scope, "settled", opened=0)
        dispute(scope, "case", "settled", claim_amount=Decimal("4.02"))
        row, = register_view(scope, DAY)["invoices"]
        self.assertEqual((row["held"], row["outside_claim"], row["excess_claim"], row["needs_claim_review"]),
                         (0, 0, Decimal("4.02"), True))

    def test_history_order_and_public_fields_exclude_embedded_source(self):
        scope = empty()
        invoice(scope, "settled", opened=0)
        dispute(scope, "A-second", "settled", sequence=9, claim_reference="Notice example", source_sha256="1"*64,
                original_amount=money(6), claim_amount=money(4), claim_document="raw-private-notice",
                amendments=[dict(date=DAY, amount=money(4), reason="Quantity checked", evidence="A-4",
                                 original_source="internal-payload")], resolved=DAY, resolution="Agreed",
                resolution_evidence="Work ticket")
        dispute(scope, "Z-first", "settled", sequence=3, resolved=DAY, resolution="Closed legacy case")
        invoice(scope, "settled-without-case", opened=0)
        row, = register_view(scope, DAY)["invoices"]
        self.assertIsNone(row["active_dispute"])
        self.assertEqual(row["scope"], "no_claim")
        self.assertEqual([case["id"] for case in row["cases"]], ["Z-first", "A-second"])
        case = row["cases"][1]
        self.assertEqual((case["source_sha256"], case["claim_reference"], case["original_amount"], case["claim_amount"]),
                         ("1"*64, "Notice example", money(6), money(4)))
        self.assertEqual((case["resolved"], case["resolution"], case["resolution_evidence"]), (DAY, "Agreed", "Work ticket"))
        self.assertEqual(case["amendments"], [
            {"date": DAY, "amount": money(4), "reason": "Quantity checked", "evidence": "A-4"}])
        for private in ("raw-private-notice", "internal-payload", "claim_document", "original_source"):
            self.assertNotIn(private, json.dumps(row, default=str))

    def test_customer_filter_is_exact_and_keeps_other_case_evidence_private(self):
        scope = empty()
        invoice(scope, "allowed", customer="Example Lime")
        invoice(scope, "sibling-invoice", customer="Example Limeleaf")
        dispute(scope, "private-case", "sibling-invoice", owner="private-owner", source_sha256="b"*64)
        result = register_view(scope, DAY, "Example Lime")
        self.assertEqual(result["customer"], "Example Lime")
        self.assertEqual([row["invoice"] for row in result["invoices"]], ["allowed"])
        self.assertEqual(result["by_currency"]["USD"]["open"], 10)
        payload = json.dumps(result, default=str)
        for private in ("sibling-invoice", "private-case", "private-owner", "Limeleaf", "b"*64):
            self.assertNotIn(private, payload)

    def test_closed_only_receipt_only_unknown_and_empty_customer_semantics(self):
        scope = empty()
        self.assertEqual(register_view(scope, DAY)["invoices"], [])
        invoice(scope, "closed", customer="Settled customer", opened=0)
        scope["receipts"]["advance"] = {"customer": "Advance customer"}
        for customer in ("Settled customer", "Advance customer"):
            self.assertEqual(register_view(scope, DAY, customer)["by_currency"], {})
            self.assertEqual(register_view(scope, DAY, customer)["invoices"], [])
        for customer in ("Other", "", "Settled customer "):
            with self.subTest(customer=customer), self.assertRaises(ValueError):
                register_view(scope, DAY, customer)
        with self.assertRaises(ValueError):
            register_view(scope, "2026-02-30")

    def test_two_active_cases_on_one_invoice_are_not_double_counted(self):
        scope = empty()
        invoice(scope, "I")
        dispute(scope, "D1", "I")
        dispute(scope, "D2", "I", claim_amount=money(5))
        with self.assertRaisesRegex(ValueError, "multiple active disputes"):
            register_view(scope, DAY)


if __name__ == "__main__":
    unittest.main()
