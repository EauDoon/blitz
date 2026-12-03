"""Apply dated local AR operations to an in-memory ledger. Decimal values stay exact."""
from collections import defaultdict
from decimal import Decimal
import re

from company import valid_label
from receivables import amount, day, fields
from verify_archive import require


MAX_PROMISE_APPLICATIONS = 100


def empty():
    return {name: {} for name in ("invoices", "receipts", "applications", "disputes",
                                  "promises", "tasks", "closes", "ids", "active", "promise_basis",
                                  "remittances", "advice_keys", "matched_receipts", "remittance_groups",
                                  "bank_reviews", "bank_periods", "claim_references", "credit_decisions",
                                  "current_credit", "customer_open", "credit_exceptions",
                                  "exception_revocations", "exception_targets", "terms_amendments")}


def get(scope, collection, ident):
    valid_label(ident, collection)
    require(ident in scope[collection], f"unknown {collection} reference: {ident}")
    return scope[collection][ident]


def register(scope, collection, event, **values):
    ident = valid_label(event["id"], "id")
    require(ident not in scope["ids"], f"duplicate record id: {ident}")
    scope["ids"][ident] = collection
    scope[collection][ident] = {**event, **values, "sequence": scope.get("sequence", 0) + 1}


def label(event, *keys):
    for key in keys:
        valid_label(event[key], key)


def due_after(event):
    require(day(event["due"]) >= day(event["date"]), "due date precedes event")


def post_document(scope, event):
    invoice = event["type"] == "invoice"
    document_fields = "due" if invoice else "kind"
    if invoice and "credit_exception" in event:
        document_fields += " credit_exception"
    fields(event, "type id customer currency date amount " + document_fields)
    label(event, "customer")
    require(isinstance(event["currency"], str) and re.fullmatch("[A-Z]{3}", event["currency"]), "invalid currency")
    value = amount(event["amount"])
    if invoice:
        from ar_credit import check_invoice
        due_after(event)
        key = (event["customer"], event["currency"])
        proposed_open = scope["customer_open"].get(key, Decimal(0)) + value
        authorization = check_invoice(scope, event, proposed_open)
        register(scope, "invoices", event, issued=event["date"], amount=value, open=value)
        scope["customer_open"][key] = proposed_open
        if authorization is not None:
            authorization["used"] = {"date": event["date"], "invoice": event["id"], "resulting_open": proposed_open}
    else:
        require(event["kind"] in ("payment", "credit_note"), "unknown settlement kind")
        register(scope, "receipts", event, amount=value, unapplied=value)


def apply_receipt(scope, event):
    fields(event, "type id date settlement invoice amount")
    invoice = get(scope, "invoices", event["invoice"])
    receipt = get(scope, "receipts", event["settlement"])
    require((receipt["customer"], receipt["currency"]) == (invoice["customer"], invoice["currency"]),
            "customer and currency must match")
    value = amount(event["amount"])
    require(value <= invoice["open"] and value <= receipt["unapplied"], "allocation exceeds available balance")
    register(scope, "applications", event, amount=value, reversed=None)
    invoice["open"] -= value
    scope["customer_open"][(invoice["customer"], invoice["currency"])] -= value
    receipt["unapplied"] -= value
    receipt.setdefault("applications", []).append(event["id"])


def reverse(scope, event):
    fields(event, "type date application reason")
    label(event, "reason")
    app = get(scope, "applications", event["application"])
    require(app["reversed"] is None, "application already reversed")
    app.update(reversed=event["date"], reversal_reason=event["reason"],
               reversal_sequence=scope.get("sequence", 0) + 1)
    scope["receipts"][app["settlement"]]["unapplied"] += app["amount"]
    invoice = scope["invoices"][app["invoice"]]
    invoice["open"] += app["amount"]
    scope["customer_open"][(invoice["customer"], invoice["currency"])] += app["amount"]
    promise_id = scope["promise_basis"].get(event["application"])
    if promise_id is not None:
        promise = scope["promises"][promise_id]
        promise.update(outcome="evidence_reversed", evidence_reversed=event["date"])
        # A disposition covers only reversals known when the review was recorded.
        promise.pop("reviewed", None)
        promise.pop("review_outcome", None)


def open_case(scope, event):
    kind = event["type"]
    suffix = {"dispute": "reason", "promise": "due amount", "task": "due note"}[kind]
    fields(event, "type id date invoice owner " + suffix)
    label(event, "owner")
    invoice = get(scope, "invoices", event["invoice"])
    require(invoice["open"] > 0, "invoice settled")
    key = (kind, event["invoice"])
    if kind != "task":
        require(key not in scope["active"], "case already active")
        scope["active"][key] = event["id"]
    if kind == "dispute":
        label(event, "reason")
        register(scope, "disputes", event, resolved=None)
    elif kind == "promise":
        due_after(event)
        value = amount(event["amount"])
        require(value <= invoice["open"], "promise exceeds open balance")
        register(scope, "promises", event, amount=value, closed=None)
    else:
        due_after(event)
        label(event, "note")
        register(scope, "tasks", event, done=None)


