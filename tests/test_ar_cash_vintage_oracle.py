"""Independent integer ledger oracle for issue-month cash vintages."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_vintages import vintages

SCALE = 1_000_000
MONEY = ("mature_face", "immature_face", "cash_applied", "cash_reversed", "credit_applied",
         "credit_reversed", "net_cash", "net_credit", "open")


def decimal_units(units):
    whole, remainder = divmod(units, SCALE)
    return Decimal(f"{whole}.{remainder:06d}")


def micro_units(number):
    if type(number) not in (Decimal, int):
        raise AssertionError(f"expected exact number, got {type(number).__name__}")
    numerator, denominator = number.as_integer_ratio()
    value, remainder = divmod(numerator * SCALE, denominator)
    if remainder:
        raise AssertionError("amount exceeds six fractional places")
    return value


def rate(cash, face):
    if face == 0:
        return None
    quotient, remainder = divmod(cash * 100 * SCALE, face)
    if 2 * remainder > face or (2 * remainder == face and quotient % 2):
        quotient += 1
    return decimal_units(quotient)


@dataclass(frozen=True)
class Invoice:
    id: str
    issued: date
    currency: str
    customer: str
    face: int


@dataclass(frozen=True)
class Payment:
    id: str
    invoice: str
    kind: str
    amount: int
    applied: date
    reversed: date | None = None


def runtime_scope(invoices, payments, through=date.max):
    """Create a replay-shaped scope; through may deliberately include facts after the requested cutoff."""
    scope = {"invoices": {}, "receipts": {}, "applications": {}}
    timeline = []
    for inv in invoices:
        timeline.append((inv.issued, 0, inv.id, inv))
    for payment in payments:
        timeline.append((payment.applied, 1, payment.id, payment))
        if payment.reversed is not None:
            timeline.append((payment.reversed, 2, payment.id, payment))
    for seq, (when, op, ident, obj) in enumerate(sorted(timeline), 1):
        if when > through:
            break
        if op == 0:
            face = decimal_units(obj.face)
            scope["invoices"][ident] = {"id": ident, "issued": when.isoformat(), "date": when.isoformat(),
                                        "amount": face, "open": face, "currency": obj.currency,
                                        "customer": obj.customer, "due": (when + timedelta(days=30)).isoformat(),
                                        "sequence": seq}
            continue
        face = decimal_units(obj.amount)
        inv = scope["invoices"][obj.invoice]
        if op == 1:
            settlement = "receipt-" + ident
            scope["receipts"][settlement] = {"id": settlement, "date": when.isoformat(), "currency": inv["currency"],
                                              "customer": inv["customer"], "amount": face, "unapplied": Decimal(0),
                                              "kind": obj.kind, "sequence": 2*seq}
            scope["applications"][ident] = {"id": ident, "date": when.isoformat(), "invoice": obj.invoice,
                                          "settlement": settlement, "amount": face, "sequence": 2*seq + 1,
                                          "reversed": None}
            inv["open"] -= face
        else:
            app = scope["applications"][ident]
            app.update(reversed=when.isoformat(), reversal_sequence=2*seq + 1)
            scope["receipts"][app["settlement"]]["unapplied"] += face
            inv["open"] += face
    return scope


def oracle(invoices, payments, begin, end, cutoff, ages, customer):
    """Expand signed movements, then sum the mature invoices at each invoice's own age."""
    cohorts = defaultdict(list)
    for inv in invoices:
        if begin <= inv.issued <= min(cutoff, end) and customer in (None, inv.customer):
            cohorts[(inv.issued.strftime("%Y-%m"), inv.currency)].append(inv)
    movements = defaultdict(list)
    for p in payments:
        kind = "cash" if p.kind == "payment" else "credit"
        movements[p.invoice].append((p.applied, kind + "_applied", p.amount))
        if p.reversed is not None:
            movements[p.invoice].append((p.reversed, kind + "_reversed", p.amount))
    expected = {}
    for key, group in cohorts.items():
        horizons = {}
        for days in ages:
            row = dict.fromkeys(MONEY, 0)
            row.update(mature_count=0, immature_count=0)
            for inv in group:
                end_of_age = inv.issued + timedelta(days=days)
                if end_of_age > cutoff:
                    row["immature_count"] += 1
                    row["immature_face"] += inv.face
                    continue
                row["mature_count"] += 1
                row["mature_face"] += inv.face
                for when, kind, amount in movements[inv.id]:
                    if when <= end_of_age:
                        row[kind] += amount
            row["net_cash"] = row["cash_applied"] - row["cash_reversed"]
            row["net_credit"] = row["credit_applied"] - row["credit_reversed"]
            row["open"] = row["mature_face"] - row["net_cash"] - row["net_credit"]
            row["cash_rate_pct"] = rate(row["net_cash"], row["mature_face"])
            horizons[days] = row
        expected[key] = len(group), sum(inv.face for inv in group), horizons
    return expected


