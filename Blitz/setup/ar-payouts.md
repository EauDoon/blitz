# Reconcile net processor payouts

A processor can deposit several gross customer receipts together after withholding fees. The journal books each receipt at its face amount on the original date. The bank shows one smaller credit on the settlement date. To explain that difference, supply the processor's item register alongside the bank statement and the local books. This walkthrough uses synthetic files and the offline AR workspace.

## Walk through the sample

From a source checkout, choose a fresh practice directory outside the repository and use the example files.

```sh
workspace="${PWD}-payout-practice"
fixtures="Blitz/examples/company"
python -B Blitz/setup/company.py ar init "$workspace"
python -B Blitz/setup/company.py ar post "$workspace" "$fixtures/ar-operations.json" --revision 0 --request practice --actor operator --evidence synthetic-books
python -B Blitz/setup/company.py ar bank-preview "$workspace" "$fixtures/payout-statement.csv" --payouts "$fixtures/processor-payouts.csv"
```

The preview exits 2 because no decision has been made. It shows the proposed batch, the individual book IDs and any differences under `unconfirmed_payouts`. The operator compares the original evidence before recording a decision.

| Evidence | What to verify |
| --- | --- |
| [Booked events](../examples/company/ar-operations.json) | R-101 was booked for USD 60 on April 1 and R-102 for USD 15 on April 5. |
| [Processor register](../examples/company/processor-payouts.csv) | The register identifies both payments, withholds fees of USD 1.80 and 0.45 and names the April 7 bank deposit. |
| [Statement](../examples/company/payout-statement.csv) | The named April 7 credit is USD 72.75. Opening balance 100 plus the deposit equals closing balance 172.75. |
| [Operator decisions](../examples/company/payout-decisions.json) | The version 2 decision approves the named payout for that bank reference and pins both original CSV files by SHA-256. |

```sh
python -B Blitz/setup/company.py ar bank-preview "$workspace" "$fixtures/payout-statement.csv" --payouts "$fixtures/processor-payouts.csv" --decisions "$fixtures/payout-decisions.json"
python -B Blitz/setup/company.py ar bank-record "$workspace" "$fixtures/payout-statement.csv" --payouts "$fixtures/processor-payouts.csv" --decisions "$fixtures/payout-decisions.json" --id P1 --reviewed-on 2026-04-09 --revision 1 --request april-payout --actor operator --evidence synthetic-comparison
python -B Blitz/setup/company.py ar bank-history "$workspace" --as-of 2026-04-09 --id P1
```

The accepted movement shows the processor gross of 75, fees of 2.25, net of 72.75 and both receipt IDs. In a mixed statement, `matched` counts accepted book gross, `processor_gross` counts the processor subset, and `matched_bank_credits` adds direct credits and processor net. Explained non-AR movements keep their own totals. Recording the review adds evidence to the journal. It makes no accounting entries for settlements or fees.

## Prepare and check the register

The UTF-8 CSV has the literal header `payout,bank_reference,settled,currency,receipt,received,gross,fee`. Each line is one whole booked payment. Rows for a payout may be interleaved with another batch. Each payout has one original bank reference, settlement date and uppercase three-letter currency. Use unique payout IDs and bank references within the register. Each original receipt ID can appear once in the entire review, including direct matches. Supply exact ISO dates and fixed decimal amounts with at most 12 integer and six fractional digits. Gross must be positive. A fee may be zero or the entire item gross. Each payout must leave a positive net. Limits are 100 items per payout, 500 total items and 128 KiB per source file.

Each batch must identify an actual incoming statement credit by reference, date, currency and exact gross less fees. Each constituent must correspond to a journal payment by receipt ID, original date, currency and full gross. Direct movements and explained non-AR entries can coexist with processor batches. All payouts, statement rows and in-scope books must be accounted for. An incomplete or failed review leaves the journal head intact.

Scope the statement to one currency and one collection account. Each receipt date and settlement must both fall inside its inclusive period. The journal has no receipt-level bank account, so only use a workspace whose receipts for the stated currency belong to that account. Cross-period settlements, split receipt payouts, refunds, negative adjustments, FX and identifying a specific processor merchant account require separate investigation. A local digest links the supplied bytes to the decision. The person supplying them owns their provenance.

## Corrections and recovery

When a register is reissued, inspect the changed items and calculate the new raw-file digest. A decision pinned to the old register will fail. Preview both new sources, then use a new review ID, request key and current revision with `bank-record --supersedes P1 --reason "Reissued fee breakdown"`. Earlier cutoffs and the superseded review retain the original items and fees. Capture the returned journal head independently. Copy to new directories using the following form, where HEAD is that retained value.

```sh
python -B Blitz/setup/company.py ar backup "$workspace" "${workspace}-backup" --expect-head "$HEAD"
python -B Blitz/setup/company.py ar restore "${workspace}-backup" "${workspace}-restored" --expect-head "$HEAD"
python -B Blitz/setup/company.py ar bank-history "${workspace}-restored" --as-of 2026-04-09 --id P1
```

## Acceptance evidence

Before this change, the sample's statement alone left USD 75 of booked receipts and USD 72.75 of deposits unexplained. The acceptance criterion was to recover the gross, fee and net amounts from the independent sources and reject a correct closing balance attached to the wrong receipt. Replacing R-102 with an unknown ID keeps the register totals and closing balance intact, but the review reports the missing payment. Relabeling a payout movement as non-AR or reusing a processor receipt on a direct credit also fails.

CLI regressions exercise rejected records, unchanged journal heads, repeat requests, equal-net fee corrections and byte-for-byte recovery of all three source files. An independent integer calculation checks every item and batch total in 40 generated registers. Run both suites from the checkout.

```sh
python -B -m unittest discover -s tests -p 'test_ar_payouts.py'
python -B -m unittest discover -s tests -p 'test_ar_bank.py'
```
