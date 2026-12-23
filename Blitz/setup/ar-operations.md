# Operate an accounts-receivable workspace

The existing `company.py receivables` command calculates balances from a supplied V1 file. Use `company.py ar` to maintain the record across working sessions. An operator can book a receipt today, allocate it later, record disputes and promises, and close a period against supplied controls. This is a local evidence workflow. No command contacts customers, connects to a bank or posts to an external accounting system.

## Start with a synthetic cycle

Keep the journal and its backups in dedicated directories. For example, create a company draft in `practice/plan` and a journal in `practice/books`. The draft initializer refuses to add a directory inside a journal because the extra entry would prevent the journal from reopening.

From a checkout of `main` on Windows, Linux or macOS, choose a new local directory outside the kit. The parent directory must already exist. The examples use Python 3.12+ and the standard library.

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

Use the [open-item comparison](ar-open-items.md) to reconcile two dated invoice extracts, inspect individual balance and identity differences, and trace changes to the journal entries between the cutoffs.

Use the [partial invoice dispute guide](ar-dispute-claims.md) to record an amount-specific claim and monitor its exposure through payments, evidence revisions and resolution.

Use the [cash-vintage comparison](ar-cash-vintages.md) to measure actual cash applications at fixed invoice ages, with separate credit and reversal histories.

Record [revised invoice terms](ar-invoice-terms.md) to apply a documented due-date change to aging and collection work.

To enforce a supplied account policy on new invoices, record the [customer and currency ceiling](ar-credit-ceilings.md).

When the period owner has a full closing extract, use the [document-supported close](ar-subledger-close.md) to compare the remaining documents and freeze the reviewed journal revision.

## Compare booked receipts to an independent statement

Use the [local clearing-statement review](ar-bank.md) when a period owner has an original statement and needs to account for every credit, debit and booked receipt. It records shared-reference matches, operator-attributed receipts, supported non-AR movements and unresolved evidence separately. A dated review can be superseded or withdrawn while preserving its original inputs. For a net processor credit covering several payments, include the [processor payout register](ar-payouts.md) to verify the original items, fees and bank reference.

## Review one advice covering several receipts

A local remittance notice can identify several payments for one customer and currency. Stage the notice once with advice schema version 2. Each member supplies its original receipt date, face amount, invoice references, and a receipt ID hint or `null`. Their amounts must sum exactly to the declared total. Use a separate group for each customer and currency.

Start this walkthrough in a fresh workspace. The single-receipt walkthrough uses the same booked payments, and each payment can belong to only one active advice member or single-receipt line.

```sh
group_practice="${PWD}-group-practice"
python -B Blitz/setup/company.py ar init "$group_practice"
python -B Blitz/setup/company.py ar post "$group_practice" Blitz/examples/company/ar-operations.json --revision 0 --request book --actor operator --evidence fixture-01
python -B Blitz/setup/company.py ar intake "$group_practice" Blitz/examples/company/remittance-group.json --revision 1 --request intake-group --actor operator --evidence summary-57
python -B Blitz/setup/company.py ar remittances "$group_practice" --as-of 2026-04-09 --group GROUP-75
python -B Blitz/setup/company.py ar post "$group_practice" Blitz/examples/company/remittance-group-decisions.json --revision 2 --request check-75 --actor operator --evidence summary-57-review
python -B Blitz/setup/company.py ar remittances "$group_practice" --as-of 2026-04-10 --groups
python -B Blitz/setup/company.py ar report "$group_practice" --as-of 2026-04-10
```

The [group notice](../examples/company/remittance-group.json) cites USD 60 and USD 15. USD 50 from the first payment has already been allocated. The [review fixture](../examples/company/remittance-group-decisions.json) first records a separate USD 15 allocation on April 9, then on April 10 accepts the first member's remaining USD 10 and links the fully applied second payment. Gross accepted advice is USD 75. Open invoices fall by USD 25, from 80 to 55. Only the new allocations affect invoice balances.

Use `qualify-remittance-group` with a date, group ID, and `decisions` array. Each decision names a member and reason. Submit a subset to record partial progress. A rejected member invalidates the entire submitted batch, including earlier members and any other events in that request. Inspect the revision before retrying. Use `--groups --limit N --after ID` to page group notices. The default single-receipt list and its cursor continue to work independently.

- `accept`, `link`, `correct`, `defer`, `dismiss`, and `reopen` use the fields from the single-receipt table below, with a member ID. A receipt hint constrains financial decisions to that receipt. Competing claims, conflicting invoice capacity, and ambiguous original cash stay visible for human review. Suggestions consider other unresolved pages and both advice formats.
- Use `hint` with `receipt_hint` and a reason to amend an unresolved member's hint. The source digest, original hint, and dated amendment remain available for review.
- A reversal on any supporting allocation flags its member for correction. Other members keep their own status. `coverage.by_status` describes the gross face amounts of supplied advice. A USD 20 reversal on a USD 60 receipt can place USD 60 of advice under review; the balance report separately shows USD 20 returned to unapplied cash.
- To release an incorrect receipt association, reverse any active allocations created by this member, then post `release` with the latest settlement ID and reason. Previously booked independent allocations keep their financial history. A release makes the receipt available to another eligible member. The old match can be inspected through the dated journal and earlier cutoffs.
- One intake can contain 1 to 100 groups of 2 to 20 members each, with up to 25,000 group members across a workspace. Source-reference uniqueness applies across both advice formats. The operator must supply individual payment facts. The CLI neither infers a grouping from a bare total nor converts currencies.

## Review a remittance before allocating recorded cash

