"""Stage local remittance advice and reconcile it to previously booked cash."""
from collections import defaultdict
from decimal import Decimal
import re

from ar_events import apply_receipt, get, label, register
from ar_group_views import REVIEWABLE
from company import valid_label
from receivables import amount, day, fields
from verify_archive import require


def intake(document, sha):
    if isinstance(document, dict) and type(document.get("schema_version")) is int and document["schema_version"] == 2:
        from ar_groups import intake_groups
        return intake_groups(document, sha)
    fields(document, "schema_version source date lines")
    require(type(document["schema_version"]) is int and document["schema_version"] == 1, "unsupported advice schema")
    valid_label(document["source"], "source")
    day(document["date"])
    require(isinstance(document["lines"], list) and 1 <= len(document["lines"]) <= 500, "advice requires 1–500 lines")
    events = []
    for row in document["lines"]:
        fields(row, "id reference customer currency received amount invoices")
        events.append(dict(row, type="stage-remittance", date=document["date"], source=document["source"],
                           input_sha256=sha))
    return events


def staged(scope, event):
    fields(event, "type id date source reference customer currency received amount invoices input_sha256")
    label(event, "source", "reference", "customer")
    require(isinstance(event["input_sha256"], str) and re.fullmatch("[0-9a-f]{64}", event["input_sha256"]),
            "invalid advice digest")
    require(isinstance(event["currency"], str) and re.fullmatch("[A-Z]{3}", event["currency"]), "invalid currency")
    require(day(event["received"]) <= day(event["date"]), "receipt date is later than advice intake")
    refs = event["invoices"]
    require(isinstance(refs, list) and len(refs) <= 50, "expected up to 50 invoice references")
    for ident in refs:
        valid_label(ident, "invoice")
    require(len(set(refs)) == len(refs), "duplicate invoice reference")
    key = event["source"], event["reference"]
    require(key not in scope["advice_keys"], "duplicate source and line reference")
    register(scope, "remittances", event, amount=amount(event["amount"]), status="pending",
             actions=[], applications=[], settlement=None)
    scope["advice_keys"][key] = event["id"]


def receipt_key(row, date_field):
    return row["customer"], row["currency"], row[date_field], row["amount"]


def reversed_ids(scope, line):
    return [i for i in line["applications"] if scope["applications"][i]["reversed"]]


def payable(scope, line, event):
    receipt = get(scope, "receipts", event["settlement"])
    require(receipt["kind"] == "payment" and receipt_key(receipt, "date") == receipt_key(line, "received"),
            "receipt must match advice customer, currency, original date and face amount")
    assigned = scope["matched_receipts"].get(event["settlement"])
    require(assigned in (None, line.get("claim", line["id"])), "receipt is linked to a different advice line")
    return receipt


def approve(scope, line, event):
    receipt = payable(scope, line, event)
    rows = event["allocations"]
    require(isinstance(rows, list) and 1 <= len(rows) <= 50, "approve requires 1–50 allocations")
    total = Decimal(0)
    invoices = set()
    for row in rows:
        fields(row, "id invoice amount")
        label(row, "id", "invoice")
        require(row["invoice"] not in invoices, "duplicate invoice in approval")
        invoices.add(row["invoice"])
        total += amount(row["amount"])
    require(total == receipt["unapplied"], "approval must reconcile the remaining unapplied receipt exactly")
    for row in rows:
        application = dict(row, type="apply", date=event["date"], settlement=event["settlement"])
        apply_receipt(scope, application)
    # The advice identifies the entire original receipt. Earlier applications
    # also support this reconciliation and must reopen review on reversal.
    known = set(line["applications"])
    line["applications"].extend(ident for ident in receipt["applications"]
                                if ident not in known and not scope["applications"][ident]["reversed"])
    line.update(status="accepted", settlement=event["settlement"])
    scope["matched_receipts"][event["settlement"]] = line.get("claim", line["id"])


