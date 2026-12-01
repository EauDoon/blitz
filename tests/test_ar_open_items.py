"""Independently check snapshot controls with integer micro-units and malformed sources."""
from copy import deepcopy
from decimal import Decimal, localcontext
import json
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_open_items import parse_snapshot

SCALE = 10**6


def text_units(units):
    integer, fraction = divmod(units, SCALE)
    suffix = f"{fraction:06d}".rstrip("0")
    return str(integer) + ("." + suffix if suffix else "")


def units(value):
    if not isinstance(value, Decimal):
        raise AssertionError("expected an exact Decimal")
    numerator, denominator = value.as_integer_ratio()
    count, remainder = divmod(numerator * SCALE, denominator)
    if remainder:
        raise AssertionError("unsupported scale")
    return count


def document(rows=None, total="0"):
    rows = [] if rows is None else rows
    return {"schema_version": 1, "source": "Example clearing export", "as_of": "2026-12-01", "currency": "CAD",
            "item_count": len(rows), "open_total": total, "items": rows}


def item(ident="INV-A", value="7"):
    return {"invoice": ident, "customer": "Synthetic", "due": "2026-12-15", "open": value}


def encode(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class OpenItemSnapshotTest(unittest.TestCase):
    def test_independent_item_and_total_oracle(self):
        rng = random.Random(61180)
        for trial in range(40):
            with self.subTest(trial=trial):
                expected = {}
                rows = []
                for n in range(rng.randrange(110)):
                    ident = f"F{trial}-{n}"
                    micro = rng.randint(1, 10**11) * 10**rng.randrange(7)
                    expected[ident] = micro
                    row = item(ident, text_units(micro))
                    row.update(customer=f"Test {n % 4}", due=("2026-11-22", "2026-12-01", "2027-01-05")[n % 3])
                    rows.append(row)
                rng.shuffle(rows)
                source = document(rows, text_units(sum(expected.values())))
                result = parse_snapshot(encode(source))
                self.assertEqual((result["as_of"], result["currency"], result["source"]),
                                 (source["as_of"], "CAD", source["source"]))
                self.assertEqual({name: units(row["open"]) for name, row in result["items"].items()}, expected)
                for row in rows:
                    received = result["items"][row["invoice"]]
                    self.assertEqual((received["invoice"], received["customer"], received["due"]),
                                     (row["invoice"], row["customer"], row["due"]))
                source["open_total"] = text_units(sum(expected.values()) + 1)
                with self.assertRaisesRegex(ValueError, "total mismatch"):
                    parse_snapshot(encode(source))

    def test_empty_source_requires_both_zero_controls(self):
        data = document()
        self.assertEqual(parse_snapshot(encode(data))["items"], {})
        data["open_total"] = "0.000000"
        self.assertEqual(parse_snapshot(b"\xef\xbb\xbf" + encode(data))["items"], {})
        for key, value in (("item_count", 1), ("open_total", "1"), ("open_total", "0.000001")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                parse_snapshot(encode({**data, key: value}))

    def test_unique_rows_and_complete_declarations(self):
        a = item()
        for data in (document([a, deepcopy(a)], "14"), {**document([a], "7"), "item_count": 2},
                     {**document([a], "7"), "item_count": 0}, {**document(), "items": {}},
                     {**document(), "undeclared": 0}, document([{**a, "extra": 4}], "7")):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_snapshot(encode(data))
        baseline = document([a], "7")
        for key in baseline:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                parse_snapshot(encode({k: v for k, v in baseline.items() if k != key}))
        for key in a:
            with self.subTest(missing_row=key), self.assertRaises(ValueError):
                parse_snapshot(encode(document([{k: v for k, v in a.items() if k != key}], "7")))

    def test_dates_ids_source_and_currency_do_not_coerce(self):
        baseline = document([item()], "7")
        invalid = (("source", " Example"), ("source", ""), ("source", "masked\u200b"),
                   ("source", ["label"]), ("source", "é" * 201), ("as_of", "2026-2-3"),
                   ("as_of", "2026-02-29"), ("currency", "UsD"), ("currency", 123),
                   ("schema_version", True), ("schema_version", "1"), ("schema_version", 2),
                   ("item_count", True), ("item_count", -1), ("item_count", "1"))
        for key, value in invalid:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                parse_snapshot(encode({**baseline, key: value}))
        for key, value in (("invoice", "Cafe\u0301"), ("invoice", ""), ("customer", {}),
                           ("customer", "x\ny"), ("due", "2027-02-29"), ("due", [])):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                parse_snapshot(encode(document([{**item(), key: value}], "7")))

    def test_monetary_strings_and_json_numbers_are_strict(self):
        for number in ("", "+1", "-1", " 1", "01", "1.", ".1", "1e2", "NaN", "Infinity", "１", "1.0000001",
                       1, 1.0, False):
            with self.subTest(number=number):
                with self.assertRaises(ValueError):
                    parse_snapshot(encode(document([item(value=number)], "1")))
                with self.assertRaises(ValueError):
                    parse_snapshot(encode(document([], number)))
        for number in ("0", "0.000000", "1000000000000"):
            with self.subTest(number=number), self.assertRaises(ValueError):
                parse_snapshot(encode(document([item(value=number)], number)))
        with self.assertRaisesRegex(ValueError, "18 integer"):
            parse_snapshot(encode(document([], "1000000000000000000")))
        baseline = encode(document([item()], "7"))
        for token in (b"1.0", b"1e0", b"NaN", b"Infinity", b"-Infinity"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                parse_snapshot(baseline.replace(b'"item_count":1', b'"item_count":' + token))

    def test_duplicate_json_keys_at_both_levels_and_malformed_utf8(self):
        baseline = encode(document([item()], "7"))
        for raw in (baseline.replace(b'"schema_version":1', b'"schema_version":2,"schema_version":1'),
                    baseline.replace(b'"open":"7"', b'"open":"99","open":"7"'),
                    baseline.replace(b"Synthetic", b"\xfe"), baseline + b"{}",
                    b"[" * 1500 + b"]" * 1500, b"null", b"", "not bytes"):
            with self.subTest(kind=type(raw)), self.assertRaises(ValueError):
                parse_snapshot(raw)

    def test_maximum_item_count_precision_and_exact_two_mib_bound(self):
        largest = 10**18 - 1
        rows = [item(f"I-{n}", text_units(largest)) for n in range(5000)]
        source = document(rows, text_units(largest * len(rows)))
        encoded = encode(source)
        limited = encoded + b" " * (2 * 1024 * 1024 - len(encoded))
        self.assertEqual(len(limited), 2 * 1024 * 1024)
        with localcontext() as ctx:
            ctx.prec = 4
            result = parse_snapshot(limited)
            self.assertEqual(len(result["items"]), 5000)
            self.assertEqual(sum(units(row["open"]) for row in result["items"].values()), largest * 5000)
            self.assertEqual(ctx.prec, 4)
        with self.assertRaisesRegex(ValueError, "2 MiB"):
            parse_snapshot(limited + b" ")
        rows.append(item("I-5000"))
        with self.assertRaisesRegex(ValueError, "5000"):
            parse_snapshot(encode(document(rows, text_units(largest * 5000 + 7 * SCALE))))


if __name__ == "__main__":
    unittest.main()