Start from the practice cycle above. These fixtures stage three advice lines, including an explicit invoice reference, a split needing human confirmation, and cash that cannot be found in the supplied ledger.

```sh
python -B Blitz/setup/company.py ar intake "$practice" Blitz/examples/company/remittance-advice.json --revision 1 --request april-advice --actor operator --evidence april-file
python -B Blitz/setup/company.py ar remittances "$practice" --as-of 2026-04-09
python -B Blitz/setup/company.py ar post "$practice" Blitz/examples/company/remittance-decisions.json --revision 2 --request april-review --actor operator --evidence fixture-review
python -B Blitz/setup/company.py ar remittances "$practice" --as-of 2026-04-10 --line ADV-102
python -B Blitz/setup/company.py ar report "$practice" --as-of 2026-04-10
```

On April 9 the two identified receipts already exist. Staging leaves USD 80 open and USD 25 unapplied. The first line identifies invoice I-102 and USD 10 of unapplied cash on R-101. The second identifies two invoices and USD 15 on R-102; the operator records the supplied 8/7 split. The third remains deferred for missing evidence. After acceptance USD open is 55, unapplied USD cash is zero, and EUR open is still 90.

Use the [advice fixture](../examples/company/remittance-advice.json) for the exact input schema. A file contains 1 to 500 lines. The source and reference together identify one source record across imports, and the CLI computes its file digest. One receipt may support one advice line. Eligible receipts match the original customer, currency, receipt date, and *face amount*. Each suggestion explains its basis. Multiple matching receipts, duplicate advice descriptions or ambiguous invoice balances require a human decision. Without explicit invoice references only one undisputed invoice with exactly the remaining open amount can be suggested. The operator can inspect 1 to 100 lines per page with `--limit` and continue after the returned `next_after` cursor using `--after`. Amount and currency matches alone never post allocations.

Use `ar remittances "$practice" --as-of 2026-04-10 --needs-review --limit 1` to go straight to deferred ADV-201. This list includes pending and deferred lines and accepted lines with unreviewed reversals. With `--groups`, any such member brings back the entire group for context. A mix of accepted and dismissed members alone requires no work. The command filters before paging and returns `review_count` for the entire matching list. Receipt matching still uses the complete journal at the cutoff. For one specific `--line` or `--group`, omit `--needs-review`.

To resume a review, keep the same list, filter and cutoff. Pass the previous page’s `head` as `--expect-head` to reject a changed journal and restart the review. A cursor must name an entry visible in that list on that date. A typo, an ID from the other list or a later entry returns an error. Omit `--after` to restart at the first page. A valid cursor at the end of the list returns an empty page.

Review events use `type: qualify-remittance`, a date, a line ID, an action and a reason. See the [review fixture](../examples/company/remittance-decisions.json). When applying a decision, use the revision from the review result. The receipt must already be booked with its original effective date. Review unmatched historical cash outside the workspace if recording it would violate the existing chronological or closed-period rules.

| Action | Operator decision |
|---|---|
| `accept` | Name the matching settlement and 1 to 50 allocations with unique IDs, distinct invoices, and exact amounts. Their total must equal all remaining unapplied cash. Each invoice must have sufficient open balance and match the customer/currency. The line retains all active applications supporting the receipt, including earlier applications. |
| `link` | For a fully applied receipt, name the settlement and its 1 to 50 distinct active application IDs. They must account for its full face amount. Linking records the evidence without creating more applications. |
| `defer`, `dismiss`, `reopen` | Record an exception, close a line, or reopen a dismissed line for further review. These actions preserve the cash and invoice balances. |
| `correct` | A reversal of any supporting application reopens review. Reconcile the remaining amount on the original receipt with replacement allocations, or use `link` after a separate manual reallocation. The prior entries remain available through the audit and historical views. |

Use `ar queue "$practice" --as-of 2026-04-04 --owner reviewer` for one person's cases, or `--unassigned` to collect work without an owner. Names match exactly. A dispute held by someone else still blocks a task. Add `--by-invoice` to total only invoices in the selected queue. The same invoice can appear in several owners' queues, so use the unfiltered grouped report for a combined total.

For a handoff grouped by invoice, run `ar queue "$practice" --as-of 2026-04-04 --by-invoice`. Its five work rows cover three invoices. The `by_currency` totals count each queued balance once (USD 80 and EUR 90), even when different people handle related cases. Each invoice appears in priority order of its first case and retains all its `cases`, including holds and partial amounts. A zero-balance reconciliation still counts as work. Invoices with no queue entry are excluded. Use `ar report` for the complete ledger.

If an overdue invoice has an active promise for less than the open balance, `ar queue` shows an unassigned `promise_residual` row alongside the promise. For example, an open 100 with a promise for 40 leaves at least 60 to review today, even when the promise is due next week. Use `work_amount` for that difference. Each row repeats the same invoice balance in `open`, so never sum those fields across queue rows. A promise leaves the ledger unchanged. An unfinished task or open dispute takes precedence and suppresses this extra row.

One kept promise may cite `applications` containing 1 to 100 distinct cash application IDs. The payments may be installments from different receipts. Each must support the same invoice, follow promise registration, and be applied by the due date. Their combined amount must cover the promise. Once cited, an application cannot support another promise. A later reversal returns the case to the queue for review, even if another reversal was reviewed earlier. For installment evidence the queue shows the remaining supported amount and the dated reversed applications.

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
| `promise-outcome` | promise, outcome, application or applications or reason | For `kept`, provide a single application or a list of eligible installment applications. For `withdrawn`, supply a reason. |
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
