"""One piece of local remittance advice spanning several previously booked receipts."""
from decimal import Decimal
import re

from ar_events import get, label, register
from ar_remittances import decide
from company import valid_label
from receivables import amount, day, fields
from verify_archive import require


MAX_MEMBERS = 20
MAX_REGISTERED_MEMBERS = 25000


def intake_groups(document, sha):
    fields(document, "schema_version source date groups")
    valid_label(document["source"], "source")
    day(document["date"])
    groups = document["groups"]
    require(isinstance(groups, list) and 1 <= len(groups) <= 100, "expected 1 to 100 advice groups")
    events = []
    for row in groups:
        fields(row, "id reference customer currency amount members")
        events.append(dict(row, type="stage-remittance-group", source=document["source"],
                           date=document["date"], input_sha256=sha))
    return events


def staged(scope, event):
    fields(event, "type date id source reference customer currency amount members input_sha256")
    label(event, "id", "source", "reference", "customer")
    require(isinstance(event["input_sha256"], str) and re.fullmatch("[0-9a-f]{64}", event["input_sha256"]),
            "invalid group advice digest")
    require(isinstance(event["currency"], str) and re.fullmatch("[A-Z]{3}", event["currency"]), "invalid currency")
    key = event["source"], event["reference"]
    require(key not in scope["advice_keys"], "duplicate source and line reference")
    require(isinstance(event["amount"], str)
            and re.fullmatch(r"(?:0|[1-9][0-9]{0,13})(?:\.[0-9]{1,6})?", event["amount"]),
            "group amount must be a fixed-point decimal string")
    face = Decimal(event["amount"])
    rows = event["members"]
    require(isinstance(rows, list) and 2 <= len(rows) <= MAX_MEMBERS, "group must declare 2 to 20 receipt members")
    count = scope.get("group_member_count", 0) + len(rows)
    require(count <= MAX_REGISTERED_MEMBERS, "workspace group-member limit")
    members = {}
    for row in rows:
        fields(row, "id received amount receipt_hint invoices")
        ident = valid_label(row["id"], "group member")
        require(ident not in members, "duplicate member ID in group")
        require(day(row["received"]) <= day(event["date"]), "original receipt is later than advice intake")
        if row["receipt_hint"] is not None:
            valid_label(row["receipt_hint"], "receipt hint")
        refs = row["invoices"]
        require(isinstance(refs, list) and len(refs) <= 50, "expected up to 50 invoice references")
        for ref in refs:
            valid_label(ref, "invoice")
        require(len(set(refs)) == len(refs), "duplicate invoice reference")
        members[ident] = dict(row, customer=event["customer"], currency=event["currency"],
                              claim=(event["id"], ident), amount=amount(row["amount"]), status="pending",
                              applications=[], actions=[], settlement=None, reviewed_reversals=[],
                              original_receipt_hint=row["receipt_hint"], created_applications=[])
    require(sum(member["amount"] for member in members.values()) == face, "group face differs from member total")
    register(scope, "remittance_groups", event, amount=face, members=members)
    scope["advice_keys"][key] = event["id"]
    scope["group_member_count"] = count


def pending(member):
    return member["status"] in ("pending", "deferred")


def release_match(scope, member, event):
    require(member["status"] == "accepted" and member["settlement"] == event["settlement"],
            "release must identify this member's current receipt")
    require(all(scope["applications"][i]["reversed"] for i in member["created_applications"]),
            "reverse this member's posted allocations before releasing its receipt")
    require(scope["matched_receipts"].get(event["settlement"]) == member["claim"], "receipt ownership differs")
    del scope["matched_receipts"][event["settlement"]]
    member["actions"].append({"action": "release", "date": event["date"], "reason": event["reason"],
                              "settlement": member["settlement"], "applications": member["applications"]})
    member.update(status="pending", applications=[], settlement=None, reviewed_reversals=[], created_applications=[])


def member_decision(scope, member, row, when):
    action = row.get("action")
    if action in ("hint", "release"):
        fields(row, "member action reason " + ("receipt_hint" if action == "hint" else "settlement"))
        label(row, "reason")
        if action == "release":
            label(row, "settlement")
            release_match(scope, member, dict(row, date=when))
        else:
            require(pending(member), "only unresolved members can amend a receipt hint")
            hint = row["receipt_hint"]
            if hint is not None:
                valid_label(hint, "receipt hint")
            require(hint != member["receipt_hint"], "receipt hint is unchanged")
            member["actions"].append({"action": "hint", "date": when, "reason": row["reason"],
                                      "previous_hint": member["receipt_hint"], "receipt_hint": hint})
            member["receipt_hint"] = hint
        return
    require("line" not in row and "date" not in row and "type" not in row, "unexpected member decision fields")
    event = dict(row, type="qualify-remittance", date=when)
    event["line"] = event.pop("member")
    if action in ("accept", "correct", "link") and member["receipt_hint"] is not None:
        require(event.get("settlement") == member["receipt_hint"], "review or explicitly amend the receipt hint")
    decide(scope, member, event)
    if action in ("accept", "correct"):
        member["created_applications"].extend(a["id"] for a in event["allocations"])


def record(scope, event):
    if event["type"] == "stage-remittance-group":
        staged(scope, event)
        return
    fields(event, "type date group decisions")
    group = get(scope, "remittance_groups", event["group"])
    rows = event["decisions"]
    require(isinstance(rows, list) and 1 <= len(rows) <= len(group["members"]),
            "decide between one and the number of declared members")
    seen = set()
    for row in rows:
        require(isinstance(row, dict), "expected group member decision")
        ident = valid_label(row.get("member"), "member")
        require(ident in group["members"] and ident not in seen, "unknown or repeated group member decision")
        seen.add(ident)
        member_decision(scope, group["members"][ident], row, event["date"])
