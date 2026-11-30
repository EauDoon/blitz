"""Reconcile one supplied clearing statement to the journal's booked cash receipts."""
from collections import defaultdict
from decimal import Decimal, localcontext
from hashlib import sha256
import json

from ar_events import register
from ar_statement_csv import parse_statement
from company import valid_label
from receivables import day, fields, unique
from verify_archive import require

MAX_SOURCE = 128 * 1024


def digest(raw):
    return sha256(raw).hexdigest()


def read_decisions(raw, source_hash):
    if raw is None:
        return {}
    require(len(raw) <= MAX_SOURCE, "decision source exceeds 128 KiB")
    try:
        source = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("decision source nesting too deep") from exc
    fields(source, "schema_version statement_sha256 decisions")
    require(type(source["schema_version"]) is int and source["schema_version"] == 1, "unknown bank decision schema")
    require(source["statement_sha256"] == source_hash, "decisions refer to different statement bytes")
    rows = source["decisions"]
    require(isinstance(rows, list) and len(rows) <= 500, "expected up to 500 bank decisions")
    decisions = {}
    for row in rows:
        require(isinstance(row, dict), "expected a bank decision object")
        action = row.get("action")
        require(action in ("match", "non_ar_credit", "non_ar_debit"), "unknown bank-row decision")
        fields(row, "reference action reason evidence" + (" receipt" if action == "match" else ""))
        for key in row.keys() - {"action"}:
            valid_label(row[key], key)
        ref = row["reference"]
        require(ref not in decisions, "duplicate decision for a statement movement")
        decisions[ref] = row
    return decisions


def population(scope, statement):
    return {ident: row for ident, row in scope["receipts"].items() if row["kind"] == "payment"
            and row["currency"] == statement["currency"] and statement["start"] <= row["date"] <= statement["end"]}


def continuity(scope, statement):
    neighbors, problems = [], []
    begin = day(statement["start"]).toordinal()
    finish = day(statement["end"]).toordinal()
    for (currency, start, end), ident in scope.get("bank_periods", {}).items():
        if currency != statement["currency"]:
            continue
        prior = scope["bank_reviews"][ident]
        if prior.get("withdrawn"):
            continue
        if prior["account"] != statement["account"]:
            problems.append("different collection account already recorded for this journal currency")
            continue
        if (start, end) == (statement["start"], statement["end"]):
            continue
        if not (statement["end"] < start or end < statement["start"]):
            problems.append("statement period overlaps active review " + ident)
            continue
        if day(end).toordinal() + 1 == begin:
            direction, expected, stated = "preceding", prior["closing"], statement["opening"]
        elif finish + 1 == day(start).toordinal():
            direction, expected, stated = "following", prior["opening"], statement["closing"]
        else:
            continue
        neighbors.append({"review": ident, "relation": direction, "adjacent_balance": expected,
                          "supplied_balance": stated, "agrees": expected == stated})
        if expected != stated:
            problems.append("carry-forward mismatch with " + ident)
    return {"neighbors": neighbors, "issues": problems}


def assess(scope, source, decision_raw):
    with localcontext() as ctx:
        ctx.prec = max(32, ctx.prec)
        return _assess(scope, source, decision_raw)


def _assess(scope, source, decision_raw):
    statement = parse_statement(source)
    source_hash = digest(source)
    decisions = read_decisions(decision_raw, source_hash)
    booked = population(scope, statement)
    claimed = {d["receipt"] for d in decisions.values() if d["action"] == "match"}
    by_value = defaultdict(list)
    for ident, row in sorted(booked.items()):
        if ident not in claimed:
            by_value[row["date"], row["amount"]].append(ident)
    seen, used, evidence_rows = set(), set(), []
    matched = shared = non_ar_credits = non_ar_debits = Decimal(0)
    unresolved_credits = unresolved_debits = Decimal(0)
    for movement in statement["rows"]:
        ref = movement["reference"]
        seen.add(ref)
        credit, debit = movement["credit"], movement["debit"]
        decision = decisions.get(ref)
        candidates = by_value.get((movement["date"], credit), []) if credit else []
        if ref in scope["receipts"]:
            candidates = [ref] if ref in candidates else []
        detail = dict(movement, decision=decision)
        if decision is None:
            unresolved_credits += credit
            unresolved_debits += debit
            detail.update(status="unresolved", candidate_count=len(candidates),
                          candidate_receipts=candidates[:20], shared_reference=ref if ref in candidates else None)
        elif decision["action"] == "match":
            ident = decision["receipt"]
            require(credit > 0 and ident in booked, "match needs an eligible booked payment and a statement credit")
            require(ident not in used, "receipt reused by more than one statement movement")
            receipt = booked[ident]
            require((receipt["date"], receipt["amount"]) == (movement["date"], credit),
                    "receipt and movement must match currency, original date and full face amount")
            require(ref == ident or ref not in scope["receipts"], "statement reference conflicts with another booked receipt")
            used.add(ident)
            matched += credit
            if ref == ident:
                shared += credit
            detail["status"] = "shared_reference" if ref == ident else "operator_attribution"
        else:
            require(ref not in scope["receipts"], "cannot exclude a movement bearing a known receipt or credit ID")
            if decision["action"] == "non_ar_credit":
                require(credit > 0, "non-AR credit decision requires an incoming movement")
                non_ar_credits += credit
            else:
                require(debit > 0, "non-AR debit decision requires an outgoing movement")
                non_ar_debits += debit
            detail["status"] = decision["action"]
        evidence_rows.append(detail)
    require(not (decisions.keys() - seen), "decision references a missing statement movement")
    unmatched_ids = sorted(booked.keys() - used)
    unmatched = [{"receipt": ident, "date": booked[ident]["date"], "amount": booked[ident]["amount"]}
                 for ident in unmatched_ids]
    missing_value = sum((row["amount"] for row in unmatched), Decimal(0))
    book_total = sum((row["amount"] for row in booked.values()), Decimal(0))
    require(matched + missing_value == book_total and matched + non_ar_credits + unresolved_credits == statement["credits"]
            and non_ar_debits + unresolved_debits == statement["debits"], "bank reconciliation control mismatch")
    boundary = continuity(scope, statement)
    complete = not unmatched and len(decisions) == len(evidence_rows) and not boundary["issues"]
    return {"result": "complete" if complete else "incomplete", "account": statement["account"],
            "currency": statement["currency"], "start": statement["start"], "end": statement["end"],
            "source_sha256": source_hash, "decisions_sha256": digest(decision_raw) if decision_raw is not None else None,
            "opening": statement["opening"], "closing": statement["closing"], "movements": evidence_rows,
            "book_scope": "all booked cash receipts in the supplied currency and inclusive period",
            "identity_basis": "shared reference or explicit operator attribution on supplied local records",
            "unmatched_booked": unmatched, "continuity": boundary, "controls": {"booked_cash": book_total, "statement_credits": statement["credits"],
            "statement_debits": statement["debits"], "matched": matched, "shared_reference_matched": shared,
            "operator_attributed": matched - shared, "explained_non_ar_credits": non_ar_credits,
            "explained_non_ar_debits": non_ar_debits, "unresolved_credits": unresolved_credits,
            "unresolved_debits": unresolved_debits, "unmatched_booked_cash": missing_value}}


