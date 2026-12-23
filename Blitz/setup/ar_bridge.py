"""Compare independent open-item extracts and explain the interval in local book entries."""
from decimal import Decimal

from ar_journal import FORMAT, digest, journal, status, workspace
from ar_open_items import parse_snapshot
from ar_views import application_movements
from company import read_local
from verify_archive import require


ACTIVITY = ("issued", "cash_applied", "credit_applied", "cash_reversed", "credit_reversed")
ZERO = Decimal(0)


def compare_endpoint(snapshot, books, balance_field, raw):
    items = snapshot["items"]
    open_books = {key: row for key, row in books.items() if row[balance_field] > 0}
    differences = []
    for key in sorted(items.keys() | open_books.keys()):
        supplied = items.get(key)
        ledger = open_books.get(key)
        expected = None
        if ledger:
            expected = {"invoice": key, "customer": ledger["customer"], "due": ledger[balance_field + "_due"],
                        "open": ledger[balance_field]}
        if supplied == expected:
            continue
        if expected is None:
            issues = ["only_in_extract"]
        elif supplied is None:
            issues = ["only_in_books"]
        else:
            issues = [field for field in ("customer", "due", "open") if expected[field] != supplied[field]]
        differences.append({"invoice": key, "fields": issues, "books": expected, "extract": supplied})

    books_total = sum((row[balance_field] for row in open_books.values()), ZERO)
    extract_total = sum((row["open"] for row in items.values()), ZERO)
    return {"as_of": snapshot["as_of"], "sha256": digest(raw), "book_count": len(open_books),
            "extract_count": len(items), "book_total": books_total, "extract_total": extract_total,
            "extract_minus_books": extract_total - books_total, "differences": differences}


def interval(scope, opening_day, currency):
    books = {}
    for key, invoice in scope["invoices"].items():
        if invoice["currency"] != currency:
            continue
        before = invoice["issued"] <= opening_day
        term_changes = [{k: change[k] for k in ("id", "date", "sequence", "previous_due", "new_due")}
                        for change in invoice.get("terms_changes", []) if change["date"] > opening_day]
        opening_due = term_changes[0]["previous_due"] if term_changes else invoice["due"]
        books[key] = {"invoice": key, "customer": invoice["customer"], "due": invoice["due"],
                      "opening_due": opening_due if before else None, "closing_due": invoice["due"],
                      "terms_changes": term_changes,
                      "opening": invoice["amount"] if before else ZERO, "closing": invoice["open"],
                      "activity": []}
        if not before:
            books[key]["activity"].append({"kind": "issued", "date": invoice["issued"],
                                          "id": key, "sequence": invoice["sequence"], "change": invoice["amount"]})

    for key, movement in application_movements(scope, books):
        if movement["date"] <= opening_day:
            books[key]["opening"] += movement["change"]
        else:
            books[key]["activity"].append(movement)

    totals = dict.fromkeys(ACTIVITY, ZERO)
    for key, row in books.items():
        require(row["opening"] >= 0, "negative opening balance for " + key)
        activity = row["activity"]
        activity.sort(key=lambda item: item["sequence"])
        net = sum((item["change"] for item in activity), ZERO)
        require(row["opening"] + net == row["closing"], "interval does not reconcile for " + key)
        for item in activity:
            totals[item["kind"]] += item["change"]
    return books, totals


def overdue_bridge(rows, opening_day, closing_day):
    """Explain signed changes in overdue book balances using each cutoff's own terms."""
    changes = ("entered", "left", "increased", "decreased")
    totals = dict.fromkeys(("opening", *changes, "closing"), ZERO)
    for row in rows:
        # An invoice first issued during the interval has no opening due date.
        start = row["opening"] if row["opening_due"] and row["opening_due"] < opening_day else ZERO
        end = row["closing"] if row["closing_due"] < closing_day else ZERO
        totals["opening"] += start
        totals["closing"] += end
        if start == end:
            transition = "unchanged" if start else "neither"
        elif not start:
            transition = "entered"
        elif not end:
            transition = "left"
        else:
            transition = "increased" if end > start else "decreased"
        if start != end:
            totals[transition] += end - start
        row.update(opening_overdue=start, closing_overdue=end, overdue_transition=transition)
    require(totals["opening"] + sum(totals[key] for key in changes) == totals["closing"],
            "overdue balances do not reconcile")
    return totals


def compare(raw_workspace, opening_path, closing_path, expected_head):
    opening_raw, closing_raw = read_local(opening_path), read_local(closing_path)
    opening, closing = parse_snapshot(opening_raw), parse_snapshot(closing_raw)
    require(opening["as_of"] < closing["as_of"], "opening cutoff must precede closing cutoff")
    require((opening["currency"], opening["source"]) == (closing["currency"], closing["source"]),
            "snapshots must name the same currency and source population")
    saved = journal(workspace(raw_workspace), closing["as_of"])
    require(expected_head is None or expected_head == saved["head"], "trusted head mismatch")
    books, totals = interval(saved["view"], opening["as_of"], opening["currency"])
    first = compare_endpoint(opening, books, "opening", opening_raw)
    last = compare_endpoint(closing, books, "closing", closing_raw)
    verified = not first["differences"] and not last["differences"]
    visible = [row for key, row in sorted(books.items()) if row["opening"] or row["closing"] or row["activity"]]
    overdue = overdue_bridge(visible, opening["as_of"], closing["as_of"])
    return {"format": FORMAT, **status(saved), "result": "complete" if verified else "incomplete",
            "source": opening["source"], "currency": opening["currency"], "opening": first, "closing": last,
            "activity_changes": totals, "books_net_change": last["book_total"] - first["book_total"],
            "books_overdue": overdue, "invoices": visible}