def link_existing(scope, line, event):
    receipt = payable(scope, line, event)
    require(receipt["unapplied"] == 0, "link requires a fully applied receipt")
    refs = event["applications"]
    require(isinstance(refs, list) and 1 <= len(refs) <= 50, "link requires 1–50 application IDs")
    for ref in refs:
        valid_label(ref, "application")
    require(len(set(refs)) == len(refs), "duplicate application reference")
    total = Decimal(0)
    for ident in refs:
        app = get(scope, "applications", ident)
        require(not app["reversed"] and app["settlement"] == event["settlement"],
                "linked application must be active and belong to this receipt")
        total += app["amount"]
    require(total == receipt["amount"], "link must identify all active applications of this receipt")
    if line["status"] == "accepted":
        require(line["settlement"] == event["settlement"] and
                set(reversed_ids(scope, line)) - set(line.get("reviewed_reversals", [])),
                "no unresolved reversal on the previously accepted receipt")
    else:
        require(line["status"] in ("pending", "deferred"), "advice already resolved")
    known = set(line["applications"])
    line["applications"].extend(ref for ref in refs if ref not in known)
    line.update(status="accepted", settlement=event["settlement"], reviewed_reversals=reversed_ids(scope, line))
    scope["matched_receipts"][event["settlement"]] = line.get("claim", line["id"])


def record(scope, event):
    if event["type"] == "stage-remittance":
        staged(scope, event)
        return
    line = get(scope, "remittances", event.get("line"))
    decide(scope, line, event)


def decide(scope, line, event):
    disposition = event.get("action")
    require(disposition in ("accept", "correct", "link", "defer", "dismiss", "reopen"), "invalid advice decision")
    applying = disposition in ("accept", "correct")
    extra = " settlement allocations" if applying else " settlement applications" if disposition == "link" else ""
    fields(event, "type date line action reason" + extra)
    label(event, "reason")
    if disposition == "link":
        link_existing(scope, line, event)
    elif disposition == "reopen":
        require(line["status"] == "dismissed", "only dismissed advice can reopen")
        line["status"] = "pending"
    elif disposition == "correct":
        require(line["status"] == "accepted" and line["settlement"] == event["settlement"]
                and set(reversed_ids(scope, line)) - set(line.get("reviewed_reversals", [])),
                "no unresolved application reversal for this advice and receipt")
        approve(scope, line, event)
        line["reviewed_reversals"] = reversed_ids(scope, line)
    else:
        require(line["status"] in ("pending", "deferred"), "advice is already resolved")
        if applying:
            approve(scope, line, event)
        else:
            line["status"] = "deferred" if disposition == "defer" else "dismissed"
    line["actions"].append({"date": event["date"], "action": disposition, "reason": event["reason"]})


def indexes(scope):
    receipts = defaultdict(list)
    invoices = defaultdict(list)
    for ident, row in scope["receipts"].items():
        if row["kind"] == "payment" and ident not in scope["matched_receipts"]:
            receipts[receipt_key(row, "date")].append(ident)
    advice_counts = defaultdict(int)
    for line in scope["remittances"].values():
        if line["status"] in ("pending", "deferred"):
            advice_counts[receipt_key(line, "received")] += 1
    for ident, row in scope["invoices"].items():
        if row["open"]:
            invoices[(row["customer"], row["currency"], row["open"])].append(ident)
    for group in (receipts, invoices):
        for values in group.values():
            values.sort()
    return receipts, invoices, advice_counts


