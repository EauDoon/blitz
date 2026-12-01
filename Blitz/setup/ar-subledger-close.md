# Freeze a period against document-level evidence

A period owner has an independent closing extract of unpaid invoices, unapplied customer payments and unapplied credit notes. Two customer balances can be exchanged without changing the currency totals. Use the document-supported close to compare each remaining balance with the local books before freezing the period. This action writes one close to the local journal.

## Run the synthetic close

Start in a source checkout with a fresh directory outside the repository. These [dated journal entries](../examples/company/invoice-vintages.json) include partial applications, credits, reversals and a fully settled EUR invoice. The separate [closing extract](../examples/company/subledger-close.json) contains the five outstanding USD documents and a zero EUR row.

```sh
workspace="${PWD}-subledger-close-practice"
fixtures=Blitz/examples/company
python -B Blitz/setup/company.py ar init "$workspace"
python -B Blitz/setup/company.py ar post "$workspace" "$fixtures/invoice-vintages.json" --revision 0 --request sample --actor operator --evidence books
python -B Blitz/setup/company.py ar close-preview "$workspace" "$fixtures/subledger-close.json"
```

The preview returns the account currencies, source and book controls side by side, item counts, every document or currency difference, and any dates that block closing. For this extract the local and supplied balances agree:

| Currency | Outstanding invoices | Unapplied cash | Unapplied credit |
| --- | ---: | ---: | ---: |
| USD | 130 | 110 | 30 |
| EUR | 0 | 0 | 0 |

Three USD invoices contribute 60, 30 and 40. Receipt CASH-A has 110 remaining. Credit NOTE-B has 30 remaining. The other documents are fully settled. Compare the source bytes and its scope with the period owner's records. Retain the returned revision, head and source SHA-256 from that preview. The following values are for the exact files and opening request above:

```sh
reviewed_head=8b2db98e7d2b466cbafa66c19974dd968131b76e0a6040b6283d93a8185265f4
reviewed_source=3e5b998bb0c696c6ed49acd86b5fea51ee52a11bd20174ad809dd11e51ce3038
python -B Blitz/setup/company.py ar close-record "$workspace" "$fixtures/subledger-close.json" --id MAR-09 --expect-source "$reviewed_source" --expect-head "$reviewed_head" --revision 1 --request close-march --actor reviewer --evidence fixture-comparison
python -B Blitz/setup/company.py ar audit "$workspace" --revision 2
python -B Blitz/setup/company.py ar report "$workspace" --as-of 2024-03-09
```

The record command recomputes the comparison on the expected revision and requires the exact source and journal digests. A copy of the books can have identical balances and the same revision number but a different posting history. Its different head prevents it from accepting this review. A changed file, including a line-ending change, needs a fresh preview. The close freezes all event dates through the source cutoff. It makes no receipt, payment, credit, application, or invoice adjustment.

## Prepare a complete extract

Use one UTF-8 JSON object with precisely the fixture's fields:

- `schema_version` is the integer 1. `source` names a consistent external source and scope. `as_of` is an inclusive ISO calendar date.
- `controls` has one entry for every currency that has appeared on a local invoice or settlement by the cutoff, including fully settled currencies. Each entry has nonnegative decimal strings for `open`, `unapplied_cash`, and `unapplied_credit`. Use uppercase three-letter currency codes and no conversion.
- `items` includes every positive open invoice and every positive unapplied settlement across all customers and currencies at cutoff. Each object identifies the exact `id`, `kind` (`invoice`, `payment`, or `credit_note`), `customer`, `currency` and remaining `outstanding` amount. Split applications reduce the corresponding balances. Omit zero-balance documents. Each ID occurs once across all three kinds.
- The integer `item_count` must equal the number of items. The three declared controls in each currency must equal the sums of their respective rows within the extract. A fully settled ledger can have an empty item list and nonempty zero controls. An empty journal has no currency population to close under this schema.
- File size is limited to 256 KiB and the document count to 5,000 items, whichever limit is reached first. Item amounts permit 12 integer and six fractional digits. The controls permit 18 integer and six fractional digits. A source missing a document and a source that misidentifies its customer produce different diagnostics.

A ready preview exits 0. A well-formed source with differences or an ineligible date exits 2. Malformed sources and rejected writes exit 1. On a discrepancy, inspect the named IDs, make any supported correction in the current open journal period or source system, and preview again with a fresh revision and digests. Blitz does not authenticate the source system or establish that its full export was originally supplied. This workflow verifies these outstanding positions and the supplied cash/credit split. It does not certify bank balances, revenue recognition, due dates or a general ledger.

## Retry, correct and recover

If a record response is lost, repeat the same source, ID, origin head, request key, actor and evidence. A successful earlier request replays, even after the next period has new entries. Changed request content is rejected. A new close request against a frozen date is rejected. Further financial corrections must use the next open period. A historical preview can show matching balances at a past cutoff and still report a date blocker.

The ordinary report shows a compact close receipt with `type: record-subledger-close`, the source name, its digest, the reviewed head, the item count, and the original currency controls. The raw bytes remain in the immutable batch returned by `ar audit --revision N`. An older aggregate close retains `type: close` and its original controls. Preserve the current trusted head and update readers and writers together before recording a document-supported close. Pinned `ar backup` and fresh-directory `ar restore` replay both formats. [Workspace recovery](ar-operations.md#verify-and-recover)

## Acceptance evidence

The baseline closed the synthetic period from the three totals in each currency alone. The declared failure case was accepting a new document-supported close after swapping customer identities or offsetting two invoice amounts while leaving every control unchanged. The CLI tests reject those cases, exchanged payment/credit IDs, a missing zero currency, changed raw bytes and a same-revision fork. Rejection leaves the journal head intact.

A separate micro-unit calculation reconstructs all 48 outstanding documents across three currencies from synthetic applications and reversals. The parser tests independently check 40 multi-currency extracts. A successfully closed workspace preserves the source bytes, blocks a cutoff-day reversal, accepts a next-day reversal, and restores the earlier and later balances from a pinned backup. Run the regression tests from the checkout:

```sh
python -B -m unittest discover -s tests -p 'test_ar_close*.py'
```
