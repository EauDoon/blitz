"""Record an operator-supplied invoice ceiling for one exact customer and currency."""
from decimal import Decimal
from hashlib import sha256

from ar_credit_source import decision
from ar_events import register
from receivables import fields
from verify_archive import require


def intake_event(raw):
    policy = decision(raw)
    return {"type": "record-credit-decision", "id": policy["id"], "date": policy["date"],
            "source_json": raw.decode("utf-8")}


def record(scope, event):
    fields(event, "type id date source_json")
    require(isinstance(event["source_json"], str), "invalid embedded credit decision")
    raw = event["source_json"].encode("utf-8")
    policy = decision(raw)
    require((event["id"], event["date"]) == (policy["id"], policy["date"]), "credit decision identity mismatch")
    key = (policy["customer"], policy["currency"])
    previous = scope["active_credit"].get(key)
    require(policy["supersedes"] == previous, "supersedes must name the latest decision for this customer and currency")
    if policy["action"] == "release":
        require(previous is not None and scope["credit_decisions"][previous]["action"] == "set",
                "release requires an active ceiling")
    register(scope, "credit_decisions", policy, source_sha256=sha256(raw).hexdigest())
    if previous is not None:
        scope["credit_decisions"][previous]["superseded_by"] = policy["id"]
    scope["active_credit"][key] = policy["id"]


def check_invoice(scope, event, proposed_open):
    if "credit_exception" in event:
        from ar_credit_exceptions import authorize_invoice
        return authorize_invoice(scope, event, proposed_open)
    key = (event["customer"], event["currency"])
    decision_id = scope["active_credit"].get(key)
    if decision_id is None:
        return
    policy = scope["credit_decisions"][decision_id]
    if policy["action"] == "set":
        require(proposed_open <= Decimal(policy["limit"]),
                f"invoice would raise open {key[1]} to {proposed_open:f} for {key[0]}, "
                f"above ceiling {policy['limit']} from {decision_id}")
