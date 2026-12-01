"""Compare a complete closing extract with the books and freeze a reconciled period."""
from hashlib import sha256

from ar_close_source import COLUMNS, parse_source
from ar_events import close_period
from ar_journal import journal, status, workspace
from ar_views import report
from receivables import fields
from verify_archive import require


def comparison(scope, source):
    ledger = report(scope, source["as_of"])
    books = {}
    for row in ledger["open_invoices"]:
        key = row["invoice"]
        books[key] = {"id": key, "kind": "invoice", "customer": row["customer"],
                      "currency": row["currency"], "outstanding": row["open"]}
    for row in ledger["unapplied"]:
        key = row["settlement"]
        books[key] = {"id": key, "kind": row["kind"], "customer": row["customer"],
                      "currency": row["currency"], "outstanding": row["unapplied"]}

    differences, currencies = [], {}
    for currency in sorted(ledger["by_currency"].keys() | source["controls"].keys()):
        totals = ledger["by_currency"].get(currency)
        actual = {k: totals[k] for k in COLUMNS} if totals is not None else None
        expected = source["controls"].get(currency)
        currencies[currency] = {"books": actual, "source": expected}
        if expected != actual:
            differences.append({"type": "currency", "currency": currency, **currencies[currency]})

    for key in sorted(books.keys() | source["items"].keys()):
        actual = books.get(key)
        expected = source["items"].get(key)
        if actual == expected:
            continue
        if actual is None:
            reasons = ["only_in_source"]
        elif expected is None:
            reasons = ["only_in_books"]
        else:
            reasons = [field for field in ("kind", "customer", "currency", "outstanding")
                       if expected[field] != actual[field]]
        differences.append({"type": "document", "id": key, "fields": reasons, "books": actual, "source": expected})
    return {"as_of": source["as_of"], "source": source["source"], "book_item_count": len(books),
            "source_item_count": len(source["items"]), "by_currency": currencies, "differences": differences}


def preview(raw_workspace, raw):
    source = parse_source(raw)
    cutoff = source["as_of"]
    saved = journal(workspace(raw_workspace), cutoff)
    review = comparison(saved["view"], source)
    # A historical comparison remains useful even when the current journal cannot append this close.
    blockers = []
    if cutoff < saved["latest_date"]:
        blockers.append("later_dated_events_already_posted")
    if cutoff <= saved["closed_through"]:
        blockers.append("period_already_closed")
    ready = not review["differences"] and not blockers
    return {"result": "complete" if ready else "incomplete", **status(saved), "ready_to_close": ready,
            "date_blockers": blockers, "source_sha256": sha256(raw).hexdigest(), **review}


def close_event(raw, ident, expected_hash, reviewed_head):
    require(sha256(raw).hexdigest() == expected_hash, "source bytes differ from the reviewed digest")
    source = parse_source(raw)
    return {"type": "record-subledger-close", "id": ident, "date": source["as_of"],
            "source_sha256": expected_hash, "reviewed_head": reviewed_head, "source_json": raw.decode("utf-8")}


def record(scope, event):
    fields(event, "type id date source_json source_sha256 reviewed_head")
    require(scope.get("batch_basis") == (event["reviewed_head"], 1),
            "close requires the exact reviewed journal head and its own revision")
    require(isinstance(event["source_json"], str), "invalid embedded close source")
    raw = event["source_json"].encode("utf-8")
    require(sha256(raw).hexdigest() == event["source_sha256"], "embedded close source digest mismatch")
    source = parse_source(raw)
    require(source["as_of"] == event["date"], "close date differs from source cutoff")
    review = comparison(scope, source)
    require(not review["differences"], "close evidence differs from books; inspect close-preview")
    controls = {ccy: {key: format(value, "f") for key, value in row.items()}
                for ccy, row in source["controls"].items()}
    close_period(scope, {"type": "close", "id": event["id"], "date": event["date"], "controls": controls})
    # Store the raw evidence once in the immutable batch; the ordinary books expose a compact close receipt.
    scope["closes"][event["id"]].update(type=event["type"], source=source["source"],
                                        source_sha256=event["source_sha256"], reviewed_head=event["reviewed_head"],
                                        item_count=len(source["items"]))