class CashVintageOracleTest(unittest.TestCase):
    def check(self, invoices, payments, begin, end, cutoff, ages, customer=None, full=False, details=False):
        scope = runtime_scope(invoices, payments, date.max if full else cutoff)
        report = vintages(scope, begin.isoformat(), end.isoformat(), cutoff.isoformat(), ages,
                          customer=customer, details=details)
        expected = oracle(invoices, payments, begin, end, cutoff, ages, customer)
        rows = {(r["issued_month"], r["currency"]): r for r in report["cohorts"]}
        self.assertEqual(len(rows), len(report["cohorts"]))
        self.assertEqual(set(rows), set(expected))
        for key, (count, face, wanted) in expected.items():
            got = rows[key]
            self.assertEqual((got["invoice_count"], micro_units(got["face"])), (count, face))
            horizons = {h["days"]: h for h in got["horizons"]}
            self.assertEqual(len(horizons), len(got["horizons"]))
            self.assertEqual(set(horizons), set(wanted))
            for age, target in wanted.items():
                with self.subTest(cohort=key, days=age):
                    h = horizons[age]
                    self.assertEqual((h["mature_count"], h["immature_count"]),
                                     (target["mature_count"], target["immature_count"]))
                    self.assertEqual([micro_units(h[k]) for k in MONEY], [target[k] for k in MONEY])
                    self.assertEqual(h["cash_rate_pct"], target["cash_rate_pct"])
                    if target["cash_rate_pct"] is not None:
                        self.assertIsInstance(h["cash_rate_pct"], Decimal)
        return rows

    def test_seeded_multi_currency_maturity_and_signed_movement_replay(self):
        rng = random.Random(810271)
        origin = date(2028, 1, 1)
        for trial in range(20):
            invoices, payments = [], []
            for i in range(48):
                issued = origin + timedelta(days=rng.randrange(125))
                inv = Invoice(f"I{i}", issued, ("USD", "EUR", "CAD")[i%3],
                              ("Synthetic Birch", "Synthetic Birchleaf")[i%2], rng.randrange(10**7, 10**15))
                invoices.append(inv)
                budget = inv.face
                # Includes untouched invoices, partial cash, credits, and later/same-day reversals.
                for j in range(rng.randrange(5)):
                    amount = rng.randint(1, max(1, budget//2))
                    budget -= amount
                    when = issued + timedelta(days=rng.choice((0, 1, 7, 30, 60, 90)))
                    reversal = when + timedelta(days=rng.choice((0, 1, 22, 50))) if rng.random() < .4 else None
                    payments.append(Payment(f"A{i}-{j}", inv.id, rng.choice(("payment", "credit_note")),
                                            amount, when, reversal))
            begin, end, cutoff = origin + timedelta(days=5), origin + timedelta(days=100), origin + timedelta(days=110)
            for customer in (None, "Synthetic Birch"):
                with self.subTest(trial=trial, customer=customer):
                    projected = self.check(invoices, payments, begin, end, cutoff, [0, 7, 30, 90], customer)
                    full = self.check(invoices, payments, begin, end, cutoff, [0, 7, 30, 90], customer, full=True)
                    self.assertEqual(projected, full)

    def test_same_day_reversal_future_reversal_and_untouched_denominator(self):
        issued = date(2028, 2, 29)
        day1, day2 = issued + timedelta(days=1), issued + timedelta(days=2)
        invoices = [Invoice("I1", issued, "USD", "A", 100*SCALE), Invoice("I2", issued, "USD", "A", 50*SCALE),
                    Invoice("I3", day1, "USD", "A", 25*SCALE)]
        payments = [Payment("cash", "I1", "payment", 50*SCALE, issued, day2),
                    Payment("credit", "I1", "credit_note", 10*SCALE, issued, issued)]
        feb = self.check(invoices, payments, issued, day1, day1, [0, 1, 2], full=True, details=True)["2028-02", "USD"]
        by_age = {h["days"]: h for h in feb["horizons"]}
        self.assertEqual(by_age[0]["cash_rate_pct"], Decimal("33.333333"))
        self.assertEqual((by_age[0]["credit_applied"], by_age[0]["credit_reversed"]), (10, 10))
        self.assertIsNone(by_age[2]["cash_rate_pct"])
        result = self.check(invoices, payments, issued, day1, day2, [0, 1, 2], full=True)
        changed = next(h for h in result["2028-02", "USD"]["horizons"] if h["days"] == 2)
        self.assertEqual((changed["cash_reversed"], changed["open"]), (50, 150))

    def test_half_even_ties_in_both_directions_exclude_credit_from_cash_rate(self):
        issued = date(2028, 3, 1)
        invoices = [Invoice("I1", issued, "EUR", "A", 512), Invoice("I2", issued, "USD", "A", 512)]
        payments = [Payment("A1", "I1", "payment", 1, issued), Payment("A2", "I2", "payment", 3, issued),
                    Payment("C", "I1", "credit_note", 128, issued)]
        rows = self.check(invoices, payments, issued, issued, issued, [0], full=True)
        self.assertEqual(rows["2028-03", "EUR"]["horizons"][0]["cash_rate_pct"], Decimal("0.195312"))
        self.assertEqual(rows["2028-03", "USD"]["horizons"][0]["cash_rate_pct"], Decimal("0.585938"))


if __name__ == "__main__":
    unittest.main()
