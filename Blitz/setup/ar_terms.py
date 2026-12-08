"""Record dated source evidence when the due date of an open local invoice changes."""
from hashlib import sha256
import re

from ar_events import get, register
from ar_journal import decode
from company import valid_label
from receivables import day, fields
from verify_archive import require


def parse(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= 256 * 1024, "terms source requires 1 byte to 256 KiB")
    amendment = decode(raw)
    fields(amendment, "schema_version id date invoice customer currency supersedes previous_due new_due source reason")
    require(type(amendment["schema_version"]) is int and amendment["schema_version"] == 1, "unsupported terms schema")
    for key in ("id", "invoice", "customer", "supersedes", "source", "reason"):
        valid_label(amendment[key], key)
    require(isinstance(amendment["currency"], str) and re.fullmatch("[A-Z]{3}", amendment["currency"]), "invalid currency")
    for key in ("date", "previous_due", "new_due"):
        day(amendment[key])
    require(amendment["previous_due"] != amendment["new_due"], "amendment must change the due date")
    return amendment


def intake_event(raw):
    amendment = parse(raw)
    return {"type": "record-invoice-terms", "id": amendment["id"], "date": amendment["date"],
            "source_json": raw.decode("utf-8")}


def record(scope, event):
    fields(event, "type id date source_json")
    require(isinstance(event["source_json"], str), "invalid embedded terms source")
    raw = event["source_json"].encode("utf-8")
    amendment = parse(raw)
    require((event["id"], event["date"]) == (amendment["id"], amendment["date"]), "terms source identity mismatch")
    invoice = get(scope, "invoices", amendment["invoice"])
    require((invoice["customer"], invoice["currency"]) == (amendment["customer"], amendment["currency"]),
            "terms customer and currency must match the invoice")
    require(invoice["open"] > 0, "terms require an outstanding invoice balance")
    require(amendment["new_due"] >= invoice["issued"], "new due date precedes invoice issuance")
    changes = invoice.get("terms_changes", [])
    predecessor_id = changes[-1]["id"] if changes else invoice["id"]
    require(amendment["supersedes"] == predecessor_id and amendment["previous_due"] == invoice["due"],
            "terms must name the latest predecessor and previous due date")
    register(scope, "terms_amendments", amendment, open_at_change=invoice["open"], source_sha256=sha256(raw).hexdigest())
    invoice.setdefault("original_due", invoice["due"])
    invoice.setdefault("terms_changes", []).append(scope["terms_amendments"][event["id"]])
    invoice["due"] = amendment["new_due"]


def history(scope, invoice_id, cutoff):
    invoice = get(scope, "invoices", invoice_id)
    changes = invoice.get("terms_changes", [])
    keys = ("id", "date", "supersedes", "previous_due", "new_due", "open_at_change", "source", "reason", "source_sha256")
    return {"result": "complete", "as_of": cutoff, "invoice": invoice_id, "customer": invoice["customer"],
            "currency": invoice["currency"], "issued": invoice["issued"], "open": invoice["open"],
            "original_due": invoice.get("original_due", invoice["due"]), "current_due": invoice["due"],
            "current_terms": changes[-1]["id"] if changes else invoice_id,
            "amendments": [{k: row[k] for k in keys} for row in changes]}
