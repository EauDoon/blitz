# Reconcile a supplied collection statement

A balanced AR journal can still omit a deposit or contain a receipt with no corresponding statement credit. This offline review compares the full face of every booked payment in a currency and date range to a separately supplied clearing statement. Allocation dates, unpaid invoices, promises and credit notes stay outside the comparison.

**Scope assumption.** Use a journal whose payments in that currency all belong to the one collection account named on the statement. The AR ledger has no account field on receipts. An active review for another account in the same journal currency prevents recording. Use independent workspaces when collection accounts or units differ. This comparison records what the supplied sources and operator decisions support. It does not authenticate a bank, establish settlement finality, or post a payment, fee, refund or invoice allocation.

## Work through the synthetic evidence

Start with a new directory outside the repository. All records here are independently synthetic.

```sh
bank_practice="${PWD}-bank-practice"
python -B Blitz/setup/company.py ar init "$bank_practice"
python -B Blitz/setup/company.py ar post "$bank_practice" Blitz/examples/company/ar-operations.json --revision 0 --request practice --actor operator --evidence fixture-books
python -B Blitz/setup/company.py ar bank-preview "$bank_practice" Blitz/examples/company/clearing-statement.csv
python -B Blitz/setup/company.py ar bank-preview "$bank_practice" Blitz/examples/company/clearing-statement.csv --decisions Blitz/examples/company/clearing-decisions.json
python -B Blitz/setup/company.py ar bank-record "$bank_practice" Blitz/examples/company/clearing-statement.csv --decisions Blitz/examples/company/clearing-decisions.json --id APR-8 --reviewed-on 2026-04-09 --revision 1 --request april-statement --actor operator --evidence fixture-reconciliation
python -B Blitz/setup/company.py ar bank-history "$bank_practice" --as-of 2026-04-09 --id APR-8
```

The first preview exits 2 and lists unresolved movements and receipts. The [original clearing statement](../examples/company/clearing-statement.csv) opens at USD 100, records 80 in credits and 2 in debits, and closes at 178. The [booked AR events](../examples/company/ar-operations.json) contain two payments totaling 75. Receipt R-101 shares the statement reference and contributes 60. An operator attributes another 15 to R-102 after reading the [synthetic deposit stub](../examples/company/fixture-evidence.txt). That file also identifies the non-AR transfer of 5 and service fee of 2. The [decision file](../examples/company/clearing-decisions.json) records these separate judgments and binds them to the statement's exact bytes.

A shared reference still needs an explicit decision. Same date and amount only produce a candidate. A match with different references is labeled `operator_attribution`. The software retains the operator's evidence citation. The stub or other cited source must be inspected separately. Every in-scope receipt and every statement movement must be accounted for before the review can be recorded. A direct credit can cover one whole booked payment, and each payment can be used once. A net processor credit can cover several whole payments and their fees when the [payout register](ar-payouts.md) supplies the constituent evidence. Unexplained debits or a debit bearing an existing receipt ID remain exceptions. Unexplained timing differences, undocumented batches, chargebacks and foreign exchange require separate investigation.

## Source format

The UTF-8 statement has the literal header `type,date,reference,currency,credit,debit,balance`. The first row is `opening`, the last is `closing`. Their dates define the inclusive interval, with opening balance measured before any movement that day. Both use the same account alias and currency. Each intervening `entry` has a unique reference, exactly one positive credit or debit, a supplied running balance and a date in nondecreasing order. The unused movement field stays blank. Every running balance and the closing anchor must agree. The maximum is 500 movements and 128 KiB. Fixed-point amounts allow 18 integer and six fractional digits. Signed balances are supported.

The UTF-8 decision file is limited to 128 KiB. Use the example's version, the SHA-256 of the *original* CSV bytes, and zero to 500 decisions. Every decision requires a reference, reason and evidence citation. A `match` also names a booked receipt. A `non_ar_credit` or `non_ar_debit` explains the indicated movement outside the collection ledger. Changing line endings, a reference or any other byte requires revisiting the decisions and binding them to the revised hash. Review output distinguishes gross statement cash, shared-reference receipts, operator-attributed cash, explained exclusions and unresolved amounts.

## Correct or recover a review

An accepted review preserves the original statement and decision bytes in its event, both digests, the journal's evidence-based totals and the per-row determinations. Use `bank-history` to list records. Add `--id` to see movement-level evidence as recorded. A subsequent same-day book receipt can make a review stale. Historical cutoff views and `ar audit --revision` preserve the earlier record. The standard AR request key, expected revision, pinned backup and fresh-directory restore also work for this workflow.

For corrected source or decisions, preview the replacement, then use `bank-record` with a fresh review ID, current journal revision, `--supersedes OLD_ID` and `--reason`. Use an open journal date at or after the statement end and after previously posted events. A reader can still inspect the superseded review. Overlapping active intervals are refused. For consecutive calendar periods, the closing balance of the first must equal the opening balance of the next, including when backfilling the earlier period. Gaps are visible from the stated dates and carry no assertion about intervening movements.

A genuine correction can conflict with a previously accepted neighboring statement. The operator can withdraw the affected review using a dated `withdraw-bank-review` event with `review` and `reason`, then post corrected evidence in chronological journal order. A withdrawal changes only the review's standing. Historical records and AR balances remain available. A replacement for the same period names the prior review even when that review was withdrawn.

## Acceptance evidence

The failure criterion was a workflow that treated a correct closing balance as proof of the individual booked receipts. In the fresh-state counterexample, two dated USD 40 book receipts are compared with a statement that substitutes an unrelated USD 40 credit on a different day. The CSV still closes at 85. The preview keeps one book receipt and one credit unresolved. Attempts to record it, including a false date match, leave the journal head intact.

The parser tests use an integer micro-unit oracle over 40 independently generated statements, including maximum-width alternating movements, and corrupt individual rows and closing anchors. Public CLI tests verify input hashing, single-use receipts, gross controls, same-day staleness, overlapping periods, consecutive-period carry-forward, reasoned correction, and restoration in a fresh workspace. Run `python -B -m unittest discover -s tests -p 'test_ar_bank.py'` and `python -B -m unittest discover -s tests -p 'test_ar_statement_csv.py'` from the source checkout.
