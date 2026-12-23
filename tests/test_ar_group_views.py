"""Independent grouped-advice review fixtures; every receipt is a booked synthetic item."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_events import empty
from ar_group_views import explain, indexes

DAY = "2026-09-12"
CUSTOMER = "Example Coriander"


def member(ident, amount="20", *, refs=("I",), hint=None, status="pending", **extra):
    return {"id": ident, "amount": Decimal(amount), "received": DAY, "receipt_hint": hint, "invoices": list(refs),
            "status": status, "actions": [], "applications": [], "settlement": None, "reviewed_reversals": [], **extra}


class GroupViewsTest(unittest.TestCase):
    def setUp(self):
        self.scope = empty()
        self.scope["remittance_groups"] = {}
        self.invoice("I", "200")

    def invoice(self, ident, balance):
        self.scope["invoices"][ident] = {"customer": CUSTOMER, "currency": "USD", "open": Decimal(balance)}

    def book(self, ident, amount="20", **extra):
        self.scope["receipts"][ident] = {"customer": CUSTOMER, "currency": "USD", "kind": "payment", "date": DAY,
                                        "amount": Decimal(amount), "unapplied": Decimal(amount), **extra}

    def group(self, ident, *members):
        group = {"id": ident, "date": DAY, "reference": "file-" + ident, "source": "Example feed",
                 "input_sha256": "2" * 64, "customer": CUSTOMER, "currency": "USD",
                 "amount": sum(row["amount"] for row in members), "members": {m["id"]: m for m in members}}
        self.scope["remittance_groups"][ident] = group
        return group

    def legacy(self, ident, amount, refs=("I",)):
        self.scope["remittances"][ident] = {"id": ident, "customer": CUSTOMER, "currency": "USD", "received": DAY,
                                           "amount": Decimal(amount), "invoices": list(refs), "status": "pending"}

    def view(self, group):
        return explain(self.scope, group, indexes(self.scope))

    def test_candidates_are_original_cash_and_never_include_matched_receipts(self):
        self.book("available", unapplied=Decimal(9))
        self.book("credit", kind="credit_note")
        self.book("wrong-day", date="2026-09-11")
        self.book("larger", "80", unapplied=Decimal(20))
        self.book("another-customer", customer="Example Cayenne")
        self.book("other-currency", currency="EUR")
        self.book("reserved-legacy")
        self.book("reserved-group")
        self.scope["matched_receipts"].update({"reserved-legacy": "L", "reserved-group": ("another", "M")})
        group = self.group("G", member("M"))
        before = deepcopy(self.scope)
        row, = self.view(group)["members"]
        self.assertEqual((row["receipt_candidates"], row["candidate_count"], row["matching_cash_count"]),
                         (["available"], 1, 1))
        self.assertEqual(row["suggestion"], [{"invoice": "I", "amount": 9}])
        self.assertEqual(self.scope, before)

    def test_candidate_samples_are_bounded_and_never_choose_one_of_many(self):
        for number in reversed(range(24)):
            self.book(f"R{number:02d}")
        group = self.group("G", member("M"))
        row, = self.view(group)["members"]
        self.assertEqual(row["candidate_count"], 24)
        self.assertEqual(row["receipt_candidates"], [f"R{i:02d}" for i in range(20)])
        self.assertEqual((row["reason"], row["suggestion"]), ("ambiguous_receipts", []))

    def test_unhinted_overlap_across_groups_legacy_and_group_members_is_visible(self):
        self.book("R")
        first = self.group("G", member("Z"), member("A"))
        self.group("H", member("H1", status="deferred"))
        self.legacy("old-line", "20")
        self.group("D", member("D1", status="dismissed"))
        rows = self.view(first)["members"]
        self.assertEqual([row["id"] for row in rows], ["A", "Z"])
        for row in rows:
            self.assertEqual((row["competing_advice_count"], row["candidate_count"]), (3, 1))
            self.assertEqual((row["reason"], row["suggestion"]), ("multiple_advice_lines_reference_same_cash", []))

    def test_only_distinct_valid_hints_disambiguate_competing_claims(self):
        self.book("A")
        self.book("B")
        group = self.group("G", member("X", hint="B"), member("Y", hint="A"))
        for row in self.view(group)["members"]:
            self.assertEqual(row["receipt_candidates"], [row["receipt_hint"]])
            self.assertEqual((row["candidate_count"], row["matching_cash_count"], row["competing_advice_count"]),
                             (1, 2, 1))
            self.assertEqual(row["suggestion"], [{"invoice": "I", "amount": 20}])
        group["members"]["Y"]["receipt_hint"] = "B"
        self.assertTrue(all(not row["suggestion"] for row in self.view(group)["members"]))
        group["members"]["Y"]["receipt_hint"] = "missing"
        x, y = self.view(group)["members"]
        self.assertEqual(x["reason"], "multiple_advice_lines_reference_same_cash")
        self.assertEqual((y["reason"], y["receipt_candidates"], y["suggestion"]),
                         ("receipt_hint_unavailable_or_mismatched", [], []))
        group["members"]["Y"]["receipt_hint"] = "A"
        self.legacy("unhinted", "20")
        self.assertTrue(all(not row["suggestion"] for row in self.view(group)["members"]))

    def test_original_hint_stays_visible_after_a_later_disposition(self):
        group = self.group("G", member("X", hint="corrected", status="deferred",
                                      original_receipt_hint="as-supplied",
                                      actions=[{"action": "defer", "date": DAY, "reason": "Collect the receipt"}]))
        row, = self.view(group)["members"]
        self.assertEqual((row["original_receipt_hint"], row["receipt_hint"]), ("as-supplied", "corrected"))
        self.assertEqual(row["last_action"]["action"], "defer")

    def test_shared_invoice_limit_covers_legacy_legacy_group_group_and_mixed_claims(self):
        for pair in (("legacy", "legacy"), ("group", "group"), ("legacy", "group")):
            with self.subTest(pair=pair):
                self.scope["remittance_groups"].clear()
                self.scope["remittances"].clear()
                self.invoice("I", "50")
                groups = []
                for kind, amount in zip(pair, ("40", "35")):
                    self.book("R" + amount, amount)
                    if kind == "legacy":
                        self.legacy("L" + amount, amount)
                    else:
                        groups.append(self.group("G" + amount, member("M" + amount, amount)))
                index = indexes(self.scope)
                self.assertEqual(index["overcommitted"], {"I"})
                for group in groups:
                    row, = explain(self.scope, group, index)["members"]
                    self.assertEqual((row["reason"], row["suggestion"], row["conflicting_invoices"]),
                                     ("shared_capacity_requires_review", [], ["I"]))
                self.invoice("I", "75")
                self.assertEqual(indexes(self.scope)["overcommitted"], set())

    def test_suppress_complete_split_suggestion_if_one_invoice_exceeds_capacity(self):
        self.invoice("I", "30")
        self.invoice("J", "20")
        self.book("combined", "50")
        self.book("smaller", "10")
        group = self.group("G", member("S", "50", refs=["I", "J"]), member("T", "10", refs=["I"]))
        for row in self.view(group)["members"]:
            self.assertEqual((row["reason"], row["suggestion"], row["conflicting_invoices"]),
                             ("shared_capacity_requires_review", [], ["I"]))

    def test_ambiguous_or_disputed_suggestions_do_not_consume_capacity(self):
        self.invoice("I", "50")
        self.book("unambiguous", "40")
        self.book("dup-a", "35")
        self.book("dup-b", "35")
        group = self.group("G", member("M", "40"))
        self.legacy("L", "35")
        row, = self.view(group)["members"]
        self.assertEqual(row["suggestion"], [{"invoice": "I", "amount": 40}])
        self.scope["active"][("dispute", "I")] = "D"
        row, = self.view(group)["members"]
        self.assertEqual((row["reason"], row["suggestion"]), ("referenced_invoice_disputed", []))

    def test_gross_coverage_recognizes_reversed_evidence_without_netting_other_members(self):
        self.book("R1", "20", unapplied=Decimal(0))
        self.book("R2", "10", unapplied=Decimal(3))
        self.scope["applications"] = {"A": {"reversed": None}, "B": {"reversed": DAY}}
        group = self.group("G",
                           member("paid", "20", status="accepted", settlement="R1", applications=["A"]),
                           member("needs-review", "10", status="accepted", settlement="R2", applications=["B"]),
                           member("todo", "7"), member("later", "3", status="deferred"),
                           member("dropped", "4", status="dismissed"))
        self.scope["matched_receipts"] = {"R1": ("G", "paid"), "R2": ("G", "needs-review")}
        result = self.view(group)
        totals = result["coverage"]["by_status"]
        self.assertEqual((result["amount"], result["status"], result["coverage"]["outstanding_advice_amount"]),
                         (44, "needs_correction", 20))
        self.assertEqual({k: v["advice_amount"] for k, v in totals.items()},
                         {"accepted": 20, "needs_correction": 10, "pending": 7, "deferred": 3, "dismissed": 4})
        row = next(row for row in result["members"] if row["id"] == "needs-review")
        self.assertEqual(row["unresolved_reversals"], ["B"])
        self.assertEqual((row["original_receipt"]["amount"], row["original_receipt"]["unapplied"]), (10, 3))
        self.assertEqual(sum(row["member_count"] for row in totals.values()), 5)
        group["members"]["needs-review"]["reviewed_reversals"] = ["B"]
        self.assertEqual(self.view(group)["status"], "partially_accepted")


if __name__ == "__main__":
    unittest.main()
