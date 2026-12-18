"""Apply an operator's dated, single-invoice exception to a specific ceiling."""
from decimal import Decimal
from hashlib import sha256
import re

from ar_credit_source import limit_string, source_document
from ar_events import get, register
from company import valid_label
from receivables import amount, day, fields
from verify_archive import require


def parse_source(raw):
    doc = source_document(raw)
    require(isinstance(doc, dict), "expected an invoice exception object")
    action = doc.get("action")
    require(action in ("authorize", "revoke"), "expected authorize or revoke")
    common = "schema_version action id date source reason"
    extra = "customer currency policy invoice amount max_open expires" if action == "authorize" else "authorization"
    fields(doc, common + " " + extra)
    require(type(doc["schema_version"]) is int and doc["schema_version"] == 1, "unsupported invoice exception schema")
    for key in ("id", "source", "reason"):
        valid_label(doc[key], key)
    start = day(doc["date"])
    if action == "authorize":
        for key in ("customer", "policy", "invoice"):
            valid_label(doc[key], key)
        require(isinstance(doc["currency"], str) and re.fullmatch("[A-Z]{3}", doc["currency"]), "invalid currency")
        require(doc["invoice"] != doc["id"], "invoice and authorization require separate IDs")
        require(day(doc["expires"]) >= start, "expiry precedes authorization")
        doc["max_open"] = limit_string(doc["max_open"])
        require(amount(doc["amount"]) <= Decimal(doc["max_open"]), "invoice face exceeds allowed resulting exposure")
    else:
        valid_label(doc["authorization"], "authorization")
    return doc


def intake_event(raw):
    doc = parse_source(raw)
    return {"type": "record-credit-exception", "date": doc["date"], "id": doc["id"], "source_json": raw.decode("utf-8")}


def disposition(scope, grant, when):
    if grant["used"] is not None:
        return "used"
    if grant["revocation"] is not None:
        return "revoked"
    # Preserve the first event that closed the opportunity. A later invoice
    # under a new grant cannot turn an earlier expiry into apparent use.
    endings = []
    for cause, ident in (("policy_changed", scope["credit_decisions"][grant["policy"]].get("superseded_by")),
                         ("target_id_used", grant["invoice"])):
        collection = scope["ids"].get(ident)
        if collection is not None:
            row = scope[collection][ident]
            endings.append((row["date"], row["sequence"], cause))
    if when > grant["expires"]:
        # The expiry day itself is allowed, after every event on that day.
        endings.append((grant["expires"], float("inf"), "expired"))
    return min(endings)[2] if endings else "authorized"


def record(scope, event):
    fields(event, "type date id source_json")
    require(isinstance(event["source_json"], str), "invalid embedded exception source")
    raw = event["source_json"].encode("utf-8")
    doc = parse_source(raw)
    require((doc["id"], doc["date"]) == (event["id"], event["date"]), "invoice exception source identity mismatch")
    doc["source_sha256"] = sha256(raw).hexdigest()
    if doc["action"] == "revoke":
        grant = get(scope, "credit_exceptions", doc["authorization"])
        require(disposition(scope, grant, doc["date"]) == "authorized", "only an outstanding authorization can be revoked")
        register(scope, "exception_revocations", doc)
        grant["revocation"] = {k: doc[k] for k in ("id", "date", "source", "reason", "source_sha256")}
        return
    key = (doc["customer"], doc["currency"])
    require(scope["active_credit"].get(key) == doc["policy"], "exception requires the latest decision for this account")
    policy = scope["credit_decisions"][doc["policy"]]
    require(policy["action"] == "set" and Decimal(doc["max_open"]) > Decimal(policy["limit"]),
            "exception must extend an active ceiling")
    require(doc["invoice"] not in scope["ids"], "target invoice ID already recorded")
    prior = scope["exception_targets"].get(doc["invoice"])
    if prior is not None:
        require(disposition(scope, scope["credit_exceptions"][prior], doc["date"]) != "authorized",
                "target invoice already has an outstanding authorization")
    register(scope, "credit_exceptions", doc, policy_limit=policy["limit"], revocation=None, used=None)
    scope["exception_targets"][doc["invoice"]] = doc["id"]


def authorize_invoice(scope, event, proposed_open):
    grant = get(scope, "credit_exceptions", event["credit_exception"])
    require(disposition(scope, grant, event["date"]) == "authorized", "invoice exception is unavailable")
    require((grant["invoice"], grant["customer"], grant["currency"]) == (event["id"], event["customer"], event["currency"])
            and Decimal(grant["amount"]) == Decimal(event["amount"]), "invoice differs from authorization")
    require(Decimal(grant["policy_limit"]) < proposed_open, "ordinary ceiling covers this invoice; omit credit_exception")
    require(proposed_open <= Decimal(grant["max_open"]), "resulting exposure exceeds the invoice exception maximum")
    return grant


def register_view(scope, when, customer=None):
    if customer is not None:
        valid_label(customer, "customer")
    rows = []
    for grant in scope["credit_exceptions"].values():
        if customer is not None and grant["customer"] != customer:
            continue
        state = disposition(scope, grant, when)
        open_amount = scope["customer_open"].get((grant["customer"], grant["currency"]), Decimal(0))
        check = None
        if state == "authorized":
            proposed = open_amount + Decimal(grant["amount"])
            if proposed <= Decimal(grant["policy_limit"]):
                check = "ordinary_ceiling_sufficient"
            elif proposed > Decimal(grant["max_open"]):
                check = "above_exception_maximum"
            else:
                check = "within_exception"
        row = {k: v for k, v in grant.items() if k not in ("sequence", "schema_version", "action")}
        rows.append({**row, "open": open_amount, "status": state, "posting_check": check})
    return rows


def combined_conflicts(rows):
    """Bound exposure for pending targets without changing their individual checks."""
    accounts = {}
    for row in rows:
        if row["status"] == "authorized":
            accounts.setdefault((row["customer"], row["currency"]), []).append(row)
    conflicts = []
    for (customer, currency), grants in sorted(accounts.items()):
        if len(grants) < 2:
            continue
        # Whichever of a prefix posts last must fit all its predecessors
        # under a maximum no higher than this one. Other invoices only add exposure.
        ordered = sorted(grants, key=lambda g: (Decimal(g["max_open"]), g["id"]))
        total = ordered[0]["open"]
        ids = []
        for grant in ordered:
            ids.append(grant["id"])
            maximum = Decimal(grant["max_open"])
            total += Decimal(grant["amount"])
            if total > maximum:
                conflicts.append({"customer": customer, "currency": currency, "authorizations": ids,
                                  "resulting_open": total, "maximum": maximum, "shortfall": total - maximum})
                break
    return conflicts
