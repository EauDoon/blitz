"""Operator entry points for the local AR workspace."""
from ar_journal import (FORMAT, copy_workspace, decode, digest, journal, legacy, post,
                        publish_copy, status, workspace)
from ar_remittances import intake, review
from ar_views import report, statement, work_queue
from company import read_local
from verify_archive import require


def add_parser(commands):
    parser = commands.add_parser("ar", help="operate a local accounts-receivable journal")
    actions = parser.add_subparsers(dest="ar_action", required=True)
    init = actions.add_parser("init", help="create an empty workspace in a new directory")
    init.add_argument("workspace")
    for name, help_text in (("post", "post an atomic JSON event batch"),
                            ("migrate", "adopt a supplied v1 ledger into an empty workspace"),
                            ("intake", "stage an advice file for local matching and review"),
                            ("terms-intake", "record a supplied change to an invoice due date"),
                            ("exception-intake", "authorize or revoke a single local invoice exception"),
                            ("credit-intake", "record a source-backed local invoice ceiling decision"),
                            ("claim-intake", "open a quantified invoice dispute from its local source")):
        action = actions.add_parser(name, help=help_text)
        action.add_argument("workspace")
        action.add_argument("input")
        action.add_argument("--revision", type=int, required=True)
        action.add_argument("--request", required=True, help="unique operation key; reuse for an identical retry")
        action.add_argument("--actor", required=True)
        action.add_argument("--evidence", required=True, help="local evidence reference")
    for name in ("report", "queue", "statement", "remittances"):
        action = actions.add_parser(name)
        action.add_argument("workspace")
        action.add_argument("--as-of", required=True)
        if name == "remittances":
            selector = action.add_mutually_exclusive_group()
            selector.add_argument("--line")
            selector.add_argument("--groups", action="store_true", help="list multi-receipt advice")
            selector.add_argument("--group", help="inspect one multi-receipt advice")
            action.add_argument("--after")
            action.add_argument("--limit", type=int, default=50)
            action.add_argument("--needs-review", action="store_true",
                                help="list only pending, deferred or correction work before paging")
            action.add_argument("--expect-head", help="require the journal head from the previous page")
        if name == "queue":
            owners = action.add_mutually_exclusive_group()
            owners.add_argument("--owner", help="show only cases assigned to this exact owner")
            owners.add_argument("--unassigned", action="store_true", help="show cases with no assigned owner")
            action.add_argument("--by-invoice", action="store_true",
                                help="group cases and count each queued invoice balance once by currency")
        if name == "statement":
            action.add_argument("--customer", required=True)
    terms = actions.add_parser("terms-history", help="inspect the dated invoice due-date history")
    terms.add_argument("workspace")
    terms.add_argument("--invoice", required=True)
    terms.add_argument("--as-of", required=True)
    for name in ("close-preview", "close-record"):
        close = actions.add_parser(name, help="compare the complete period-close source with the local books")
        close.add_argument("workspace")
        close.add_argument("source")
        if name == "close-record":
            close.add_argument("--id", required=True)
            close.add_argument("--expect-source", required=True, help="SHA-256 of the reviewed source bytes")
            close.add_argument("--expect-head", required=True, help="journal digest returned by the same preview")
            close.add_argument("--revision", required=True, type=int)
            close.add_argument("--request", required=True)
            close.add_argument("--actor", required=True)
            close.add_argument("--evidence", required=True)
    vint = actions.add_parser("cash-vintages", help="measure applied cash at fixed invoice ages")
    vint.add_argument("workspace")
    vint.add_argument("--issued-from", required=True)
    vint.add_argument("--issued-through", required=True)
    vint.add_argument("--as-of", required=True)
    vint.add_argument("--days", type=int, nargs="+", default=[30, 60, 90], help="distinct ages in calendar days")
    vint.add_argument("--customer")
    vint.add_argument("--details", action="store_true", help="include per-invoice observations and movement evidence")
    vint.add_argument("--after-invoice", help="continue invoice evidence after this ID")
    vint.add_argument("--limit", type=int, help="evidence rows per page, 1 to 500")
    vint.add_argument("--expect-head")
    for name in ("credit-register", "exception-register"):
        limits = actions.add_parser(name, help="inspect dated account ceilings" if name == "credit-register"
                                    else "inspect individual invoice exceptions and their disposition")
        limits.add_argument("workspace")
        limits.add_argument("--as-of", required=True)
        limits.add_argument("--customer")
    claims = actions.add_parser("dispute-register", help="review the disputed and remaining invoice balances")
    claims.add_argument("workspace")
    claims.add_argument("--as-of", required=True)
    claims.add_argument("--customer")
    bridge = actions.add_parser("open-item-bridge", help="explain changes between two local open-invoice extracts")
    bridge.add_argument("workspace")
    bridge.add_argument("opening", help="independent opening open-item JSON")
    bridge.add_argument("closing", help="independent closing open-item JSON")
    bridge.add_argument("--expect-head", help="independently retained journal head")
    for name in ("bank-preview", "bank-record"):
        action = actions.add_parser(name, help="compare a local clearing statement with booked cash")
        action.add_argument("workspace")
        action.add_argument("statement_csv")
        action.add_argument("--payouts", help="optional original processor payout CSV")
        action.add_argument("--decisions", required=name == "bank-record")
        if name == "bank-record":
            action.add_argument("--id", required=True)
            action.add_argument("--reviewed-on", required=True)
            action.add_argument("--revision", type=int, required=True)
            action.add_argument("--request", required=True)
            action.add_argument("--actor", required=True)
            action.add_argument("--evidence", required=True)
            action.add_argument("--supersedes")
            action.add_argument("--reason")
    bank_history = actions.add_parser("bank-history", help="inspect up-to-date, stale and superseded local bank reviews")
    bank_history.add_argument("workspace")
    bank_history.add_argument("--as-of", required=True)
    bank_history.add_argument("--id")
    for name in ("backup", "restore"):
        action = actions.add_parser(name, help="verify and copy a pinned snapshot to a new directory")
        action.add_argument("workspace")
        action.add_argument("out")
        action.add_argument("--expect-head", required=True)
    verify = actions.add_parser("verify", help="validate all documents and replay every revision")
    verify.add_argument("workspace")
    verify.add_argument("--expect-head", help="independently retained journal head")
    audit = actions.add_parser("audit", help="inspect the durable journal and close records")
    audit.add_argument("workspace")
    audit.add_argument("--revision", type=int, help="return one committed batch")


