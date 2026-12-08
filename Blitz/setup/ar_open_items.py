"""Validate one supplied open-invoice snapshot and its independently declared controls."""
from decimal import Decimal, localcontext
import json
import re

from company import MAX_INPUT_BYTES, valid_label
from receivables import amount, day, fields, unique
from verify_archive import require


MAX_ITEMS = 5000
TOTAL = re.compile(r"(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,6})?")


def reject_number(_):
    raise ValueError("fractional JSON numbers and nonfinite constants are not allowed in snapshots")


def parse_snapshot(raw: bytes):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_INPUT_BYTES, "snapshot requires 1 byte to 2 MiB of UTF-8")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                          parse_float=reject_number, parse_constant=reject_number)
    except RecursionError as exc:
        raise ValueError("snapshot JSON nesting is too deep") from exc
    fields(data, "schema_version source as_of currency items item_count open_total")
    require(type(data["schema_version"]) is int and data["schema_version"] == 1, "unsupported snapshot schema")
    source = valid_label(data["source"], "snapshot source")
    day(data["as_of"])
    currency = data["currency"]
    require(isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency), "expected three-letter currency")
    rows = data["items"]
    require(isinstance(rows, list) and len(rows) <= MAX_ITEMS, "expected at most 5000 invoice items")
    require(type(data["item_count"]) is int and data["item_count"] == len(rows), "snapshot item count mismatch")
    declared = data["open_total"]
    require(isinstance(declared, str) and TOTAL.fullmatch(declared),
            "open_total needs a nonnegative fixed decimal with at most 18 integer and six fractional digits")
    items = {}
    with localcontext() as ctx:
        ctx.prec = 28  # Covers the sum of 5000 amounts with 12 integer and six fractional digits.
        open_total = Decimal(0)
        for row in rows:
            fields(row, "invoice customer due open")
            ident = valid_label(row["invoice"], "invoice ID")
            require(ident not in items, "duplicate invoice in snapshot")
            valid_label(row["customer"], "customer")
            day(row["due"])
            balance = amount(row["open"])
            items[ident] = {**row, "open": balance}
            open_total += balance
        require(open_total == Decimal(declared), "snapshot open total mismatch")
    return {"source": source, "as_of": data["as_of"], "currency": currency, "items": items}
