"""Validate one offline CSV statement and reconcile each posted movement."""
import csv
from decimal import Decimal, localcontext
import io
import re

from company import valid_label
from receivables import day
from verify_archive import require


HEADER = "type,date,reference,currency,credit,debit,balance"
MAX_BYTES = 128 * 1024
MAX_ENTRIES = 500
ZERO = Decimal(0)
NUMBER = re.compile(r"-?(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,6})?")
# All accepted fields are single-line values. Validate CSV quoting as well as arity.
FIELD = r'(?:"(?:[^"\r\n]|"")*"|[^",\r\n]*)'
RECORD = re.compile(FIELD + "(?:," + FIELD + "){6}")


def fixed(value, field, positive=False):
    require(NUMBER.fullmatch(value), f"{field} needs a fixed-point decimal with at most 18 integer and six fractional digits")
    result = Decimal(value)
    require(not positive or result > 0, f"{field} must be positive")
    return result


def boundary(row, kind):
    typ, when, reference, currency, credit, debit, balance = row
    require(typ == kind, f"expected {kind} statement row")
    day(when)
    valid_label(reference, "account alias")
    require(re.fullmatch(r"[A-Z]{3}", currency), "expected three-letter uppercase currency")
    require(credit == debit == "", f"{kind} must have blank credit and debit")
    return when, reference, currency, fixed(balance, kind + " balance")


def parse_statement(raw: bytes):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "statement requires 1 to 131072 UTF-8 bytes")
    stream = io.StringIO(raw.decode("utf-8-sig"), newline="")
    require(stream.readline().rstrip("\r\n") == HEADER, "statement header must match the seven documented columns")
    records = []
    for number, line in enumerate(stream, 2):
        require(len(records) < MAX_ENTRIES + 2, "statement exceeds 500 entries")
        line = line.rstrip("\r\n")
        require(RECORD.fullmatch(line), f"invalid seven-column CSV record at line {number}")
        records.append(next(csv.reader([line], strict=True)))
    require(len(records) >= 2, "statement needs opening and closing rows")
    start, account, currency, opening = boundary(records[0], "opening")
    end, closing_account, closing_currency, closing = boundary(records[-1], "closing")
    require(start <= end, "closing date precedes opening")
    require((account, currency) == (closing_account, closing_currency), "closing account or currency differs")

    prior_date, running = start, opening
    rows, seen = [], set()
    credits = debits = ZERO
    with localcontext() as ctx:
        # Summing 500 amounts of 18 integer and six fractional digits takes at most 27 digits.
        ctx.prec = 28
        for typ, when, reference, unit, credit_cell, debit_cell, balance_cell in records[1:-1]:
            require(typ == "entry", "interior rows must be entries")
            day(when)
            require(prior_date <= when <= end, "entry date outside period or out of order")
            require(unit == currency, "entry currency differs from statement")
            valid_label(reference, "entry reference")
            require(reference not in seen, "duplicate entry reference")
            require(bool(credit_cell) != bool(debit_cell), "entry needs exactly one credit or debit")
            credit = fixed(credit_cell, "credit", positive=True) if credit_cell else ZERO
            debit = fixed(debit_cell, "debit", positive=True) if debit_cell else ZERO
            supplied = fixed(balance_cell, "entry balance")
            require(running + credit - debit == supplied, f"running balance differs for {reference}")
            rows.append({"reference": reference, "date": when, "credit": credit, "debit": debit, "balance": supplied})
            seen.add(reference)
            prior_date, running = when, supplied
            credits += credit
            debits += debit
        require(running == closing, "closing balance differs from last posted balance")
        require(opening + credits - debits == closing, "opening, credit and debit totals do not reconcile")
    return {"account": account, "currency": currency, "start": start, "end": end, "opening": opening,
            "closing": closing, "rows": rows, "credits": credits, "debits": debits}
