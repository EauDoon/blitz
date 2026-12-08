"""Review grouped advice against booked receipts and shared invoice capacity."""
from collections import Counter, defaultdict
from decimal import Decimal


REVIEWABLE = ("pending", "deferred")
STATES = ("pending", "deferred", "dismissed", "accepted", "needs_correction")
SAMPLE_SIZE = 20


def member_key(group, member):
    return group["customer"], group["currency"], member["received"], member["amount"]


def available_hint(scope, key, hint):
    row = scope["receipts"].get(hint)
    return (row is not None and row["kind"] == "payment" and hint not in scope["matched_receipts"]
            and (row["customer"], row["currency"], row["date"], row["amount"]) == key)


def proposal(scope, group, member, index):
    from ar_remittances import propose

    key = member_key(group, member)
    exact = index["receipts"].get(key, [])
    competing = index["advice_counts"][key] - 1
    hint = member["receipt_hint"]
    candidates = exact if hint is None else ([hint] if available_hint(scope, key, hint) else [])
    result = {"receipt_candidates": candidates[:SAMPLE_SIZE], "candidate_count": len(candidates),
              "matching_cash_count": len(exact), "competing_advice_count": competing, "suggestion": []}
    if not candidates:
        reason = "no_unlinked_matching_cash" if hint is None else "receipt_hint_unavailable_or_mismatched"
    elif competing and (hint is None or index["uncertain_claims"][key]
                        or index["hint_counts"][key, hint] > 1):
        reason = "multiple_advice_lines_reference_same_cash"
    elif len(candidates) > 1:
        reason = "ambiguous_receipts"
    else:
        line = {"invoices": member["invoices"], "customer": group["customer"], "currency": group["currency"]}
        reason, result["suggestion"] = propose(scope, line, scope["receipts"][candidates[0]], index["invoices"])
    return {**result, "reason": reason}


def indexes(scope):
    """Index all unresolved advice in the snapshot before showing a filtered page."""
    from ar_remittances import indexes as legacy_indexes, propose, receipt_key

    receipts, invoices, advice_counts = legacy_indexes(scope)
    uncertain = Counter(advice_counts)
    hints = Counter()
    groups = scope.get("remittance_groups", {})
    for group in groups.values():
        for member in group["members"].values():
            if member["status"] in REVIEWABLE:
                key = member_key(group, member)
                advice_counts[key] += 1
                hint = member["receipt_hint"]
                if hint is not None and available_hint(scope, key, hint):
                    hints[key, hint] += 1
                else:
                    uncertain[key] += 1
    index = {"receipts": receipts, "invoices": invoices, "advice_counts": advice_counts,
             "uncertain_claims": uncertain, "hint_counts": hints}
    required = defaultdict(Decimal)
    for line in scope["remittances"].values():
        if line["status"] in REVIEWABLE:
            key = receipt_key(line, "received")
            candidates = receipts.get(key, [])
            if len(candidates) == 1 and advice_counts[key] == 1:
                _, suggestions = propose(scope, line, scope["receipts"][candidates[0]], invoices)
                for row in suggestions:
                    required[row["invoice"]] += row["amount"]
    for group in groups.values():
        for member in group["members"].values():
            if member["status"] in REVIEWABLE:
                for row in proposal(scope, group, member, index)["suggestion"]:
                    required[row["invoice"]] += row["amount"]
    index["overcommitted"] = {key for key, total in required.items() if total > scope["invoices"][key]["open"]}
    return index


def explain_member(scope, group, member, index):
    result = {key: member[key] for key in ("id", "received", "amount", "receipt_hint", "invoices",
                                          "status", "settlement", "applications")}
    result["original_receipt_hint"] = member.get("original_receipt_hint", member["receipt_hint"])
    result["last_action"] = member["actions"][-1] if member["actions"] else None
    if member["status"] in REVIEWABLE:
        result.update(proposal(scope, group, member, index))
        conflicts = sorted(row["invoice"] for row in result["suggestion"] if row["invoice"] in index["overcommitted"])
        if conflicts:
            result.update(reason="shared_capacity_requires_review", conflicting_invoices=conflicts, suggestion=[])
    elif member["status"] == "accepted":
        receipt = scope["receipts"][member["settlement"]]
        result["original_receipt"] = {"id": member["settlement"], **{k: receipt[k] for k in
                                      ("kind", "customer", "currency", "date", "amount", "unapplied")}}
        reviewed = set(member["reviewed_reversals"])
        result["unresolved_reversals"] = sorted(ident for ident in member["applications"]
                                                if ident not in reviewed and scope["applications"][ident]["reversed"])
        if result["unresolved_reversals"]:
            result.update(status="needs_correction", reason="review_reversed_applications")
        else:
            result["reason"] = "explicitly_accepted"
    else:
        result["reason"] = "dismissed_by_operator"
    return result


def explain(scope, group, index):
    members = [explain_member(scope, group, row, index) for _, row in sorted(group["members"].items())]
    by_status = {state: {"member_count": 0, "advice_amount": Decimal(0)} for state in STATES}
    for member in members:
        totals = by_status[member["status"]]
        totals["member_count"] += 1
        totals["advice_amount"] += member["amount"]
    represented = {state for state, totals in by_status.items() if totals["member_count"]}
    if "needs_correction" in represented:
        status = "needs_correction"
    elif len(represented) == 1:
        status = next(iter(represented))
    elif "accepted" in represented:
        status = "partially_accepted"
    else:
        status = "in_review"
    outstanding = sum((by_status[s]["advice_amount"] for s in (*REVIEWABLE, "needs_correction")), Decimal(0))
    coverage = {"by_status": by_status, "member_count": len(members), "outstanding_advice_amount": outstanding}
    return {**{k: group[k] for k in ("id", "source", "reference", "customer", "currency", "date",
                                      "amount", "input_sha256")},
            "status": status, "coverage": coverage, "members": members}
