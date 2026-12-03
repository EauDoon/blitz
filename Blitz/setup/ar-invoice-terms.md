# Record a revised due date on an open invoice

Use a dated source when agreed payment terms change or an operator discovers that an invoice carries the wrong due date. Blitz preserves the date on the issued invoice and applies the amended date to aging and collection work from the amendment's effective date. The invoice balance stays the same.

## Practice on a synthetic invoice

Run these commands from a source checkout. They create a temporary book and an invoice for USD 3.000001, originally due April 13.

```sh
practice=$(mktemp -d)
book="$practice/books"
ar() { python -B Blitz/setup/company.py ar "$@"; }
ar init "$book"
cat > "$practice/invoice.json" <<'JSON'
[{"type":"invoice","id":"TRAINING-17","date":"2024-03-13","due":"2024-04-13","customer":"Hawthorn Fixture","currency":"USD","amount":"3.000001"}]
JSON
ar post "$book" "$practice/invoice.json" --revision 0 --request issue --actor operator --evidence invoice
ar report "$book" --as-of 2024-04-14
ar terms-intake "$book" Blitz/examples/company/invoice-terms.json --revision 1 --request amend-17 --actor operator --evidence fixture-register
ar terms-history "$book" --invoice TRAINING-17 --as-of 2024-04-15
ar queue "$book" --as-of 2024-04-15
ar report "$book" --as-of 2024-04-30
ar statement "$book" --customer 'Hawthorn Fixture' --as-of 2024-05-01
```

The April 14 report still shows one day overdue. The amendment took effect April 15, when the invoice left the overdue assignment queue. On April 30 the invoice is due that day. On May 1 its entire open amount is one day overdue. The customer statement retains the April 13 due date on the original invoice row and shows the subsequent amendment separately. Independently scheduled promises and collection tasks keep their own deadlines.

## Source and correction

The [practice source](../examples/company/invoice-terms.json) shows all eleven required fields. Supply one UTF-8 JSON object of up to 256 KiB. Use integer schema version 1, a new globally unique `id`, effective `date`, exact `invoice`, `customer` and three-letter `currency`, and local `source` and `reason` labels. Dates use YYYY-MM-DD.

The first `supersedes` is the original invoice ID. Every later amendment names that invoice's latest amendment ID. The `previous_due` field must also match. Both checks matter when a date changes and later returns to its original value. Set `new_due` to a different date on or after issuance. A shorter corrected deadline may already be past on the effective date. The operator can inspect the current predecessor and both dates using `terms-history`.

An amendment requires a positive outstanding balance and an effective date allowed by the journal's chronological and closed-period controls. A supported reversal can reopen a settled balance. To undo a mistaken amendment, enter a new, correctly dated source that cites it and restores the intended due date. Retrying an identical accepted request is safe. A changed source under the same key or a stale predecessor leaves the journal head intact.

## Compare, audit and recover

The [open-item bridge](ar-open-items.md) compares each extract with the due date effective at its own cutoff. Each invoice row shows `opening_due`, `closing_due` and ordered `terms_changes` after the opening cutoff through the closing cutoff. The existing `due` field remains the closing due date. An invoice issued within the interval has a null opening due date. Dates can differ while all monetary movement totals are zero.

Use `terms-history` for the recorded reason, source digest and open balance at each amendment. The journal retains the original source bytes and actor in `ar audit WORK --revision N`. A [pinned backup and fresh restore](ar-operations.md#verify-and-recover) reproduce earlier terms, aging and bridge results. A source proves what the operator recorded locally. The software does not authenticate the parties or send revised invoices to anyone.

## Verification

Before this change, an accepted invoice's due date could only be read from the original issue. The CLI checks exercise a leap-day original due date, same-day changes in journal order, shortening, stale predecessors, fully settled and reopened balances, frozen periods and recovery. An independent calendar and integer-millionths calculation checks 384 account dates and their opening/closing bridge dates. The bridge rejects a wrong due date at either endpoint even when all monetary totals agree.

```sh
python -B -m unittest discover -s tests -p 'test_ar_invoice_terms.py'
```
