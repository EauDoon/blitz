"""Read models for an already replayed, date-scoped receivables workspace."""
from collections import defaultdict
from decimal import Decimal, localcontext

from ar_claim_views import exposure
from receivables import BUCKETS, age_bucket, day
from verify_archive import require


def customer_records(records, customer):
    return {key: row for key, row in records.items()
            if customer is None or row["customer"] == customer}


def application_movements(scope, invoice_ids):
    """Yield signed changes to open face from original allocations and their dated reversals."""
    for key, app in scope["applications"].items():
        ident = app["invoice"]
        if ident not in invoice_ids:
            continue
        settlement = app["settlement"]
        basis = "cash" if scope["receipts"][settlement]["kind"] == "payment" else "credit"
        yield ident, {"kind": basis + "_applied", "date": app["date"], "sequence": app["sequence"],
                      "id": key, "settlement": settlement, "change": -app["amount"]}
        if app["reversed"]:
            yield ident, {"kind": basis + "_reversed", "date": app["reversed"],
                          "sequence": app["reversal_sequence"], "id": key,
                          "settlement": settlement, "change": app["amount"]}


def report(scope, cutoff, customer=None):
    """Reconcile active allocations with both sides of the ledger at the cutoff."""
    as_of = day(cutoff)
    invoices = customer_records(scope["invoices"], customer)
    receipts = customer_records(scope["receipts"], customer)
    currencies = sorted({r["currency"] for r in (*invoices.values(), *receipts.values())})
    fields = ("invoiced", "cash_received", "credit_notes", "cash_applied", "credit_applied",
              "unapplied_cash", "unapplied_credit", "open", "overdue")
    totals = {currency: dict.fromkeys(fields, Decimal(0)) for currency in currencies}
    buckets = {currency: dict.fromkeys(BUCKETS, Decimal(0)) for currency in currencies}
    allocated_by_invoice = defaultdict(Decimal)
    allocated_by_receipt = defaultdict(Decimal)
    for app in scope["applications"].values():
        if app["invoice"] not in invoices or app.get("reversed"):
            continue
        require(app["settlement"] in receipts, "application outside customer scope")
        invoice = invoices[app["invoice"]]
        receipt = receipts[app["settlement"]]
        require((receipt["customer"], receipt["currency"]) == (invoice["customer"], invoice["currency"]),
                "application customer or currency mismatch")
        allocated_by_invoice[app["invoice"]] += app["amount"]
        allocated_by_receipt[app["settlement"]] += app["amount"]
        field = "cash_applied" if receipt["kind"] == "payment" else "credit_applied"
        totals[receipt["currency"]][field] += app["amount"]

    open_invoices = []
    for invoice_id, row in sorted(invoices.items()):
        require(0 <= row["open"] <= row["amount"] and
                row["open"] + allocated_by_invoice[invoice_id] == row["amount"],
                "invoice balance does not reconcile: " + invoice_id)
        currency = row["currency"]
        totals[currency]["invoiced"] += row["amount"]
        totals[currency]["open"] += row["open"]
        if row["open"]:
            days_late = (as_of - day(row["due"])).days
            bucket = age_bucket(days_late)
            buckets[currency][bucket] += row["open"]
            if days_late > 0:
                totals[currency]["overdue"] += row["open"]
            open_invoices.append({"invoice": invoice_id, "customer": row["customer"],
                                  "currency": currency, "due": row["due"], "open": row["open"],
                                  "bucket": bucket, "days_past_due": max(days_late, 0)})

    unapplied = []
    for receipt_id, row in sorted(receipts.items()):
        require(0 <= row["unapplied"] <= row["amount"] and
                row["unapplied"] + allocated_by_receipt[receipt_id] == row["amount"],
                "settlement balance does not reconcile: " + receipt_id)
        currency = row["currency"]
        cash = row["kind"] == "payment"
        totals[currency]["cash_received" if cash else "credit_notes"] += row["amount"]
        totals[currency]["unapplied_cash" if cash else "unapplied_credit"] += row["unapplied"]
        if row["unapplied"]:
            unapplied.append({"settlement": receipt_id, "customer": row["customer"], "currency": currency,
                              "kind": row["kind"], "date": row["date"], "unapplied": row["unapplied"]})
    return {"result": "complete", "as_of": cutoff, "by_currency": totals, "age_buckets": buckets,
            "open_invoices": open_invoices, "unapplied": unapplied}


