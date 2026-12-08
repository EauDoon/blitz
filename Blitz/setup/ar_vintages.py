"""Measure the observed conversion of issued invoice face to applied cash at fixed ages."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN, localcontext

from ar_views import application_movements
from company import valid_label
from receivables import day
from verify_archive import require


ZERO = Decimal(0)
GROSS = ("cash_applied", "cash_reversed", "credit_applied", "credit_reversed")
AMOUNTS = (*GROSS, "net_cash", "net_credit", "open")


def empty_horizon(age):
    return {"days": age, "mature_count": 0, "mature_face": ZERO, "immature_count": 0,
            "immature_face": ZERO, **dict.fromkeys(AMOUNTS, ZERO)}


def observe(invoice, activity, horizons, cutoff, with_details):
    """Consume movements once, in dated journal order, across increasing horizons."""
    face = invoice["amount"]
    issued = day(invoice["issued"]).toordinal()
    gross = dict.fromkeys(GROSS, ZERO)
    cursor = 0
    observations = []
    for row in horizons:
        target = issued + row["days"]
        if target > cutoff:
            row["immature_count"] += 1
            row["immature_face"] += face
            if with_details:
                observations.append({"days": row["days"], "mature": False, "observed_through": None})
            continue
        end = date.fromordinal(target).isoformat()
        while cursor < len(activity) and activity[cursor]["date"] <= end:
            movement = activity[cursor]
            gross[movement["kind"]] += abs(movement["change"])
            cursor += 1
        net_cash = gross["cash_applied"] - gross["cash_reversed"]
        net_credit = gross["credit_applied"] - gross["credit_reversed"]
        remaining = face - net_cash - net_credit
        require(min(net_cash, net_credit, remaining) >= 0, "invoice application history does not reconcile")
        values = dict(gross, net_cash=net_cash, net_credit=net_credit, open=remaining)
        row["mature_count"] += 1
        row["mature_face"] += face
        for field, value in values.items():
            row[field] += value
        if with_details:
            observations.append({"days": row["days"], "mature": True, "observed_through": end, **values})
    return observations


def vintages(scope, issued_from, issued_through, as_of, days, customer=None, details=False,
             after_invoice=None, limit=None):
    first, last, cutoff = day(issued_from), day(issued_through), day(as_of)
    require(first <= last <= cutoff, "issue window must be ordered and end on or before the as-of date")
    require(isinstance(days, (list, tuple)) and 1 <= len(days) <= 12 and
            all(type(value) is int and 0 <= value <= 3650 for value in days) and len(set(days)) == len(days),
            "supply 1 to 12 distinct invoice ages from 0 to 3650 days")
    if customer is not None:
        valid_label(customer, "customer")
        require(any(r["customer"] == customer for r in scope["invoices"].values() if r["issued"] <= as_of)
                or any(r["customer"] == customer for r in scope["receipts"].values() if r["date"] <= as_of),
                "customer has no records at this cutoff")
    ages = sorted(days)
    selected = {key: invoice for key, invoice in scope["invoices"].items()
                if issued_from <= invoice["issued"] <= issued_through and
                (customer is None or invoice["customer"] == customer)}
    require(details or (after_invoice is None and limit is None), "invoice paging requires --details")
    page, next_after = set(), None
    if details:
        size = 100 if limit is None else limit
        require(type(size) is int and 1 <= size <= 500, "detail page size must be 1 to 500")
        require(after_invoice is None or after_invoice in selected, "detail cursor is outside the selected invoices")
        keys = sorted(key for key in selected if after_invoice is None or key > after_invoice)
        page = set(keys[:size])
        next_after = keys[size - 1] if len(keys) > size else None
    with localcontext() as ctx:
        # The bounded AR journal permits at most 25,000 events and positive 12+6-digit amounts.
        # Keep enough precision for the exact sums and six-place percentage rounding at half ties.
        ctx.prec = max(60, ctx.prec)
        postings = defaultdict(list)
        for key, movement in application_movements(scope, selected):
            if movement["date"] <= as_of:
                postings[key].append(movement)
        cohorts, invoices = {}, []
        for key, invoice in sorted(selected.items()):
            month, currency = invoice["issued"][:7], invoice["currency"]
            if (month, currency) not in cohorts:
                cohorts[month, currency] = {"issued_month": month, "currency": currency, "invoice_count": 0,
                                            "face": ZERO, "horizons": [empty_horizon(age) for age in ages]}
            cohort = cohorts[month, currency]
            cohort["invoice_count"] += 1
            cohort["face"] += invoice["amount"]
            activity = sorted(postings.get(key, []), key=lambda r: (r["date"], r["sequence"]))
            observations = observe(invoice, activity, cohort["horizons"], cutoff.toordinal(), key in page)
            if key in page:
                invoices.append({"invoice": key, "customer": invoice["customer"], "currency": currency,
                                 "issued": invoice["issued"], "face": invoice["amount"],
                                 "activity": activity, "horizons": observations})

        for cohort in cohorts.values():
            for row in cohort["horizons"]:
                face = row["mature_face"]
                require(face + row["immature_face"] == cohort["face"] and
                        row["mature_count"] + row["immature_count"] == cohort["invoice_count"] and
                        face == row["net_cash"] + row["net_credit"] + row["open"], "cohort control mismatch")
                row["cash_rate_pct"] = ((100 * row["net_cash"] / face).quantize(Decimal("0.000001"),
                                       rounding=ROUND_HALF_EVEN) if face else None)

    result = {"result": "complete", "issued_from": issued_from, "issued_through": issued_through, "as_of": as_of,
              "customer": customer, "days": ages, "age_basis": "calendar days since issue, inclusive of observation day",
              "cohorts": [cohorts[key] for key in sorted(cohorts)]}
    if details:
        result.update(invoices=invoices, next_after_invoice=next_after)
    return result