def propose(scope, line, receipt, invoice_index):
    remaining = receipt["unapplied"]
    if not remaining:
        return "receipt_fully_applied", []
    refs = line["invoices"]
    if not refs:
        candidates = invoice_index.get((line["customer"], line["currency"], remaining), [])
        if len(candidates) == 1:
            if ("dispute", candidates[0]) in scope["active"]:
                return "amount_matched_invoice_disputed", []
            return "single_exact_open_balance", [{"invoice": candidates[0], "amount": remaining}]
        return ("ambiguous_equal_balances" if candidates else "no_exact_open_balance"), []
    targets = []
    for ref in refs:
        row = scope["invoices"].get(ref)
        if row is None or (row["customer"], row["currency"]) != (line["customer"], line["currency"]):
            return "invoice_reference_unavailable", []
        if ("dispute", ref) in scope["active"]:
            return "referenced_invoice_disputed", []
        if not row["open"]:
            return "referenced_invoice_closed", []
        targets.append({"invoice": ref, "amount": row["open"]})
    if len(targets) == 1 and targets[0]["amount"] >= remaining:
        targets[0]["amount"] = remaining
        return "explicit_invoice_reference", targets
    if sum(row["amount"] for row in targets) == remaining:
        return "explicit_references_cross_foot", targets
    return "reference_balances_require_split", []


def explain(scope, line, receipts, invoices, advice_counts, overcommitted):
    status = line["status"]
    result = {k: line[k] for k in ("id", "source", "reference", "customer", "currency", "received", "amount",
                                    "invoices", "input_sha256", "settlement", "applications")}
    result.update(status=status, last_action=line["actions"][-1] if line["actions"] else None)
    if status == "accepted":
        pending = sorted(unreviewed_reversals(scope, line))
        result.update(reason="review_reversed_applications" if pending else "explicitly_accepted",
                      unresolved_reversals=pending)
        return result
    if status == "dismissed":
        return dict(result, reason="dismissed_by_operator")
    candidates = receipts.get(receipt_key(line, "received"), [])
    result.update(receipt_candidates=candidates[:20], candidate_count=len(candidates), suggestion=[])
    if len(candidates) != 1:
        return dict(result, reason="ambiguous_receipts" if candidates else "no_unlinked_matching_cash")
    if advice_counts[receipt_key(line, "received")] > 1:
        return dict(result, reason="multiple_advice_lines_reference_same_cash")
    reason, targets = propose(scope, line, scope["receipts"][candidates[0]], invoices)
    conflicts = sorted(t["invoice"] for t in targets if t["invoice"] in overcommitted)
    if conflicts:
        return dict(result, reason="shared_capacity_requires_review", conflicting_invoices=conflicts)
    return dict(result, reason=reason, suggestion=targets)


def unreviewed_reversals(scope, line):
    return set(reversed_ids(scope, line)) - set(line.get("reviewed_reversals", []))


def outstanding(scope, row, groups):
    # A mixed group can have accepted and dismissed members with no open work.
    lines = row["members"].values() if groups else (row,)
    for line in lines:
        if line["status"] in REVIEWABLE:
            return True
        if line["status"] == "accepted" and unreviewed_reversals(scope, line):
            return True
    return False


def review(scope, cutoff, ident, after, limit, groups=False, needs_review=False):
    from ar_group_views import indexes as all_indexes, explain as explain_group
    require(1 <= limit <= 100, "limit must be 1–100")
    require(ident is None or after is None, "use an item or an after cursor")
    collection = "remittance_groups" if groups else "remittances"
    require(not needs_review or ident is None, "--needs-review applies to lists only")
    visible = scope[collection]
    meta = {}
    if needs_review:
        visible = {key: row for key, row in visible.items() if outstanding(scope, row, groups)}
        meta["review_count"] = len(visible)
    require(after is None or after in visible,
            "unknown cursor for this advice list and cutoff; restart without --after")
    # Matching still accounts for all claims, including other pages and advice types.
    index = all_indexes(scope)
    if ident is not None:
        lines = [get(scope, collection, ident)]
        more = False
    else:
        keys = sorted(i for i in visible if after is None or i > after)
        lines = [visible[i] for i in keys[:limit]]
        more = len(keys) > limit
    if groups:
        items = [explain_group(scope, row, index) for row in lines]
    else:
        items = [explain(scope, row, index["receipts"], index["invoices"], index["advice_counts"],
                         index["overcommitted"]) for row in lines]
    return {"result": "complete", "as_of": cutoff, ("groups" if groups else "lines"): items,
            "next_after": lines[-1]["id"] if more else None, **meta}
