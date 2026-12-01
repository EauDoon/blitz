# Compare applied cash at the same invoice age

A period close shows what is open today. Comparing invoice months requires observing each invoice after the same number of days, keeping credit notes separate from applied cash and keeping fully settled invoices in the population. Use this read-only report to compare historical application evidence within a currency.

## Reproduce the February comparison

Use a fresh directory outside the source checkout. The [synthetic journal events](../examples/company/invoice-vintages.json) include a leap-day issue, unapplied cash, payments, credit notes, and dated allocation reversals.

```sh
workspace="${PWD}-vintage-practice"
python -B Blitz/setup/company.py ar init "$workspace"
python -B Blitz/setup/company.py ar post "$workspace" Blitz/examples/company/invoice-vintages.json --revision 0 --request sample --actor operator --evidence books
python -B Blitz/setup/company.py ar cash-vintages "$workspace" --issued-from 2024-02-01 --issued-through 2024-03-01 --as-of 2024-03-07 --days 0 7 30 35 --details
```

The February USD cohort contains three invoices with a total face of 200. The March EUR invoice has its own cohort.

| Age in days | Mature invoices | Mature face | Immature face | Net cash applied | Net credit applied | Open at that age | Cash % |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 3 | 200 | 0 | 30 | 30 | 140 | 15 |
| 7 | 3 | 200 | 0 | 90 | 30 | 80 | 45 |
| 30 | 1 | 100 | 100 | 60 | 40 | 0 | 60 |
| 35 | 1 | 100 | 100 | 0 | 40 | 60 | 0 |

At day 30, only the February 1 invoice has matured. Its observation date is March 2. The USD 60 application reversal on March 3 affects day 35. The February 29 invoices reach day 7 on March 7. Counting their face in the day-30 denominator on March 7 would halve the reported cash percentage.

## Read the evidence

- The issue window is inclusive and ends on or before the as-of date. Each cohort groups original invoices by calendar issue month and currency. A partial-month window includes only the selected days. Settled, disputed and untouched invoices remain in the population. Receipt booking, unapplied balances, disputes, and promises alone do not change observed applied cash.
- An invoice reaches age N on its issue date plus N calendar days. The report counts applications and reversals up through the end of that day, including the issue day at age zero. The as-of date determines which observations are available. An invoice due date has no bearing on this age calculation.
- Each horizon reports counts and face separately for mature and immature invoices. All amounts below those controls describe only mature invoices at their own observation dates. Gross cash and credit applications and their respective reversals are positive amounts. Subtract each reversal subtotal from the corresponding gross subtotal to get the two net figures. Net cash plus net credit plus open equals mature face.
- `cash_rate_pct` is 100 times net applied cash divided by mature face, rounded half-even to six decimal places. A zero percentage is an observed result. A null percentage means no mature face. An empty issue window returns an empty cohort list. Comparisons across ages can therefore cover different invoice populations.
- Supply `--customer` for an exact customer and `--expect-head` for an independently retained journal digest. The returned head identifies the complete workspace snapshot, including events beyond a historical cutoff. Those later events are excluded from the measurements and evidence.
- `--details` shows the original invoice face, each maturity decision, the actual observation dates, and signed changes to outstanding balances by application ID, receipt or credit ID, and journal sequence. The activity trail runs through the as-of date. Individual horizon observations include only entries through their own dates. An immature invoice has a null observation date at that age.
- Up to 12 distinct ages from 0 through 3,650 days may be supplied. Defaults are 30, 60 and 90. Detail pages contain up to 100 invoices by default. Use `--details --limit 25` and then `--after-invoice` with the returned `next_after_invoice` and the same pinned head. Allowed page sizes are 1 through 500. Every page retains the full selected cohort totals.

The method measures application timing in the local books. Cash may have arrived earlier than its application date. It neither establishes bank clearance nor projects future collections. The as-of view relies on the effective dates supplied in the journal.

## Acceptance evidence and recovery

The acceptance threshold was exact reconciliation of mature face, separation of cash from credit, and exclusion of immature face from the cash denominator. A balanced but misclassified ledger was the adverse case. Swapping the first invoice's payment and credit-note sources preserved its zero open balance at age 30 and changed its cash percentage from 60 to 40. A later reversal changed subsequent ages without changing earlier observations.

The CLI regressions exercise same-day cash and credit, six-decimal percentages, customer isolation, paging, missing or invalid ages, unchanged head and byte-equivalent report data after pinned restore. An independent integer oracle compares 80 reports from 20 seeded ledgers across three currencies, including exact half-even ties. The preceding claim-workflow journal retains its original digest and dispute history. To reproduce a report later, retain the command and head, restore the journal to a fresh directory with that head, and rerun the same selection. See the [workspace recovery procedure](ar-operations.md#verify-and-recover).

```sh
python -B -m unittest discover -s tests -p 'test_ar_cash_vintage*.py'
```
