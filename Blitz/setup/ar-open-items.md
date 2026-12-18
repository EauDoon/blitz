# Explain a change in open invoices

Use two independently supplied, full open-invoice extracts from the same billing system and currency. Each extract represents the end of a calendar day. The comparison identifies differences per invoice and explains how the local journal moved from the opening balances to the closing balances. It can show activity even when an invoice has a zero balance at both endpoints.

## Compare the practice period

Use a fresh directory outside the checkout, or reuse the synthetic books from the [payout walkthrough](ar-payouts.md). From a source checkout:

```sh
workspace="${PWD}-open-item-practice"
fixtures=Blitz/examples/company
python -B Blitz/setup/company.py ar init "$workspace"
python -B Blitz/setup/company.py ar post "$workspace" "$fixtures/ar-operations.json" --revision 0 --request books --actor operator --evidence practice
python -B Blitz/setup/company.py ar open-item-bridge "$workspace" "$fixtures/open-items-opening.json" "$fixtures/open-items-closing.json"
```

The [April 2 extract](../examples/company/open-items-opening.json) and [April 8 extract](../examples/company/open-items-closing.json) each contain two USD invoices. Both days close at 80. In the [local journal](../examples/company/ar-operations.json), the April 5 cash application A-103 reduced invoice I-101 by 15. Its April 7 reversal restored 15. I-102 stayed at 20. The report returns both dated entries and their shared receipt R-102. The opening cutoff already includes the April 2 applications.

Read the report in this order:

1. Verify the two dates, currency, source population label, source SHA-256 digests and returned journal head. Supply a previously retained journal digest using `--expect-head` to pin the comparison.
2. Inspect `opening.differences` and `closing.differences`. An invoice missing from one side has `only_in_books` or `only_in_extract`. For IDs that match, the output identifies differences in customer, due date and outstanding amount, showing both values.
3. Inspect `activity_changes` for signed period totals. Issued invoices and reversed allocations increase open AR. Cash and credit-note applications decrease it. Each invoice shows its opening balance, dated changes in journal sequence, and closing balance. A booked payment or credit note affects open invoices when applied. A reversal affects its original invoice on the reversal date.
4. If the sources need correction, retain the original extracts and output, review the original item records, then repeat with the corrected extracts and the same pinned head. The command makes no journal entries. Keep the independent source files alongside the report in the operator's local evidence store. The journal backup contains the books. Re-run against those files after pinned restore.

A complete comparison exits 0. Both endpoint populations must agree at invoice level, and opening plus signed changes must equal closing on every invoice. A valid pair with differences exits 2. Malformed extracts, incompatible scope or dates, and a mismatched head exit 1. An extract-minus-books total of zero can coexist with invoice-level differences.

## Explain changes in overdue balances

Use `books_overdue` to reconcile arrears in the selected currency. Add the four signed changes to `opening` to obtain `closing`. The practice invoices are due on April 2, so neither is overdue that day. By April 8 both have `entered`, adding 80. The temporary payment and reversal remain visible in activity.

Read `opening_overdue`, `closing_overdue` and `overdue_transition` on each invoice. The bridge uses the due date in force at each cutoff. Only open balances past that date count.

- `entered` adds the closing overdue balance. `left` subtracts the opening overdue balance.
- `increased` and `decreased` show the signed difference for invoices overdue at both cutoffs.
- `unchanged` means the same positive amount was overdue at both cutoffs. `neither` means zero at both.

For example, extending one invoice can remove 60 from arrears while another invoice adds 60 as it ages. No money needs to change hands. Check the dated activity and terms changes to understand why an invoice moved. The bridge compares the two endpoints only and uses the books even when an extract disagrees.

## Supply a snapshot

Each UTF-8 JSON object has the same fields as the fixtures. The `source` label identifies a consistent system and population. `as_of` and every `due` use ISO calendar dates. Supply one uppercase three-letter currency and every positive open invoice for that currency across all customers at that cutoff. Each item contains the exact invoice ID, customer, due date and remaining `open` amount. Omit fully settled balances. An explicitly empty snapshot has an empty array, count 0 and total "0".

The integer `item_count` and decimal-string `open_total` are the extract's declared controls. They must equal the number of unique invoice IDs and the sum of the item balances. Item amounts support 12 integer and six fractional digits. The total supports 18 integer and six fractional digits. Limits are 5,000 items and 2 MiB per extract. Keep original bytes, including their encoding and line endings, for reproducible digests.

Use matching source population labels and strictly increasing dates. The comparison assumes the extracts cover the whole claimed currency population. Their controls and hashes cannot authenticate or establish completeness of the source system. The comparison covers invoice face and outstanding balances, with local application and reversal evidence. External endpoints alone cannot corroborate each intervening movement. General ledger accounts, unapplied cash, FX and settlement finality are outside the comparison.

## Acceptance evidence

Before the change, the operator could read individual cutoff reports but had to compare the independent files and reconstruct intervening activity manually. The declared failure case was a passed comparison when two invoice balances traded places while their currency total stayed fixed. With 60 and 20 swapped, the CLI exits 2 and identifies both invoices even though the difference in totals is zero. Repeating with the original extracts restores agreement at the same journal head.

The CLI regressions also exercise wrong customer and due date, missing and additional IDs, strict ordering of the boundaries and later events beyond closing. A fresh-state case records and settles a 12.000003 invoice wholly within the interval, then reverses and reapplies part of its settlement on the closing day. An integer micro-unit calculation checks each signed movement class. A pinned journal created by the preceding payout workflow returns the same comparison after fresh restore. Run the cases from a checkout:

```sh
python -B -m unittest discover -s tests -p 'test_ar_bridge.py'
python -B -m unittest discover -s tests -p 'test_ar_open_items.py'
```
