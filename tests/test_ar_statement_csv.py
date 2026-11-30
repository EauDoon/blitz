"""Independent fixed-point controls for the offline statement CSV format."""
import csv
from datetime import date, timedelta
from decimal import Decimal, localcontext
import io
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_statement_csv import parse_statement

COLUMNS = ("type", "date", "reference", "currency", "credit", "debit", "balance")
START = "2026-05-01"
END = "2026-05-30"
MILLION = 1000000


def raw(rows, header=COLUMNS):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def opening(value="0", alias="Training"):
    return ["opening", START, alias, "USD", "", "", value]


def closing(value="0", alias="Training"):
    return ["closing", END, alias, "USD", "", "", value]


def entry(ref="txn", credit="1", debit="", balance="1", day=START):
    return ["entry", day, ref, "USD", credit, debit, balance]


def spelled(micros):
    whole, part = divmod(abs(micros), MILLION)
    tail = f"{part:06d}".rstrip("0")
    return ("-" if micros < 0 else "") + str(whole) + (("." + tail) if tail else "")


def integer_units(number):
    if not isinstance(number, Decimal):
        raise AssertionError("output must preserve Decimal values")
    numerator, denominator = number.as_integer_ratio()
    micros, remainder = divmod(numerator * MILLION, denominator)
    if remainder:
        raise AssertionError("unexpected fractional precision")
    return micros


