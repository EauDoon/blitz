"""Admit a source-bound partial invoice dispute and record dated changes to its scope."""
from hashlib import sha256
import json
import re

from ar_events import get, label, register
from company import valid_label
from receivables import amount, day, fields, unique
from verify_archive import require


def source_claim(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= 128 * 1024, "claim source requires 1 to 131072 bytes")
    try:
        claim = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("claim source nesting too deep") from exc
    fields(claim, "schema_version id date reference customer currency invoice amount owner reason")
    require(type(claim["schema_version"]) is int and claim["schema_version"] == 1, "unsupported claim source")
    for key in ("id", "reference", "customer", "invoice", "owner", "reason"):
        valid_label(claim[key], key)
    day(claim["date"])
    require(isinstance(claim["currency"], str) and re.fullmatch("[A-Z]{3}", claim["currency"]), "invalid currency")
    amount(claim["amount"])
    return claim


def intake_event(raw):
    claim = source_claim(raw)
    return {"type": "record-dispute-claim", "date": claim["date"], "id": claim["id"],
            "source_json": raw.decode("utf-8")}


def record(scope, event):
    fields(event, "type date id source_json")
    require(isinstance(event["source_json"], str), "invalid embedded claim source")
    raw = event["source_json"].encode("utf-8")
    claim = source_claim(raw)
    require((event["date"], event["id"]) == (claim["date"], claim["id"]), "claim source identity mismatch")
    invoice = get(scope, "invoices", claim["invoice"])
    require((invoice["customer"], invoice["currency"]) == (claim["customer"], claim["currency"]),
            "claim customer and currency must match its invoice")
    value = amount(claim["amount"])
    require(value <= invoice["open"], "claim exceeds current open balance")
    active_key = ("dispute", claim["invoice"])
    require(active_key not in scope["active"], "dispute already active on this invoice")
    source_key = (claim["customer"], claim["reference"])
    require(source_key not in scope["claim_references"], "claim reference already used for this customer")
    register(scope, "disputes", event, invoice=claim["invoice"], owner=claim["owner"], reason=claim["reason"],
             claim_reference=claim["reference"], claim_amount=value, original_amount=value,
             source_sha256=sha256(raw).hexdigest(), amendments=[], resolved=None)
    scope["active"][active_key] = event["id"]
    scope["claim_references"][source_key] = event["id"]


def amend(scope, event):
    fields(event, "type date dispute amount reason evidence")
    label(event, "reason", "evidence")
    case = get(scope, "disputes", event["dispute"])
    require("claim_amount" in case and case["resolved"] is None, "amendment requires an active quantified claim")
    value = amount(event["amount"])
    require(value != case["claim_amount"], "amendment must change the recorded claim amount")
    require(value <= scope["invoices"][case["invoice"]]["open"], "revised claim exceeds current open balance")
    case["amendments"].append({"date": event["date"], "amount": value, "reason": event["reason"],
                               "evidence": event["evidence"]})
    case["claim_amount"] = value
