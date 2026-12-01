"""Strict-source and independently computed account register checks for credit limits."""
from copy import deepcopy
from decimal import Decimal, localcontext
import json
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_credit_source import credit_register, decision


def source(**overrides):
    data = {"schema_version": 1, "id": "Policy-A", "date": "2028-02-29", "customer": "Synthetic Laurel",
            "currency": "CAD", "action": "set", "limit": "100.000000", "supersedes": None,
            "source": "Example approval", "reason": "Reviewed local exposure"}
    return {**data, **overrides}


def encode(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def spelling(micro):
    whole, part = divmod(micro, 1_000_000)
    fraction = f"{part:06d}".rstrip("0")
    return str(whole) + ("." + fraction if fraction else "")


def units(number):
    if not isinstance(number, Decimal):
        raise AssertionError("expected exact Decimal")
    numerator, denominator = number.as_integer_ratio()
    micro, remainder = divmod(numerator * 1_000_000, denominator)
    if remainder:
        raise AssertionError("unexpected fractional precision")
    return micro


class CreditSourceTest(unittest.TestCase):
    def test_valid_actions_and_decimal_normalization(self):
        for supplied, expected in (("0", "0"), ("0.000000", "0"), ("100.100000", "100.1"),
                                   ("0.000001", "0.000001"), ("700", "700"),
                                   ("999999999999999999.999999", "999999999999999999.999999")):
            with self.subTest(limit=supplied), localcontext() as ctx:
                ctx.prec = 3
                data = source(limit=supplied)
                self.assertEqual(decision(b"\xef\xbb\xbf" + encode(data)), {**data, "limit": expected})
        release = source(action="release", limit=None, supersedes="Policy-older")
        self.assertEqual(decision(encode(release)), release)

    def test_all_fields_required_and_shape_is_exact(self):
        example = source()
        for key in example:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                decision(encode({k: v for k, v in example.items() if k != key}))
        for key, invalid in (("unknown", "field"), ("schema_version", True), ("schema_version", 1.0),
                             ("schema_version", 2), ("schema_version", "1"), ("id", "Bad\nID"),
                             ("customer", " padded"), ("date", "2026-02-29"), ("date", "2026-2-9"),
                             ("currency", "USDx"), ("currency", []), ("source", ""), ("reason", "x"*201),
                             ("supersedes", ["old"]), ("supersedes", "Cafe\u0301"), ("action", "Set"),
                             ("action", [])):
            with self.subTest(key=key, invalid=invalid), self.assertRaises(ValueError):
                decision(encode(source(**{key: invalid})))

    def test_invalid_limits_fail_without_coercion(self):
        for invalid in (None, True, 5, 1.2, "", " 1", "1.", ".5", "01", "1e2", "NaN", "-0", "+10",
                        "0.0000001", "1000000000000000000", "１", {}, []):
            with self.subTest(limit=invalid), self.assertRaises(ValueError):
                decision(encode(source(limit=invalid)))
        for invalid in ("0", "0.0", 0, False):
            with self.subTest(release=invalid), self.assertRaises(ValueError):
                decision(encode(source(action="release", limit=invalid)))

    def test_duplicate_keys_utf8_depth_and_size(self):
        baseline = encode(source())
        for raw in (b"", "not bytes", baseline + b"{}", b"["*1500+b"]"*1500,
                    baseline.replace(b"Policy-A", b"\xfe"),
                    baseline.replace(b'"limit":"100.000000"', b'"limit":null,"limit":"100"'),
                    baseline.replace(b'"schema_version":1', b'"schema_version":NaN')):
            with self.subTest(kind=type(raw)), self.assertRaises(ValueError):
                decision(raw)
        padded = baseline + b" "*(256*1024-len(baseline))
        self.assertEqual(decision(padded)["limit"], "100")
        with self.assertRaisesRegex(ValueError, "256 KiB"):
            decision(padded + b" ")

    def test_independent_integer_oracle_for_open_available_and_over_limit(self):
        rng = random.Random(102671)
        for trial in range(40):
            totals, ledgers, policies = {}, {}, []
            for i in range(90):
                customer = f"Company-{rng.randrange(6)}"
                currency = ("CAD", "EUR", "USD")[rng.randrange(3)]
                micro = rng.choice((0, rng.randint(1, 10**17)))
                key = (customer, currency)
                totals[key] = totals.get(key, 0) + micro
                ledgers[f"I-{i}"] = {"customer": customer, "currency": currency, "open": Decimal(spelling(micro))}
            previous = {}
            traces = {}
            for seq in range(1, 70):
                key = (f"Company-{rng.randrange(7)}", ("CAD", "EUR", "USD")[rng.randrange(3)])
                prior, last_limit = previous.get(key, (None, None))
                ident = f"Test-{trial}-{seq}"
                limit = None if last_limit is not None and rng.randrange(3) == 0 else rng.randrange(10**18)
                action = "release" if limit is None else "set"
                text_limit = None if limit is None else spelling(limit)
                record = source(id=ident, customer=key[0], currency=key[1], supersedes=prior, action=action,
                                limit=text_limit, sequence=seq, source_sha256=f"{seq:064x}")
                policies.append(record)
                previous[key] = (ident, limit)
                traces.setdefault(key, []).append(ident)
            rng.shuffle(policies)
            scope = {"credit_decisions": {r["id"]: r for r in policies}, "invoices": ledgers}
            before = deepcopy(scope)
            with localcontext() as ctx:
                ctx.prec = 4
                accounts = credit_register(scope)["accounts"]
                self.assertEqual(ctx.prec, 4)
            self.assertEqual(scope, before)
            self.assertEqual([(r["customer"], r["currency"]) for r in accounts], sorted(previous))
            for row in accounts:
                key = row["customer"], row["currency"]
                ident, limit = previous[key]
                opened = totals.get(key, 0)
                with self.subTest(trial=trial, account=key):
                    self.assertEqual((row["current_decision"], units(row["open"])), (ident, opened))
                    self.assertEqual([h["id"] for h in row["history"]], traces[key])
                    if limit is None:
                        self.assertEqual((row["status"], row["available"], row["over_limit"], row["limit"]),
                                         ("released", None, None, None))
                    else:
                        self.assertEqual((row["status"], row["limit"], units(row["available"]), units(row["over_limit"])),
                                         ("active", spelling(limit), max(0, limit-opened), max(0, opened-limit)))

    def test_exact_customer_minimal_history_and_released_policy(self):
        alpha = source(id="A", customer="Sun", limit="8.000000", sequence=1, source_sha256="a"*64,
                       raw_document="original-private-text")
        released = source(id="B", customer="Sun", sequence=4, source_sha256="b"*64, action="release",
                          limit=None, supersedes="A", reason="Contract ended")
        sibling = source(id="C", customer="Sunrise", sequence=2, source_sha256="c"*64, source="unrelated record")
        scope = {"credit_decisions": {"A": alpha, "C": sibling, "B": released},
                 "invoices": {"I": {"customer": "Sun", "currency": "CAD", "open": Decimal(9)},
                              "J": {"customer": "Sunrise", "currency": "CAD", "open": Decimal(200)},
                              "K": {"customer": "Invoices only", "currency": "CAD", "open": Decimal(500)}}}
        row, = credit_register(scope, "Sun")["accounts"]
        self.assertEqual((row["status"], row["open"], row["limit"], row["current_decision"]), ("released", 9, None, "B"))
        self.assertEqual((row["available"], row["over_limit"]), (None, None))
        self.assertEqual(row["history"][0], {"id": "A", "date": alpha["date"], "action": "set", "limit": "8",
                                             "supersedes": None, "source": alpha["source"], "reason": alpha["reason"],
                                             "source_sha256": "a"*64})
        for excluded in ("unrelated record", "Sunrise", "original-private-text", "raw_document"):
            self.assertNotIn(excluded, json.dumps(row, default=str))
        for unknown in ("Invoices only", "Unseen", "sun"):
            self.assertEqual(credit_register(scope, unknown)["accounts"], [])
        self.assertEqual(credit_register({"credit_decisions": {}, "invoices": {}})["accounts"], [])

    def test_zero_limit_and_equality_are_exact_monetary_boundaries(self):
        record = source(limit="0", sequence=1, source_sha256="a"*64)
        scope = {"credit_decisions": {"A": record}, "invoices": {}}
        row, = credit_register(scope)["accounts"]
        self.assertEqual((row["limit"], row["available"], row["over_limit"]), ("0", 0, 0))
        scope["invoices"]["I"] = {"customer": record["customer"], "currency": "CAD", "open": Decimal("0.000001")}
        row, = credit_register(scope)["accounts"]
        self.assertEqual((row["available"], row["over_limit"]), (0, Decimal("0.000001")))
        record["limit"] = "0.000001"
        row, = credit_register(scope)["accounts"]
        self.assertEqual((row["available"], row["over_limit"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
