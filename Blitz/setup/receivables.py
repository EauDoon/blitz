"""Replay a local, supplied invoice ledger through a calendar date. No external actions."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
import re

from company import read_local, valid_label
from verify_archive import require


def unique(pairs):
    out = {}
    for key, value in pairs:
        require(key not in out, "duplicate JSON key: " + key)
        out[key] = value
    return out


def fields(row, keys):
    require(isinstance(row, dict) and set(row) == set(keys.split()), "missing or unexpected receivables fields")


def day(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value), "use YYYY-MM-DD dates")
    return date.fromisoformat(value)


def amount(value):
    require(isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,6})?", value),
            "amount must be a positive fixed-point decimal string with at most six decimal places")
    parsed = Decimal(value)
    require(parsed > 0, "amount must be positive")
    return parsed


BUCKETS = ("not_due", "due_today", "1_30", "31_60", "61_90", "over_90")


def age_bucket(days):
    if days < 0:
        return BUCKETS[0]
    if days == 0:
        return BUCKETS[1]
    return BUCKETS[2 if days <= 30 else 3 if days <= 60 else 4 if days <= 90 else 5]


def identity(row, seen):
    ident = valid_label(row["id"], "id")
    require(ident not in seen, "duplicate ledger id: " + ident)
    seen.add(ident)
    valid_label(row["customer"], "customer")
    require(isinstance(row["currency"], str) and re.fullmatch(r"[A-Z]{3}", row["currency"]), "invalid currency")
    return ident


def _review_unapplied(unapplied, open_items, invoices):
    """Find exact one-to-one candidates without expanding all equal-amount pairs."""
    balances, dates = defaultdict(list), defaultdict(list)
    for item in open_items:
        key = item["customer"], item["currency"], item["open"]
        balances[key].append((invoices[item["invoice"]][0]["issued"], item["invoice"]))
    for group in balances.values():
        group.sort()
    # Settlement order is already chronological within every group.
    for row in unapplied:
        dates[row["customer"], row["currency"], row["unapplied"]].append(row["date"])
    for row in unapplied:
        key = row["customer"], row["currency"], row["unapplied"]
        group = balances[key]
        count = bisect_right(group, row["date"], key=lambda pair: pair[0])
        unique = count == 1 and len(dates[key]) - bisect_left(dates[key], group[0][0]) == 1
        row.update(candidate_count=count, candidate_invoice=group[0][1] if unique else None,
                   match_status="unique" if unique else "ambiguous" if count else "none")


def reconcile(data, cutoff):
    as_of = day(cutoff)
    try:
        source = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("receivables JSON nesting is too deep") from exc
    fields(source, "schema_version invoices settlements")
    require(type(source["schema_version"]) is int and source["schema_version"] == 1, "unsupported receivables schema")
    for key in ("invoices", "settlements"):
        require(isinstance(source[key], list) and len(source[key]) <= 5000, "at most 5000 rows per collection")
    seen, invoices, settlements = set(), {}, []
    for row in source["invoices"]:
        fields(row, "id customer currency issued due amount")
        i = identity(row, seen)
        issued, due = day(row["issued"]), day(row["due"])
        require(issued <= due, "invoice due date precedes issue")
        invoices[i] = (row, issued, due, amount(row["amount"]))
    # Validate the complete supplied ledger, while separating facts available by cutoff.
    for row in source["settlements"]:
        fields(row, "id kind customer currency date amount allocations")
        ident = identity(row, seen)
        require(row["kind"] in ("payment", "credit_note"), "invalid settlement kind")
        dt, total = day(row["date"]), amount(row["amount"])
        require(isinstance(row["allocations"], dict) and len(row["allocations"]) <= 5000, "invalid allocation map")
        alloc = {}
        for i, raw in row["allocations"].items():
            require(i in invoices, "allocation references unknown invoice")
            inv, issued, _, _ = invoices[i]
            require(issued <= dt, "allocation precedes invoice")
            require(row["customer"] == inv["customer"] and row["currency"] == inv["currency"],
                    "allocation customer and currency must match invoice")
            alloc[i] = amount(raw)
        require(sum(alloc.values()) <= total, "allocations exceed settlement")
        settlements.append((dt, ident, row, total, alloc))

    def totals():
        return {key: Decimal(0) for key in ("invoiced", "cash_received", "credit_notes", "cash_applied",
                "credit_applied", "open", "overdue", "unapplied_cash", "unapplied_credit")}
    currencies = defaultdict(totals)
    exposures = defaultdict(lambda: defaultdict(Decimal))
    aged = defaultdict(lambda: dict.fromkeys(BUCKETS, Decimal(0)))
    paid, credited, lifetime = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
    open_items, schedule, unapplied, reconciliation = [], [], [], []
    for dt, ident, row, total, allocations in sorted(settlements, key=lambda item: (item[0], item[1])):
        for i, part in allocations.items():
            lifetime[i] += part
            require(lifetime[i] <= invoices[i][3], "allocations exceed invoice face value")
        if dt > as_of:
            continue
        is_pay = row["kind"] == "payment"
        c = currencies[row["currency"]]
        c["cash_received" if is_pay else "credit_notes"] += total
        used = sum(allocations.values(), Decimal(0))
        c["cash_applied" if is_pay else "credit_applied"] += used
        remainder = total - used
        c["unapplied_cash" if is_pay else "unapplied_credit"] += remainder
        if remainder:
            unapplied.append({"id": ident, "date": row["date"], "kind": row["kind"], "customer": row["customer"], "currency": row["currency"], "unapplied": remainder})
        for i, part in allocations.items():
            (paid if is_pay else credited)[i] += part
            reconciliation.append({"settlement": ident, "invoice": i, "currency":row["currency"], "date": dt.isoformat(), "kind": row["kind"], "amount": part})
    for i, (inv, issued, due, face) in sorted(invoices.items()):
        if issued > as_of:
            continue
        curr, customer = inv["currency"], inv["customer"]
        balance = face - paid[i] - credited[i]
        days = (as_of - due).days
        c = currencies[curr]
        c["invoiced"] += face
        c["open"] += balance
        if days > 0:
            c["overdue"] += balance
        if balance:
            bucket = age_bucket(days)
            aged[curr][bucket] += balance
            exposures[curr][customer] += balance
            entry = {"invoice": i, "customer":customer, "currency":curr, "due":due.isoformat(), "face":face,
                     "cash_applied":paid[i], "credit_applied":credited[i], "open":balance, "days_past_due":max(0, days), "bucket":bucket}
            open_items.append(entry)
            if -30 <= days <= 0:
                schedule.append({"invoice":i,"currency":curr,"customer":customer,"due":due.isoformat(),"open":balance})
    _review_unapplied(unapplied, open_items, invoices)
    for curr,c in currencies.items():
        require(c["invoiced"] == c["open"]+c["cash_applied"]+c["credit_applied"], "invoice cross-foot failed")
        require(c["cash_received"] == c["cash_applied"]+c["unapplied_cash"], "payment cross-foot failed")
        require(c["credit_notes"] == c["credit_applied"]+c["unapplied_credit"], "credit cross-foot failed")
    return {"format":"blitz-receivables.v1","result":"complete","as_of":cutoff,"input_sha256":sha256(data).hexdigest(),
            "by_currency":dict(sorted(currencies.items())),"age_buckets":{c:aged[c] for c in sorted(currencies)},
            "customer_exposure":{c:[{"customer":k,"open":v} for k,v in sorted(exposures[c].items(),key=lambda kv:(-kv[1],kv[0]))] for c in sorted(currencies)},
            "open_invoices":open_items,"overdue_review_queue":sorted([r for r in open_items if r["days_past_due"]],key=lambda r:(r["currency"],-r["days_past_due"],-r["open"],r["invoice"])),
            "due_within_30_days":sorted(schedule,key=lambda r:(r["due"],r["currency"],r["invoice"])), "unapplied":unapplied,"allocation_history":reconciliation,
            "excluded_after_cutoff":{"invoices":sum(v[1]>as_of for v in invoices.values()),"settlements":sum(s[0]>as_of for s in settlements)},
            "limits":"Supplied unverified records only. Open invoices are neither cash nor collection predictions. Exact matches are review candidates only. Unapplied balances are not silently netted. No FX, fees, tax, write-off, refund, reversal, collection message, or external posting."}


def assess(path, cutoff):
    return reconcile(read_local(path), cutoff)
