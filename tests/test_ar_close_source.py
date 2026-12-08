"""Independently cross-foot close source rows in integer micro-units."""
from copy import deepcopy
from decimal import Decimal, localcontext
import json
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_close_source import parse_source

COLUMNS = ("open", "unapplied_cash", "unapplied_credit")
KINDS = ("invoice", "payment", "credit_note")
SCALE = 1_000_000


def spelling(integer):
    whole, fraction = divmod(integer, SCALE)
    suffix = f"{fraction:06d}".rstrip("0")
    return str(whole) + ("." + suffix if suffix else "")


def micro(value):
    if not isinstance(value, Decimal):
        raise AssertionError("expected Decimal")
    numerator, denominator = value.as_integer_ratio()
    integer, remainder = divmod(numerator * SCALE, denominator)
    if remainder:
        raise AssertionError("unexpected fractional precision")
    return integer


def item(ident, kind="invoice", currency="USD", value="1"):
    return {"id": ident, "kind": kind, "currency": currency, "customer": "Example", "outstanding": value}


def document(items, controls):
    return {"schema_version": 1, "source": "Example independent extract", "as_of": "2026-11-30",
            "item_count": len(items), "items": items, "controls": controls}


def control(opened="0", cash="0", credit="0"):
    return {"open": opened, "unapplied_cash": cash, "unapplied_credit": credit}


