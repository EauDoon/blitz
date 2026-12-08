"""Amount held for local review on each open invoice, with dated dispute history."""
from collections import defaultdict
from decimal import Decimal, localcontext

from company import valid_label
from receivables import day
from verify_archive import require


ZERO = Decimal(0)
TOTAL_FIELDS = ("open", "held", "outside_claim", "excess_claim")


def exposure(open_amount, case):
    """Partition an invoice's replayed open amount using its single active case."""
    if case is None:
        return {"held": ZERO, "outside_claim": open_amount, "excess_claim": ZERO,
                "nominal": None, "scope": "no_claim"}
    if "claim_amount" not in case:
        return {"held": open_amount, "outside_claim": ZERO, "excess_claim": ZERO,
                "nominal": None, "scope": "whole_invoice"}
    nominal = case["claim_amount"]
    held = min(open_amount, nominal)
    with localcontext() as ctx:
        ctx.prec = max(28, ctx.prec)
        return {"held": held, "outside_claim": open_amount - held, "excess_claim": nominal - held,
                "nominal": nominal, "scope": "amount"}


def case_summary(ident, case):
    keys = ("owner", "reason", "date", "resolved", "resolution", "resolution_evidence",
            "claim_amount", "original_amount", "claim_reference", "source_sha256")
    summary = {"id": ident, **{k: case[k] for k in keys if k in case}}
    if "amendments" in case:
        summary["amendments"] = [{k: amendment[k] for k in ("date", "amount", "reason", "evidence")}
                                 for amendment in case["amendments"]]
    return summary


def register_view(scope, cutoff, customer=None):
    """Show open invoices and settled invoices with cases. Known customers may have neither."""
    day(cutoff)
    if customer is not None:
        valid_label(customer, "customer")
    invoices = {ident: row for ident, row in scope["invoices"].items()
                if customer is None or row["customer"] == customer}
    require(customer is None or invoices or any(row["customer"] == customer for row in scope["receipts"].values()),
            "customer has no records at this cutoff")
    cases = defaultdict(list)
    for ident, case in scope["disputes"].items():
        if case["invoice"] in invoices:
            cases[case["invoice"]].append((ident, case))
    rows, totals = [], {}
    with localcontext() as ctx:
        ctx.prec = max(28, ctx.prec)
        for ident, invoice in sorted(invoices.items()):
            history = cases.get(ident, [])
            if not invoice["open"] and not history:
                continue
            ordered = sorted(history, key=lambda pair: (pair[1]["date"], pair[1].get("sequence", 0), pair[0]))
            active = [(key, case) for key, case in ordered if not case.get("resolved")]
            require(len(active) <= 1, "multiple active disputes on invoice " + ident)
            active_id, active_case = active[0] if active else (None, None)
            currency = invoice["currency"]
            row = {"invoice": ident, "customer": invoice["customer"], "currency": currency, "due": invoice["due"],
                   "open": invoice["open"], "active_dispute": active_id, **exposure(invoice["open"], active_case),
                   "cases": [case_summary(key, case) for key, case in ordered]}
            row["needs_claim_review"] = row["excess_claim"] > 0
            rows.append(row)
            summary = totals.setdefault(currency, dict.fromkeys(TOTAL_FIELDS, ZERO))
            for key in TOTAL_FIELDS:
                summary[key] += row[key]
    return {"result": "complete", "as_of": cutoff, "customer": customer,
            "by_currency": dict(sorted(totals.items())), "invoices": rows}