def run(args):
    name = args.ar_action
    if name == "init":
        return publish_copy(args.workspace, [])
    if name in ("backup", "restore"):
        return copy_workspace(args.workspace, args.out, args.expect_head)
    if name in ("close-preview", "close-record"):
        from ar_close import close_event, preview
        raw = read_local(args.source)
        if name == "close-preview":
            return preview(args.workspace, raw)
        event = close_event(raw, args.id, args.expect_source, args.expect_head)
        return post(args.workspace, args.revision, args.request, args.actor, args.evidence, [event])
    if name == "open-item-bridge":
        from ar_bridge import compare
        return compare(args.workspace, args.opening, args.closing, args.expect_head)
    if name in ("bank-preview", "bank-record"):
        from ar_bank import assess
        source = read_local(args.statement_csv)
        decisions = read_local(args.decisions) if args.decisions else None
        payouts = read_local(args.payouts) if args.payouts else None
        if name == "bank-preview":
            saved = journal(workspace(args.workspace))
            return {**status(saved), **assess(saved["view"], source, decisions, payouts)}
        event = {"type": "record-bank-review", "id": args.id, "date": args.reviewed_on,
                 "statement_csv": source.decode("utf-8"), "decision_json": decisions.decode("utf-8"),
                 "supersedes": args.supersedes, "reason": args.reason}
        if payouts is not None:
            event.update(type="record-payout-review", payout_csv=payouts.decode("utf-8"))
        return post(args.workspace, args.revision, args.request, args.actor, args.evidence, [event])
    if name == "terms-intake":
        from ar_terms import intake_event
        return post(args.workspace, args.revision, args.request, args.actor, args.evidence,
                    [intake_event(read_local(args.input))])
    if name == "exception-intake":
        from ar_credit_exceptions import intake_event
        return post(args.workspace, args.revision, args.request, args.actor, args.evidence,
                    [intake_event(read_local(args.input))])
    if name == "credit-intake":
        from ar_credit import intake_event
        return post(args.workspace, args.revision, args.request, args.actor, args.evidence,
                    [intake_event(read_local(args.input))])
    if name == "claim-intake":
        from ar_claims import intake_event
        return post(args.workspace, args.revision, args.request, args.actor, args.evidence,
                    [intake_event(read_local(args.input))])
    if name in ("post", "migrate", "intake"):
        raw = read_local(args.input)
        events = legacy(raw) if name == "migrate" else decode(raw)
        if name == "intake":
            events = intake(events, digest(raw))
        elif name == "post" and isinstance(events, list):
            require(not any(isinstance(e, dict) and e.get("type") == "record-invoice-terms" for e in events),
                    "use terms-intake to retain the original terms source bytes")
            require(not any(isinstance(e, dict) and e.get("type") == "record-credit-exception" for e in events),
                    "use exception-intake to retain the original exception source bytes")
            require(not any(isinstance(e, dict) and e.get("type") == "record-credit-decision" for e in events),
                    "use credit-intake to retain the original policy source bytes")
            require(not any(isinstance(e, dict) and e.get("type") == "record-subledger-close" for e in events),
                    "use close-record to pin the reviewed source bytes")
            require(not any(isinstance(e, dict) and e.get("type") == "record-dispute-claim" for e in events),
                    "use claim-intake to bind the original claim bytes")
            require(not any(isinstance(e, dict) and e.get("type") in ("record-bank-review", "record-payout-review") for e in events),
                    "use bank-record to retain the original reconciliation source bytes")
            require(not any(isinstance(e, dict) and e.get("type") in ("stage-remittance", "stage-remittance-group") for e in events),
                    "stage remittance through intake to bind the supplied file digest")
        return post(args.workspace, args.revision, args.request, args.actor, args.evidence,
                    events, digest(raw) if name == "migrate" else None)
    data = journal(workspace(args.workspace), getattr(args, "as_of", None))
    meta = {"format": FORMAT, **status(data)}
    if name == "cash-vintages":
        from ar_vintages import vintages
        require(args.expect_head is None or args.expect_head == data["head"], "trusted head mismatch")
        return {"format": FORMAT, "head": data["head"],
                **vintages(data["view"], args.issued_from, args.issued_through, args.as_of, args.days,
                           args.customer, args.details, args.after_invoice, args.limit)}
    if name == "terms-history":
        from ar_terms import history
        return {"format": FORMAT, **history(data["view"], args.invoice, args.as_of)}
    if name == "exception-register":
        from ar_credit_exceptions import combined_conflicts, register_view
        rows = register_view(data["view"], args.as_of, args.customer)
        return {"result": "complete", "format": FORMAT, "as_of": args.as_of,
                "authorizations": rows, "combined_conflicts": combined_conflicts(rows)}
    if name == "credit-register":
        from ar_credit_source import credit_register
        return {"result": "complete", "format": FORMAT, "as_of": args.as_of, **credit_register(data["view"], args.customer)}
    if name == "dispute-register":
        from ar_claim_views import register_view
        visible = {"format": FORMAT} if args.customer is not None else meta
        return {**visible, **register_view(data["view"], args.as_of, args.customer)}
    if name == "bank-history":
        from ar_bank import history
        return {"result": "complete", **meta, "as_of": args.as_of, "reviews": history(data["view"], args.id)}
    if name == "verify":
        require(args.expect_head is None or args.expect_head == data["head"], "trusted head mismatch")
        return {"result": "complete", **meta}
    if name == "audit":
        if args.revision is not None:
            require(1 <= args.revision <= data["revision"], "unknown audit revision")
            return {"result": "complete", **meta, "batch": data["history"][args.revision - 1]}
        keys = ("revision", "sha256", "request", "actor", "evidence", "source_sha256")
        batches = [{**{k: row[k] for k in keys}, "count": len(row["events"])} for row in data["history"]]
        return {"result": "complete", **meta, "batches": batches, "closes": data["view"]["closes"]}
    if name == "statement":
        # Head metadata identifies the whole journal; keep the customer artifact scoped.
        return {"format": FORMAT, **statement(data["view"], args.as_of, args.customer)}
    if name == "remittances":
        grouped = args.groups or args.group is not None
        ident = args.group if grouped else args.line
        require(args.expect_head is None or args.expect_head == data["head"], "trusted head mismatch")
        return {**meta, **review(data["view"], args.as_of, ident, args.after, args.limit,
                                grouped, args.needs_review)}
    if name == "queue":
        return {**meta, **work_queue(data["view"], args.as_of, args.by_invoice,
                                     owner=args.owner, unassigned=args.unassigned)}
    return {**meta, **report(data["view"], args.as_of), "closes": data["view"]["closes"]}
