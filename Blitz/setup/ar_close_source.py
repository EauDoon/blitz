"""Validate the item-level evidence and three currency controls for a local period close."""
from decimal import Decimal, localcontext
import json
import re

from ar_open_items import TOTAL, reject_number
from company import valid_label
from receivables import amount, day, fields, unique
from verify_archive import require


MAX_BYTES = 256 * 1024
MAX_ITEMS = 5000
CONTROL_FOR = {"invoice": "open", "payment": "unapplied_cash", "credit_note": "unapplied_credit"}
COLUMNS = tuple(CONTROL_FOR.values())
ZERO = Decimal(0)


def parse_source(raw: bytes):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "close source requires 1 byte to 256 KiB of UTF-8")
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                         parse_float=reject_number, parse_constant=reject_number)
    except RecursionError as exc:
        raise ValueError("close source JSON nesting is too deep") from exc
    fields(doc, "schema_version source as_of item_count controls items")
    require(type(doc["schema_version"]) is int and doc["schema_version"] == 1, "unsupported close source schema")
    source = valid_label(doc["source"], "close source")
    day(doc["as_of"])
    rows = doc["items"]
    require(isinstance(rows, list) and len(rows) <= MAX_ITEMS, "close source requires at most 5000 items")
    require(type(doc["item_count"]) is int and doc["item_count"] == len(rows), "close source item count mismatch")

    require(isinstance(doc["controls"], dict) and doc["controls"], "declare at least one currency of controls")
    controls = {}
    for currency, values in doc["controls"].items():
        require(re.fullmatch(r"[A-Z]{3}", currency), "expected three-letter uppercase currency")
        fields(values, " ".join(COLUMNS))
        controls[currency] = {}
        for column in COLUMNS:
            value = values[column]
            require(isinstance(value, str) and TOTAL.fullmatch(value),
                    f"{currency} {column} requires a nonnegative fixed decimal of at most 18 integer and six fractional digits")
            controls[currency][column] = Decimal(value) or ZERO

    items = {}
    computed = {currency: dict.fromkeys(COLUMNS, ZERO) for currency in controls}
    with localcontext() as ctx:
        ctx.prec = 28  # Covers 5000 positive amounts with at most 12 integer and six fractional digits.
        for row in rows:
            fields(row, "id kind customer currency outstanding")
            ident = valid_label(row["id"], "close item ID")
            require(ident not in items, "duplicate document ID in close source")
            valid_label(row["customer"], "customer")
            kind, currency = row["kind"], row["currency"]
            require(isinstance(kind, str) and kind in CONTROL_FOR, "unknown close item kind")
            require(isinstance(currency, str) and currency in controls, "close item currency has no declared controls")
            value = amount(row["outstanding"])
            computed[currency][CONTROL_FOR[kind]] += value
            items[ident] = {**row, "outstanding": value}
        for currency in controls:
            for column in COLUMNS:
                require(controls[currency][column] == computed[currency][column],
                        f"close source control mismatch: {currency} {column}")
    return {"source": source, "as_of": doc["as_of"], "controls": controls, "items": items}
