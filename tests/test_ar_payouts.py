"""Independent micro-unit oracles and format boundaries for synthetic payout files."""
import csv
from datetime import date, timedelta
from decimal import Decimal, localcontext
import io
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_payouts import parse_payouts

HEADER = ("payout", "bank_reference", "settled", "currency", "receipt", "received", "gross", "fee")
SETTLED = "2026-05-31"
SCALE = 10**6


def encode(rows, header=HEADER):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode()


def line(batch="P", ref="Bank-A", receipt="R1", gross="12.01", fee="0.01"):
    return [batch, ref, SETTLED, "USD", receipt, "2026-05-01", gross, fee]


def decimal_text(units):
    whole, part = divmod(units, SCALE)
    fraction = f"{part:06d}".rstrip("0")
    return str(whole) + ("." + fraction if fraction else "")


def integral(value):
    if not isinstance(value, Decimal):
        raise AssertionError("payout values must be Decimal")
    num, denominator = value.as_integer_ratio()
    units, left = divmod(num * SCALE, denominator)
    if left:
        raise AssertionError("inexact micro-unit")
    return units


class PayoutCSVTest(unittest.TestCase):
    def test_seeded_integer_oracle_all_rows_and_settlement_totals(self):
        rng = random.Random(591882)
        for trial in range(40):
            with self.subTest(trial=trial):
                generated = []
                for g in range(rng.randint(1, 6)):
                    group = "Batch " + str(g)
                    ref = f'File {trial}, "Reference {g}"'
                    curr = ("CAD", "EUR", "USD")[g % 3]
                    for i in range(rng.randint(1, 15)):
                        gross = rng.randint(10, 999999) * 10**rng.randrange(7)
                        # First constituent always leaves a positive net for the group.
                        fee = rng.randrange(gross) if i == 0 else rng.choice((0, gross, rng.randrange(gross)))
                        received = (date.fromisoformat(SETTLED) - timedelta(days=rng.randint(0, 44))).isoformat()
                        receipt = f"R-{g}-{i}"
                        generated.append(([group, ref, SETTLED, curr, receipt, received,
                                           decimal_text(gross), decimal_text(fee)], gross, fee))
                rng.shuffle(generated)
                raw = encode(row for row, _, _ in generated)
                batches = parse_payouts(raw)
                expected = {}
                for row, gross, fee in generated:
                    expected.setdefault(row[0], []).append((row[4], row[5], gross, fee))
                self.assertEqual(list(batches), list(expected))
                for group, items in expected.items():
                    actual = batches[group]
                    g = int(group.split()[-1])
                    self.assertEqual((actual["payout"], actual["bank_reference"], actual["settled"], actual["currency"]),
                                     (group, f'File {trial}, "Reference {g}"', SETTLED, ("CAD", "EUR", "USD")[g % 3]))
                    self.assertEqual([(item["receipt"], item["received"], integral(item["gross"]), integral(item["fee"]))
                                      for item in actual["items"]], items)
                    total_gross = sum(item[2] for item in items)
                    total_fee = sum(item[3] for item in items)
                    self.assertEqual(tuple(integral(actual[k]) for k in ("gross", "fees", "net")),
                                     (total_gross, total_fee, total_gross - total_fee))

    def test_csv_encoding_quoted_ids_and_blank_lines(self):
        receipt = 'Crème, "practice"'
        valid = encode([line(receipt=receipt, fee="0.000000")])
        self.assertEqual(parse_payouts(b"\xef\xbb\xbf" + valid.replace(b"\r\n", b"\n"))["P"]["items"][0]["receipt"], receipt)
        for data in (b"", encode([]), valid.replace(b"payout,bank_reference", b"bank_reference,payout"),
                     valid.replace(b"payout,", b'"payout",', 1), valid.replace(b"Bank-A", b'A"B'),
                     valid.replace(b"Bank-A", b"\xfe"), valid + b"\n", valid.replace(b"Bank-A", b"Bank,extra")):
            with self.subTest(start=data[:100]), self.assertRaises(ValueError):
                parse_payouts(data)

    def test_item_amounts_and_fees_follow_strict_decimal_grammar(self):
        for column in (6, 7):
            for text in ("", "1.0000001", "NaN", "Infinity", "1e-6", "+0.1", "0.", ".5", "00", "01", "-0",
                         " 1", "1_0", "１", "1000000000000"):
                with self.subTest(col=column, text=text):
                    row = line()
                    row[column] = text
                    with self.assertRaises(ValueError):
                        parse_payouts(encode([row]))
        for gross, fee in (("0", "0"), ("0.000000", "0"), ("1", "-0.1"), ("1", "1.000001"), ("1", "1")):
            with self.subTest(gross=gross, fee=fee), self.assertRaises(ValueError):
                parse_payouts(encode([line(gross=gross, fee=fee)]))
        per_row_zero = parse_payouts(encode([line(gross="1", fee="1"), line(receipt="R2", gross="0.000001", fee="0")]))
        self.assertEqual(integral(per_row_zero["P"]["net"]), 1)
        with self.assertRaisesRegex(ValueError, "net must be positive"):
            parse_payouts(encode([line(gross="1", fee="1"), line("other", "other-ref", "other-receipt")]))

    def test_membership_and_original_receipt_identity_are_exclusive(self):
        for second in (line(receipt="R1"), line("P2", "Other", "R1"), line("P2", "Bank-A", "R3"),
                       line("P", "Other", "R2")):
            with self.subTest(second=second), self.assertRaises(ValueError):
                parse_payouts(encode([line(), second]))
        for column, text in ((2, "2026-06-01"), (3, "EUR")):
            second = line(receipt="R2")
            second[column] = text
            with self.subTest(column=column), self.assertRaises(ValueError):
                parse_payouts(encode([line(), second]))

    def test_dates_labels_and_currency_are_validated(self):
        for col, text in ((0, " P"), (1, "Ref\nInjected"), (4, "Cafe\u0301"), (4, "a"*201),
                          (2, "2026-02-29"), (5, "2026-06-01"), (5, "2026-5-9"), (3, "usd"),
                          (3, "US"), (4, "bad\u0001")):
            row = line()
            row[col] = text
            with self.subTest(col=col, text=text), self.assertRaises(ValueError):
                parse_payouts(encode([row]))

    def test_exact_row_and_item_limits_and_maximum_precision(self):
        face, fee = 10**18-1, 1
        rows = [line(f"P{g}", f"Bank-{g}", f"R-{g}-{n}", decimal_text(face), decimal_text(fee))
                for g in range(5) for n in range(100)]
        with localcontext() as ctx:
            ctx.prec = 6
            result = parse_payouts(encode(rows))
            self.assertEqual(ctx.prec, 6)
        for batch in result.values():
            self.assertEqual(integral(batch["net"]), 100 * (face-fee))
        with self.assertRaisesRegex(ValueError, "500"):
            parse_payouts(encode([*rows, line("P5", "Bank-5", "501")]))
        with self.assertRaisesRegex(ValueError, "100"):
            parse_payouts(encode([*rows[:100], line("P0", "Bank-0", "extra")]))

    def test_exact_byte_limit(self):
        rows = [line(f"P{i//100}", f"Bank-{i//100}", f"R-{i}") for i in range(500)]
        remaining = 128*1024 - len(encode(rows))
        for row in rows:
            space = 200 - len(row[4])
            wide = min(space, remaining // 3)
            narrow = min(space - wide, remaining - 3*wide)
            row[4] += "界"*wide + "x"*narrow
            remaining -= 3*wide + narrow
        data = encode(rows)
        self.assertEqual(len(data), 128*1024)
        self.assertEqual(len(parse_payouts(data)), 5)
        with self.assertRaisesRegex(ValueError, "131072"):
            parse_payouts(data + b" ")


if __name__ == "__main__":
    unittest.main()