def confirm_promise(scope, case, event):
    single = "application" in event
    applications = [event["application"]] if single else event["applications"]
    require(isinstance(applications, list) and 1 <= len(applications) <= MAX_PROMISE_APPLICATIONS,
            f"cite 1 to {MAX_PROMISE_APPLICATIONS} distinct cash applications")
    cited = set()
    total = Decimal(0)
    for application_id in applications:
        app = get(scope, "applications", application_id)
        receipt = scope["receipts"][app["settlement"]]
        require(application_id not in cited, "duplicate promise application")
        require(app["invoice"] == case["invoice"] and not app["reversed"] and receipt["kind"] == "payment"
                and case["sequence"] < receipt["sequence"]
                and case["date"] <= receipt["date"] <= app["date"] <= case["due"]
                and application_id not in scope["promise_basis"],
                "promise needs unused qualifying cash applications")
        cited.add(application_id)
        total += app["amount"]
    require(total >= case["amount"], "cash applications cover less than the promise amount")
    scope["promise_basis"].update(dict.fromkeys(applications, event["promise"]))
    case["basis"] = applications[0] if single else list(applications)


def finish_case(scope, event):
    kind = event["type"]
    if kind == "resolve":
        case = get(scope, "disputes", event.get("dispute"))
        quantified = "claim_amount" in case
        fields(event, "type date dispute resolution" + (" evidence" if quantified else ""))
        label(event, "resolution")
        require(case["resolved"] is None, "dispute already resolved")
        if quantified:
            label(event, "evidence")
            case["resolution_evidence"] = event["evidence"]
        case.update(resolved=event["date"], resolution=event["resolution"])
        del scope["active"][("dispute", case["invoice"])]
    elif kind == "complete":
        fields(event, "type date task outcome")
        label(event, "outcome")
        case = get(scope, "tasks", event["task"])
        require(case["done"] is None, "task already complete")
        case.update(done=event["date"], outcome=event["outcome"])
    else:
        kept = event.get("outcome") == "kept"
        basis_field = "application" if "application" in event else "applications"
        fields(event, "type date promise outcome " + (basis_field if kept else "reason"))
        case = get(scope, "promises", event["promise"])
        require(case["closed"] is None, "promise already closed")
        if kept:
            confirm_promise(scope, case, event)
        else:
            require(event["outcome"] == "withdrawn", "invalid promise outcome")
            label(event, "reason")
            case["reason"] = event["reason"]
        case.update(closed=event["date"], outcome=event["outcome"])
        del scope["active"][("promise", case["invoice"])]


def review_promise(scope, event):
    fields(event, "type date promise outcome")
    label(event, "outcome")
    case = get(scope, "promises", event["promise"])
    require(case.get("outcome") == "evidence_reversed" and not case.get("reviewed"),
            "no pending reversal review")
    case.update(reviewed=event["date"], review_outcome=event["outcome"])


def close_period(scope, event):
    fields(event, "type id date controls")
    cols = ("open", "unapplied_cash", "unapplied_credit")
    actual = defaultdict(lambda: dict.fromkeys(cols, Decimal(0)))
    for row in scope["invoices"].values():
        actual[row["currency"]]["open"] += row["open"]
    for row in scope["receipts"].values():
        col = "unapplied_cash" if row["kind"] == "payment" else "unapplied_credit"
        actual[row["currency"]][col] += row["unapplied"]
    controls = event["controls"]
    require(isinstance(controls, dict) and controls and set(controls) == set(actual),
            "close must have controls for every currency in the ledger")
    for currency, row in controls.items():
        fields(row, " ".join(cols))
        for key in cols:
            raw = row[key]
            require(isinstance(raw, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,6})?", raw)
                    and Decimal(raw) == actual[currency][key], f"period control mismatch: {currency} {key}")
    register(scope, "closes", event)
    scope["closed_through"] = event["date"]


def handle_subledger_close(scope, event):
    from ar_close import record
    record(scope, event)


def handle_invoice_terms(scope, event):
    from ar_terms import record
    record(scope, event)


def handle_credit_exception(scope, event):
    from ar_credit_exceptions import record
    record(scope, event)


def handle_credit_decision(scope, event):
    from ar_credit import record
    record(scope, event)


def handle_claim(scope, event):
    from ar_claims import amend, record
    if event["type"] == "record-dispute-claim":
        record(scope, event)
    else:
        amend(scope, event)


def handle_bank_review(scope, event):
    from ar_bank import record, withdraw
    if event["type"] == "withdraw-bank-review":
        withdraw(scope, event)
    else:
        record(scope, event)


def handle_remittance(scope, event):
    if event["type"] in ("stage-remittance-group", "qualify-remittance-group"):
        from ar_groups import record
    else:
        from ar_remittances import record
    record(scope, event)


OPERATIONS = {"invoice": post_document, "receipt": post_document, "apply": apply_receipt, "reverse": reverse,
              "record-dispute-claim": handle_claim, "amend-dispute-claim": handle_claim,
              "dispute": open_case, "promise": open_case, "task": open_case, "resolve": finish_case,
              "complete": finish_case, "promise-outcome": finish_case, "close": close_period,
              "record-subledger-close": handle_subledger_close, "record-credit-decision": handle_credit_decision,
              "record-credit-exception": handle_credit_exception, "record-invoice-terms": handle_invoice_terms,
              "review-promise": review_promise, "stage-remittance": handle_remittance,
              "qualify-remittance": handle_remittance, "stage-remittance-group": handle_remittance,
              "qualify-remittance-group": handle_remittance, "record-bank-review": handle_bank_review,
              "withdraw-bank-review": handle_bank_review, "record-payout-review": handle_bank_review}


def apply(scope, event):
    require(isinstance(event, dict), "expected an event object")
    kind = event.get("type")
    require(isinstance(kind, str) and kind in OPERATIONS, "unknown AR operation")
    when = event.get("date")
    day(when)
    require(when >= scope.get("last_date", ""), "effective dates must follow journal order")
    require(when > scope.get("closed_through", ""), "date falls in a closed period")
    OPERATIONS[kind](scope, event)
    scope["last_date"] = when
    scope["sequence"] = scope.get("sequence", 0) + 1