class StatementParserTest(unittest.TestCase):
    def test_independent_integer_oracle_checks_every_parsed_row_and_endpoints(self):
        rng = random.Random(40229)
        for trial in range(40):
            with self.subTest(trial=trial):
                balance = rng.randrange(-10**12, 10**12)
                initial_balance = balance
                text_rows = [opening(spelled(balance))]
                expected = []
                credits = debits = 0
                dates = sorted(rng.randrange(30) for _ in range(rng.randint(0, 60)))
                for i, offset in enumerate(dates):
                    value = rng.randint(1, 999999) * 10**rng.randrange(7)
                    positive = rng.randrange(2)
                    credit, debit = (value, 0) if positive else (0, value)
                    credits += credit
                    debits += debit
                    balance += credit - debit
                    when = (date.fromisoformat(START) + timedelta(days=offset)).isoformat()
                    ref = f"Trial {trial}, item {i}"
                    text_rows.append(entry(ref, spelled(credit) if credit else "", spelled(debit) if debit else "",
                                           spelled(balance), when))
                    expected.append((ref, when, credit, debit, balance))
                text_rows.append(closing(spelled(balance)))
                result = parse_statement(raw(text_rows))
                self.assertEqual([integer_units(result[k]) for k in ("opening", "credits", "debits", "closing")],
                                 [initial_balance, credits, debits, balance])
                self.assertEqual([(row["reference"], row["date"], integer_units(row["credit"]),
                                   integer_units(row["debit"]), integer_units(row["balance"]))
                                  for row in result["rows"]], expected)

    def test_empty_same_day_and_valid_csv_quoting(self):
        alias = 'Training, "South"'
        end = closing("-3.25", alias)
        end[1] = START
        result = parse_statement(b"\xef\xbb\xbf" + raw([opening("-3.25000", alias), end]))
        self.assertEqual((result["account"], result["start"], result["end"], result["currency"]),
                         (alias, START, START, "USD"))
        self.assertEqual((result["rows"], result["credits"], result["debits"]), ([], 0, 0))
        ref = 'Café, "practice"'
        result = parse_statement(raw([opening(), entry(ref=ref), closing("1")]).replace(b"\r\n", b"\n"))
        self.assertEqual(result["rows"][0]["reference"], ref)

    def test_rejects_changes_to_movements_running_balances_or_endpoints(self):
        original = [opening("12"), entry("a", "2", "", "14"), entry("b", "", "5", "9"), closing("9")]
        for n, column, changed in [(0, 6, "11"), (1, 4, "2.000001"), (1, 6, "15"),
                                   (2, 5, "4.999999"), (2, 6, "8"), (3, 6, "10")]:
            with self.subTest(row=n, cell=column):
                rows = [row.copy() for row in original]
                rows[n][column] = changed
                with self.assertRaises(ValueError):
                    parse_statement(raw(rows))
        with self.assertRaises(ValueError):
            parse_statement(raw([opening("1"), closing("2")]))

    def test_header_encoding_roles_and_currency_are_strict(self):
        good = raw([opening(), closing()])
        for invalid in (b"", good.replace(b"type,date", b"date,type"),
                        good.replace(b"type,date", b'"type",date'),
                        good.replace(b"reference", b"ref "), good.replace(b"opening,", b"opening,extra,"),
                        good + b"\n", good.replace(b"Training", b"\xff"), good.replace(b"Training", b'bad"quote'),
                        good.replace(b"opening", b"entry"), raw([opening(), opening(), closing()]),
                        raw([opening()]), raw([closing(), opening()]), raw([opening(), closing(alias="different")]),
                        good.replace(b"USD", b"usd"), good.replace(b"USD", b"EUR", 1),
                        good.replace(b",,,0", b",1,,0", 1)):
            with self.subTest(invalid=invalid[:100]), self.assertRaises(ValueError):
                parse_statement(invalid)
        with self.assertRaises(ValueError):
            parse_statement("not bytes")

    def test_period_order_valid_labels_and_duplicate_references(self):
        invalid_cases = [
            [entry(day="2026-04-30")], [entry(day="2026-05-31")], [entry(day="2026-05-00")],
            [entry("z", day="2026-05-20"), entry("y", balance="2", day="2026-05-19")],
            [entry("dup"), entry("dup", balance="2", day=END)],
            [entry("normal\nsecond")], [entry(" trailing")], [entry("x"*201)],
            [entry("Cafe\u0301")], [entry("masked\u200b")], [entry("")],
        ]
        for body in invalid_cases:
            with self.subTest(body=body), self.assertRaises(ValueError):
                parse_statement(raw([opening(), *body, closing(str(len(body)))]))
        end = closing()
        end[1] = "2025-12-31"
        with self.assertRaises(ValueError):
            parse_statement(raw([opening(), end]))

    def test_fixed_point_types_precision_and_exactly_one_positive_movement(self):
        invalid = ("nan", "Infinity", "1e2", "+1", " 1", "00.5", ".5", "1.", "1.0000001",
                   "1_000", "１", "1000000000000000000")
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_statement(raw([opening(value), closing(value)]))
                with self.assertRaises(ValueError):
                    parse_statement(raw([opening(), entry(credit=value), closing("1")]))
        for credit, debit in [("1", "1"), ("", ""), ("0", ""), ("-1", ""), ("", "-1"), ("", "-0.00")]:
            with self.subTest(credit=credit, debit=debit), self.assertRaises(ValueError):
                parse_statement(raw([opening(), entry(credit=credit, debit=debit), closing("1")]))

    def test_500_max_width_movements_remain_exact_without_changing_caller_precision(self):
        largest = 10**24 - 1
        value = spelled(largest)
        rows = [opening()]
        for i in range(250):
            rows.append(entry(f"credit-{i}", value, "", value))
            rows.append(entry(f"debit-{i}", "", value, "0"))
        with localcontext() as ctx:
            ctx.prec = 6
            result = parse_statement(raw([*rows, closing()]))
            self.assertEqual(ctx.prec, 6)
        self.assertEqual(integer_units(result["credits"]), largest * 250)
        self.assertEqual(integer_units(result["debits"]), largest * 250)
        self.assertEqual(len(result["rows"]), 500)
        with self.assertRaises(ValueError):
            parse_statement(raw([*rows, entry("overflow"), closing("1")]))

    def test_128_kib_input_limit_is_enforced_before_csv_parsing(self):
        rows = [entry(str(i), balance=str(i + 1)) for i in range(500)]
        statement = [opening(), *rows, closing("500")]
        remaining = 128 * 1024 - len(raw(statement))
        for row in rows:
            capacity = 200 - len(row[2])
            wide = min(capacity, remaining // 3)
            narrow = min(capacity - wide, remaining - 3 * wide)
            row[2] += "界" * wide + "x" * narrow
            remaining -= 3 * wide + narrow
        encoded = raw(statement)
        self.assertEqual(len(encoded), 128 * 1024)
        self.assertEqual(parse_statement(encoded)["closing"], 500)
        with self.assertRaisesRegex(ValueError, "131072"):
            parse_statement(encoded + b" ")


if __name__ == "__main__":
    unittest.main()