def invoice_queue(items):
    """Keep the most urgent case first and count each queued balance only once."""
    invoices = {}
    totals = {}
    shared = ("invoice", "customer", "currency", "open")
    for item in items:
        ident = item["invoice"]
        currency = item["currency"]
        if ident not in invoices:
            invoices[ident] = {**{key: item[key] for key in shared}, "cases": []}
            bucket = totals.setdefault(currency, {"invoice_count": 0, "case_count": 0, "open": Decimal(0)})
            bucket["invoice_count"] += 1
            bucket["open"] += item["open"]
        totals[currency]["case_count"] += 1
        invoices[ident]["cases"].append({k: v for k, v in item.items() if k not in shared})
    return {"invoices": list(invoices.values()), "by_currency": totals}


def work_queue(scope, cutoff, by_invoice=False, *, owner=None, unassigned=False):
    """Show open disputes, unclosed promises, assigned follow-ups and uncovered arrears."""
    day(cutoff)
    holds = defaultdict(list)
    items = []
    covered = set()

    def add(kind, case_id, invoice_id, owner, due, status, **details):
        invoice = scope["invoices"][invoice_id]
        items.append({"kind": kind, "case": case_id, "invoice": invoice_id,
                      "customer": invoice["customer"], "owner": owner, "currency": invoice["currency"],
                      "open": invoice["open"], "due": due, "status": status,
                      "blocking_disputes": sorted(holds[invoice_id]) if kind not in ("dispute", "claim_residual") else [],
                      **details})
        covered.add(invoice_id)

    for case_id, case in scope["disputes"].items():
        if not case.get("resolved"):
            invoice_id = case["invoice"]
            holds[invoice_id].append(case_id)
            invoice = scope["invoices"][invoice_id]
            amounts = exposure(invoice["open"], case) if "claim_amount" in case else {}
            status = "review_claim_excess" if amounts.get("excess_claim") else "resolve_dispute"
            add("dispute", case_id, invoice_id, case["owner"], case["date"], status,
                reason=case["reason"], **amounts)
            if amounts.get("outside_claim") and invoice["due"] < cutoff:
                add("claim_residual", case_id, invoice_id, None, invoice["due"], "review_outside_claim",
                    work_amount=amounts["outside_claim"], **amounts)

    assigned = {task["invoice"] for task in scope["tasks"].values() if not task.get("done")}
    for collection, kind, closed_field in (("promises", "promise", "closed"), ("tasks", "task", "done")):
        for case_id, case in scope[collection].items():
            reversed_evidence = (kind == "promise" and case.get("outcome") == "evidence_reversed"
                                 and not case.get("reviewed"))
            if case.get(closed_field) and not reversed_evidence:
                continue
            invoice_id = case["invoice"]
            due = case["due"]
            invoice = scope["invoices"][invoice_id]
            if reversed_evidence:
                status = "review_reversed_evidence"
            elif holds[invoice_id]:
                status = "on_hold"
            elif invoice["open"] == 0:
                status = "reconcile_closed_balance"
            elif due < cutoff:
                status = "unconfirmed_past_due" if kind == "promise" else "overdue"
            elif due == cutoff:
                status = "due_today"
            else:
                status = "upcoming"
            details = {"promised": case["amount"]} if kind == "promise" else {"note": case["note"]}
            if reversed_evidence:
                basis = case["basis"]
                details["basis"] = basis
                if isinstance(basis, list):
                    support = [(key, scope["applications"][key]) for key in basis]
                    details["remaining_evidence_amount"] = sum(
                        (app["amount"] for _, app in support if not app["reversed"]), Decimal(0))
                    details["reversed_applications"] = [
                        {"application": key, "settlement": app["settlement"], "date": app["reversed"],
                         "amount": app["amount"]} for key, app in support if app["reversed"]]
            add(kind, case_id, invoice_id, case["owner"], due, status, **details)
            if (kind == "promise" and not reversed_evidence and not holds[invoice_id]
                    and invoice_id not in assigned and invoice["due"] < cutoff
                    and invoice["open"] > case["amount"]):
                # The face of an active promise is the most it can cover. No cash is inferred.
                with localcontext() as ctx:
                    ctx.prec = max(ctx.prec, 28)
                    remainder = invoice["open"] - case["amount"]
                add("promise_residual", case_id, invoice_id, None, invoice["due"], "review_outside_promise",
                    work_amount=remainder, promised=case["amount"])

    for invoice_id, invoice in scope["invoices"].items():
        if invoice_id not in covered and invoice["open"] and invoice["due"] < cutoff:
            add("invoice", invoice_id, invoice_id, None, invoice["due"], "needs_assignment")

    priority = ("review_claim_excess", "resolve_dispute", "review_outside_claim", "review_reversed_evidence", "unconfirmed_past_due", "overdue", "needs_assignment",
                "due_today", "review_outside_promise", "reconcile_closed_balance", "on_hold", "upcoming")
    items.sort(key=lambda row: (priority.index(row["status"]), row["due"], row["invoice"],
                                row["kind"], row["case"]))
    # Build dispute and assignment context across the full ledger before selecting a handoff.
    selection = {}
    if owner is not None:
        require(owner.strip() and not unassigned, "provide one nonblank queue owner")
        items = [item for item in items if item["owner"] == owner]
        selection = {"owner": owner}
    elif unassigned:
        items = [item for item in items if item["owner"] is None]
        selection = {"unassigned": True}
    view = invoice_queue(items) if by_invoice else {"items": items}
    return {"result": "complete", "as_of": cutoff, **selection, **view}