def encode(doc):
    return json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class CloseSourceTest(unittest.TestCase):
    def test_independent_item_and_currency_controls(self):
        rng = random.Random(415909)
        for trial in range(40):
            with self.subTest(trial=trial):
                currencies = ("CAD", "EUR", "USD", "SGD")
                sums = {currency: [0, 0, 0] for currency in currencies}
                values = {}
                rows = []
                for index in range(rng.randrange(1, 140)):
                    unit = rng.choice(currencies[:3])
                    kind = rng.randrange(3)
                    face = rng.randint(1, 10**11) * 10**rng.randrange(7)
                    ident = f"M{trial}-{index}"
                    rows.append(item(ident, KINDS[kind], unit, spelling(face)))
                    sums[unit][kind] += face
                    values[ident] = face
                rng.shuffle(rows)
                controls = {unit: dict(zip(COLUMNS, map(spelling, totals))) for unit, totals in sums.items()}
                doc = document(rows, controls)
                parsed = parse_source(encode(doc))
                self.assertEqual((parsed["source"], parsed["as_of"]), (doc["source"], doc["as_of"]))
                self.assertEqual({k: micro(r["outstanding"]) for k, r in parsed["items"].items()}, values)
                for row in rows:
                    self.assertEqual(parsed["items"][row["id"]], {**row, "outstanding": Decimal(row["outstanding"])})
                self.assertEqual({u: [micro(row[c]) for c in COLUMNS] for u, row in parsed["controls"].items()}, sums)
                # A single micro-unit error still fails when spread across many currencies and rows.
                controls["SGD"]["unapplied_credit"] = "0.000001"
                with self.assertRaisesRegex(ValueError, "SGD unapplied_credit"):
                    parse_source(encode(doc))

    def test_offsetting_errors_do_not_cancel_across_columns_or_currencies(self):
        base = document([item("a", value="3"), item("b", "payment", value="2"),
                         item("c", "credit_note", "CAD", "5")],
                        {"USD": control("3", "2"), "CAD": control(credit="5")})
        for changes in ([("USD", "open", "2"), ("USD", "unapplied_cash", "3")],
                        [("USD", "unapplied_credit", "1"), ("CAD", "unapplied_credit", "4")]):
            with self.subTest(changes=changes):
                bad = deepcopy(base)
                for unit, column, value in changes:
                    bad["controls"][unit][column] = value
                with self.assertRaisesRegex(ValueError, "control mismatch"):
                    parse_source(encode(bad))

    def test_empty_and_zero_only_currency_controls(self):
        doc = document([], {"EUR": control("0", "0.000000", "0.000")})
        result = parse_source(b"\xef\xbb\xbf" + encode(doc))
        self.assertEqual(result["items"], {})
        self.assertEqual([str(result["controls"]["EUR"][col]) for col in COLUMNS], ["0", "0", "0"])
        for controls in ({}, {"EUR": control("1")}, {"usd": control()}, {"QQ1": control()},
                         {"EUR": {"open": "0"}}, {"EUR": {**control(), "fee": "0"}}, []):
            with self.subTest(controls=controls), self.assertRaises(ValueError):
                parse_source(encode(document([], controls)))

    def test_unique_ids_required_across_all_kinds_and_currency_namespaces(self):
        for kind, currency in (("invoice", "USD"), ("credit_note", "USD"), ("payment", "CAD")):
            doc = document([item("shared"), item("shared", kind, currency)], {"USD": control(), "CAD": control()})
            with self.subTest(kind=kind, unit=currency), self.assertRaisesRegex(ValueError, "duplicate document"):
                parse_source(encode(doc))
        for key, value in (("kind", []), ("kind", "cash"), ("currency", {}), ("currency", "EUR"),
                           ("id", ""), ("id", "x\ny"), ("customer", "Cafe\u0301"), ("customer", " padded")):
            doc = document([{**item("A"), key: value}], {"USD": control("1")})
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                parse_source(encode(doc))

    def test_required_fields_counts_dates_and_strict_numbers(self):
        base = document([item("A")], {"USD": control("1")})
        for key, value in (("schema_version", True), ("schema_version", 1.0), ("schema_version", 2),
                           ("item_count", True), ("item_count", 0), ("item_count", "1"), ("items", {}),
                           ("as_of", "2026-02-29"), ("as_of", "2026-2-3"), ("source", " "),
                           ("source", "x"*201), ("extra", "field")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                parse_source(encode({**base, key: value}))
        for key in base:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                parse_source(encode({k: v for k, v in base.items() if k != key}))
        for value in (1, 1.0, True, "-1", "+1", "01", ".1", "1e2", "1.", "1.0000001", "１", "NaN"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_source(encode(document([item("A", value=value)], {"USD": control("1")})))
                with self.assertRaises(ValueError):
                    parse_source(encode(document([], {"USD": control(value)})))
        for value in ("0", "0.000000", "1000000000000"):
            with self.subTest(item_value=value), self.assertRaises(ValueError):
                parse_source(encode(document([item("A", value=value)], {"USD": control(value)})))
        with self.assertRaisesRegex(ValueError, "18 integer"):
            parse_source(encode(document([], {"USD": control("1000000000000000000")})))

    def test_duplicates_at_all_depths_and_malformed_utf8_fail(self):
        baseline = encode(document([item("A")], {"USD": control("1")}))
        broken = [baseline.replace(b'"schema_version":1', b'"schema_version":0,"schema_version":1'),
                  baseline.replace(b'"USD":{', b'"USD":null,"USD":{'),
                  baseline.replace(b'"unapplied_credit":"0"', b'"unapplied_credit":"1","unapplied_credit":"0"'),
                  baseline.replace(b'"outstanding":"1"', b'"outstanding":"2","outstanding":"1"'),
                  baseline.replace(b'"item_count":1', b'"item_count":NaN'), baseline.replace(b"Example", b"\xff"),
                  b"["*1600 + b"]"*1600, b"{}", baseline + b"{}", b"", "not bytes"]
        for raw in broken:
            with self.subTest(raw_type=type(raw)), self.assertRaises(ValueError):
                parse_source(raw)

    def test_exact_byte_and_precision_boundaries_and_independent_item_limit(self):
        face = 10**18 - 1
        rows = [item(str(n), value=spelling(face)) for n in range(1600)]
        doc = document(rows, {"USD": control(spelling(face * len(rows)))})
        payload = encode(doc)
        bounded = payload + b" " * (256 * 1024 - len(payload))
        self.assertEqual(len(bounded), 256 * 1024)
        with localcontext() as ctx:
            ctx.prec = 4
            parsed = parse_source(bounded)
            self.assertEqual(len(parsed["items"]), len(rows))
            self.assertEqual(micro(parsed["controls"]["USD"]["open"]), face * len(rows))
            self.assertEqual(ctx.prec, 4)
        with self.assertRaisesRegex(ValueError, "256 KiB"):
            parse_source(bounded + b" ")
        oversized_count = encode(document([{}] * 5001, {"USD": control()}))
        self.assertLess(len(oversized_count), 256 * 1024)
        with self.assertRaisesRegex(ValueError, "5000"):
            parse_source(oversized_count)


if __name__ == "__main__":
    unittest.main()
