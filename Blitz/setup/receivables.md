# Reconcile receivables locally

Use this optional read-only utility when a commercial team already has invoice and allocation evidence. Run from the repository root:
```sh
python -B Blitz/setup/company.py receivables Blitz/examples/company/receivables.json --as-of 2026-03-01
```

The example is independently synthetic. It shows USD 225.50 invoiced, USD 70 of cash applied, USD 5.50 of credit applied and USD 150 open. A separate USD 10 receipt remainder is unapplied. The USD 70 payment dated 15 March is not included at the cutoff. EUR 45 is reported separately.

Use schema_version 1 and the exact example fields. IDs are case-sensitive, unique across invoices and settlements. Supply invoices with customer, three-letter uppercase currency label, issue date, contractual due date and face amount. A settlement has kind payment or credit_note and an allocation map from invoice ID to amount. An empty map records an unapplied item. All applications are made on the settlement date. If the later application of an earlier advance cannot be represented accurately, omit this report rather than moving dates or duplicating the receipt. Use YYYY-MM-DD dates and positive decimal strings, at most twelve integer and six fractional digits. Do not add bank details, credentials, customer identifiers or private ledgers to this repository.

Results include exact invoice/payment/credit control totals by currency, an invoice allocation trail, open balances, unapplied items, six aging bands, an overdue queue, a rolling 30-day due schedule and ranked customer exposures within each currency. Due today is not overdue. Future-dated records are excluded from the balances but still validated; a malformed ledger never publishes a partial total. The input digest identifies the original bytes. Full payment is distinct from credit; no independent bank confirmation, tax accounting, FX translation, reversal or collections action is provided. Exit 0 means calculation succeeded; exit 1 means data was rejected.

## Explain the change in overdue balances

Run `python -B Blitz/setup/company.py receivables Blitz/examples/company/receivables.json --as-of 2026-03-15 --aging-since 2026-03-01`. Both cutoffs include their named day. The earlier day must precede the later one. The report uses a single supplied ledger.

In the example, overdue USD rises from 70 to 80. The opening 70 was paid in full and a different 80 became overdue. EUR 45 also became overdue. Read each currency separately in `aging_movement.by_currency`. Subtract cash and credits applied to the opening overdue invoices, then add the closing balances of newly overdue invoices. A due date equal to the cutoff counts as due today.

`movements` lists invoices open at either cutoff whose balance or aging bucket changed. It includes invoices closed since the opening cutoff and those newly issued and still open. Invoices issued and settled entirely between the two dates have no exposure at either cutoff. Use `allocation_history` to inspect their applications.

## Review unapplied payments and credit notes

On each unapplied row, `candidate_count` counts invoices issued by the settlement date whose open balance at the cutoff exactly equals the remainder for the same customer and currency. A `unique` match names the `candidate_invoice` only if no other unapplied payment or credit note can also match it. Otherwise the ID is null and `match_status` is `ambiguous` or `none`.

For example, a separate USD 70 payment on 12 February for Example A with no allocations would match i1 at the 1 March cutoff. At 15 March, i1 is closed and the same payment has no match. Check the original settlement instructions. Equal amounts do not prove intent. This view never applies balances or searches for split matches.