def statement(scope, cutoff, customer):
    """Produce an exact-customer financial statement for local review."""
    require(isinstance(customer, str) and customer.strip(), "customer is required for a statement")
    invoices = customer_records(scope["invoices"], customer)
    receipts = customer_records(scope["receipts"], customer)
    require(bool(invoices or receipts), "customer has no records at this cutoff")
    summary = report(scope, cutoff, customer)
    trail = []
    for key, row in invoices.items():
        trail.append({"date": row["issued"], "kind": "invoice", "id": key, "due": row.get("original_due", row["due"]),
                      "currency": row["currency"], "amount": row["amount"]})
        for change in row.get("terms_changes", []):
            trail.append({"kind": "terms_amendment", "invoice": key, "currency": row["currency"],
                          **{k: change[k] for k in ("id", "date", "sequence", "previous_due", "new_due")}})
    for key, row in receipts.items():
        trail.append({"date": row["date"], "kind": row["kind"], "id": key,
                      "currency": row["currency"], "amount": row["amount"]})
    for key, app in scope["applications"].items():
        if app["invoice"] not in invoices:
            continue
        detail = {"id": key, "settlement": app["settlement"], "invoice": app["invoice"],
                  "currency": invoices[app["invoice"]]["currency"], "amount": app["amount"]}
        trail.append({"date": app["date"], "kind": "application", **detail})
        if app.get("reversed"):
            trail.append({"date": app["reversed"], "kind": "reversal", **detail})
    # A replay date has no time of day. Group document types consistently within each date.
    order = ("invoice", "payment", "credit_note", "application", "reversal", "terms_amendment")
    trail.sort(key=lambda row: (row["date"], order.index(row["kind"]), row.get("sequence", 0), row["id"]))
    return {**summary, "customer": customer, "document_trail": trail}
