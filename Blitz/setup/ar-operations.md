# Operate an accounts-receivable workspace

The existing `company.py receivables` command calculates balances from a supplied V1 file. Use `company.py ar` to maintain the record across working sessions. An operator can book a receipt today, allocate it later, record disputes and promises, and close a period against supplied controls. This is a local evidence workflow. No command contacts customers, connects to a bank or posts to an external accounting system.

## Start with a synthetic cycle

From a current source checkout on Windows or Linux, choose a new local directory outside the kit. The parent directory must already exist. The examples use Python 3.12+ and the standard library.

```sh
practice="${PWD}-ar-practice"
python -B Blitz/setup/company.py ar init "$practice"
python -B Blitz/setup/company.py ar post "$practice" Blitz/examples/company/ar-operations.json --revision 0 --request practice --actor operator --evidence fixture-01
python -B Blitz/setup/company.py ar report "$practice" --as-of 2026-04-06
python -B Blitz/setup/company.py ar queue "$practice" --as-of 2026-04-07
python -B Blitz/setup/company.py ar statement "$practice" --customer "Juniper Fixture" --as-of 2026-04-08
python -B Blitz/setup/company.py ar audit "$practice" --revision 1
```

The example includes two customers. At the April 6 close, USD open is 65 and USD unapplied cash is 10. EUR open is 90. On April 7, correcting an allocation raises the USD figures to 80 and 25. The April 6 controls remain reproducible. The April 7 queue highlights the promise whose supporting payment application was reversed. The April 8 review records its disposition. The statement contains one customer's dated documents and their financial effects. It can be reviewed locally without disclosing other customer records or internal work notes.

## Record the next operation

Put one or more events in a JSON array, in effective-date order. Use the last accepted revision from `ar verify`. Give each intended batch a durable request key, an operator label, and a local evidence reference. A command posts the complete batch or leaves the journal intact. If a response is lost, repeat the identical request. An altered request with a reused key fails. When another writer wins the same revision, read the new journal before preparing the next batch.

All events require `type` and an inclusive ISO calendar `date`. The table lists their other fields. An ID identifies one created record across all record types. Decimal amounts are positive strings with up to 12 integer and six fractional digits. Case references point to existing invoices. The complete example is in [ar-operations.json](../examples/company/ar-operations.json).

| Operation | Additional fields | Effect |
|---|---|---|
| `invoice` | id, customer, currency, due, amount | Register a face amount and contractual due date. |
| `receipt` | id, customer, currency, kind, amount | Record unapplied `payment` or `credit_note`. |
| `apply` | id, settlement, invoice, amount | Apply available funds on this date. Split by posting multiple applications in one batch. Customer, currency and available balances must match. |
| `reverse` | application, reason | Restore that application’s full amount to both sides and retain the original entry. To correct part, reverse once and post a corrected application. |
| `dispute` / `resolve` | id, invoice, owner, reason / dispute, resolution | Place a review hold on an invoice, then document its resolution. Balances remain payable as recorded. |
| `promise` | id, invoice, owner, due, amount | Record one active promise against an open invoice, with an amount capped at the balance. |
| `promise-outcome` | promise, outcome, application or reason | A `kept` promise requires one unused cash application covering its amount, backed by a receipt entered after the promise and applied by the due date. For `withdrawn`, supply a reason. Split receipts can be reviewed manually. |
| `review-promise` | promise, outcome | Record a disposition once a previously kept promise’s payment evidence was reversed. |
| `task` / `complete` | id, invoice, owner, due, note / task, outcome | Assign a local follow-up or record its completion. Held work stays visible. |
| `close` | id, controls | Supply a map for every currency in the ledger. Each currency must have exact decimal strings for `open`, `unapplied_cash`, and `unapplied_credit`. On a match, freeze dates through the cutoff. |

Events can share a date. Journal order determines which records exist at each event. Post chronological evidence and record corrections in the next open period. Choose a consistent operating currency label for each document. Different currencies are never added or converted.

## Migrate V1

```sh
migrated="${PWD}-ar-migrated"
python -B Blitz/setup/company.py ar init "$migrated"
python -B Blitz/setup/company.py ar migrate "$migrated" Blitz/examples/company/receivables.json --revision 0 --request initial-ledger --actor operator --evidence supplied-v1
python -B Blitz/setup/company.py ar report "$migrated" --as-of 2026-03-01
python -B Blitz/setup/company.py ar audit "$migrated" --revision 1
```

Migration validates the complete supplied file, preserves its byte digest, recreates original same-day allocations, and records the full date range. It accepts an empty V1 ledger. The original file stays readable with the V1 command. After migration, new events must follow the **latest imported date**, including any future-dated rows in the source. Confirm the source range before adoption.

## Verify and recover

Keep the head digest returned after a successful post in a separate trusted location. Run `ar verify WORKSPACE --expect-head HEAD` to detect changed data, missing middle revisions and truncation to an earlier valid prefix. The unpinned check alone cannot identify a missing suffix or a fully rewritten history.

Use `ar backup WORKSPACE NEW_BACKUP --expect-head HEAD` to copy a validated snapshot to a fresh directory. To recover, use `ar restore BACKUP NEW_WORKSPACE --expect-head HEAD`, then run the same cutoff report and compare its balances with the retained close. These commands refuse an existing destination. An interrupted post may leave a temporary staging file; the reader ignores it, so inspect the trusted head and retry with the same request key.

Each workspace supports 2,000 revisions, 25,000 events, and 32 MiB of journal data. A JSON input or serialized revision may use at most 2 MiB. A valid V1 file with many split allocations can expand beyond these limits. Migration fails atomically and the V1 command remains available. Use an operator-controlled local filesystem supporting hard links and atomic no-replace directory publication. The journal provides corruption checks and cooperative writer serialization on that filesystem. Administrative access to its files confers access to every customer and to the local operator labels. Keep filled records and backups outside source control.

## Scope and acceptance

| Milestone | Acceptance evidence |
|---|---|
| V1 migration with provenance | V1/V2 cutoff parity, source hash and empty migration. |
| Invoice intake | Separate customers, currencies and contractual dates in the practice cycle. |
| Unapplied cash and credit intake | Per-document and per-currency cross-foot checks before allocation. |
| Delayed and split allocation | One recorded receipt allocated across two invoices on a later date. |
| Audited corrections | Reversal releases both balances on its own date and appears in the statement. |
| Dispute lifecycle | An open dispute holds a named task until documented resolution. |
| Promise monitoring | Overdue promise, qualifying cash, prior cash rejection and reversed-evidence review. |
| Operator queue | Assigned work, completed work, holds and unassigned arrears at historical cutoffs. |
| Customer statement | One-customer document trail with application and reversal dates. |
| Period close | Incorrect controls fail as a batch; later correction preserves the frozen cutoff. |
| Journal audit and recovery | Pin, tamper, truncation and fresh-directory backup/restore cases. |
| Multi-operator retry | Competing revision, identical retry and conflicting request-key cases. |

Run the repository acceptance tests in `tests/test_ar_workflow.py` and adjacent read-model and journal-boundary suites with `python -B -m unittest discover -s tests -p 'test_ar*.py' -v`. The synthetic cases exercise the public CLI and use fresh workspaces for recovery. This source addition uses the workspace format `blitz-ar-workspace.v2`.
