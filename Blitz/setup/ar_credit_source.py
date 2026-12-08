"""Validate a local account-limit decision and report the amount available under it."""
from collections import defaultdict
from decimal import Decimal, localcontext
import json
import re

from ar_open_items import TOTAL, reject_number
from company import valid_label
from receivables import day, fields, unique
from verify_archive import require


MAX_BYTES = 256 * 1024
ZERO = Decimal(0)


def limit_string(value):
    """Preserve all significant digits without inheriting the caller's Decimal context."""
    require(isinstance(value, str) and TOTAL.fullmatch(value),
            "limit must be a nonnegative fixed decimal with at most 18 integer and six fractional digits")
    integer, _, fraction = value.partition(".")
    fraction = fraction.rstrip("0")
    return integer + "." + fraction if fraction else integer


def source_document(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "credit source requires 1 byte to 256 KiB of UTF-8")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                            parse_float=reject_number, parse_constant=reject_number)
    except RecursionError as exc:
        raise ValueError("credit decision JSON nesting is too deep") from exc


def decision(raw: bytes):
    source = source_document(raw)
    fields(source, "schema_version id date customer currency action limit supersedes source reason")
    require(type(source["schema_version"]) is int and source["schema_version"] == 1, "unsupported credit decision schema")
    for key in ("id", "customer", "source", "reason"):
        valid_label(source[key], key)
    day(source["date"])
    require(isinstance(source["currency"], str) and re.fullmatch(r"[A-Z]{3}", source["currency"]),
            "expected three-letter uppercase currency")
    if source["supersedes"] is not None:
        valid_label(source["supersedes"], "supersedes")
    require(source["action"] in ("set", "release"), "credit decision action must be set or release")
    if source["action"] == "set":
        source["limit"] = limit_string(source["limit"])
    else:
        require(source["limit"] is None, "release requires a null limit")
    return source


def credit_register(scope, customer=None):
    """Read limits in journal order and compute outstanding balances in each account's own currency."""
    if customer is not None:
        valid_label(customer, "customer")
    policies = defaultdict(list)
    for row in scope["credit_decisions"].values():
        if customer is None or row["customer"] == customer:
            policies[row["customer"], row["currency"]].append(row)
    accounts = []
    balances = defaultdict(Decimal)
    with localcontext() as ctx:
        ctx.prec = max(28, ctx.prec)
        for invoice in scope["invoices"].values():
            key = invoice["customer"], invoice["currency"]
            if key in policies:
                balances[key] += invoice["open"]
        for key, records in sorted(policies.items()):
            name, currency = key
            history = []
            for row in sorted(records, key=lambda record: record["sequence"]):
                entry = {k: row[k] for k in ("id", "date", "action", "supersedes", "source", "reason", "source_sha256")}
                entry["limit"] = limit_string(row["limit"]) if row["limit"] is not None else None
                history.append(entry)
            decision = history[-1]
            active = decision["action"] == "set"
            available = over_limit = None
            if active:
                remaining = Decimal(decision["limit"]) - balances[key]
                available = max(ZERO, remaining)
                over_limit = max(ZERO, -remaining)
            accounts.append({"customer": name, "currency": currency, "status": "active" if active else "released",
                             "current_decision": decision["id"], "limit": decision["limit"], "open": balances[key],
                             "available": available, "over_limit": over_limit, "history": history})
    return {"accounts": accounts}