def record(scope, event):
    fields(event, "type id date statement_csv decision_json supersedes reason")
    valid_label(event["id"], "review ID")
    for key in ("statement_csv", "decision_json"):
        require(isinstance(event[key], str) and len(event[key]) <= MAX_SOURCE, "invalid embedded bank source")
    report = assess(scope, event["statement_csv"].encode(), event["decision_json"].encode())
    require(not report["continuity"]["issues"], "; ".join(report["continuity"]["issues"]))
    require(report["result"] == "complete", "statement has unresolved movements or unmatched booked cash")
    require(event["date"] >= report["end"], "review date precedes statement close")
    first, last, currency = (report[k] for k in ("start", "end", "currency"))
    previous = scope["bank_periods"].get((currency, first, last))
    require(event["supersedes"] == previous, "name the current review ID to supersede the same period")
    if previous is not None:
        valid_label(event["reason"], "supersession reason")
        prior = scope["bank_reviews"][previous]
        require(prior.get("withdrawn") or (prior["source_sha256"], prior["decisions_sha256"]) != (report["source_sha256"], report["decisions_sha256"]),
                "replacement must change source or decisions")
    else:
        require(event["reason"] is None, "supersession reason requires an earlier review")
    keys = ("account", "currency", "start", "end", "opening", "closing", "source_sha256", "decisions_sha256", "controls")
    summary = {k: report[k] for k in keys}
    register(scope, "bank_reviews", event, **summary, movements=report["movements"],
             continuity_at_recording=report["continuity"], matched_receipts=[
        row["decision"]["receipt"] for row in report["movements"] if row["decision"]["action"] == "match"])
    scope["bank_periods"][currency, first, last] = event["id"]


def withdraw(scope, event):
    fields(event, "type date review reason")
    valid_label(event["reason"], "withdrawal reason")
    ident = valid_label(event["review"], "review ID")
    require(ident in scope["bank_reviews"], "unknown statement review")
    row = scope["bank_reviews"][ident]
    require(scope["bank_periods"][row["currency"], row["start"], row["end"]] == ident and not row.get("withdrawn"),
            "withdrawal requires the active review for this period")
    row["withdrawn"] = {"date": event["date"], "reason": event["reason"]}


def history(scope, ident=None):
    if ident is None:
        rows = scope["bank_reviews"].values()
    else:
        valid_label(ident, "review ID")
        require(ident in scope["bank_reviews"], "unknown statement review at this cutoff")
        rows = [scope["bank_reviews"][ident]]
    entries = []
    for row in rows:
        current = scope["bank_periods"][row["currency"], row["start"], row["end"]]
        extra = sorted(population(scope, row).keys() - set(row["matched_receipts"]))
        if current != row["id"]:
            state = "superseded"
        elif row.get("withdrawn"):
            state = "withdrawn"
        else:
            state = "stale" if extra else "current"
        visible = {k: row[k] for k in ("id", "date", "account", "currency", "start", "end", "source_sha256",
                                       "decisions_sha256", "opening", "closing", "controls", "supersedes", "reason")}
        if ident is not None:
            visible.update(movements=row["movements"], continuity_at_recording=row["continuity_at_recording"])
        entries.append(dict(visible, status=state, active_review=None if scope["bank_reviews"][current].get("withdrawn") else current,
                            withdrawal=row.get("withdrawn"), additional_booked_receipts=extra))
    return entries
