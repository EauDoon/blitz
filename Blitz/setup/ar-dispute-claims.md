# Review a partial invoice dispute

A customer challenges three units on a USD 100 invoice. The notice identifies USD 30 in dispute. The operator needs to keep the notice, see the remaining USD 70, and revisit that split as cash or credit is applied. This local workflow records the claim and its disposition. The invoice, receipt and application ledger provides the accounting balances.

## Reproduce the case

From a source checkout, choose a new workspace outside the repository. All files below contain synthetic records.

```sh
workspace="${PWD}-claim-practice"
fixtures=Blitz/examples/company
python -B Blitz/setup/company.py ar init "$workspace"
python -B Blitz/setup/company.py ar post "$workspace" "$fixtures/claim-books.json" --revision 0 --request books --actor operator --evidence fixture-books
python -B Blitz/setup/company.py ar claim-intake "$workspace" "$fixtures/partial-dispute.json" --revision 1 --request notice-07 --actor operator --evidence fixture-notice
python -B Blitz/setup/company.py ar dispute-register "$workspace" --as-of 2026-06-03 --customer "Sage Fixture"
python -B Blitz/setup/company.py ar queue "$workspace" --as-of 2026-06-03
python -B Blitz/setup/company.py ar post "$workspace" "$fixtures/claim-followup.json" --revision 2 --request followup --actor operator --evidence fixture-review
python -B Blitz/setup/company.py ar dispute-register "$workspace" --as-of 2026-06-05 --customer "Sage Fixture"
python -B Blitz/setup/company.py ar dispute-register "$workspace" --as-of 2026-06-08 --customer "Sage Fixture"
```

The [books](../examples/company/claim-books.json) contain two USD 100 invoices for different customers. The [claim notice](../examples/company/partial-dispute.json) names B-100, Sage Fixture and USD. The [follow-up events](../examples/company/claim-followup.json) apply one booked receipt in two installments, reverse the first application, amend the claim and resolve it.

| End of June day | Event on B-100 | Open | Held | Outside claim | Excess claim |
| --- | --- | ---: | ---: | ---: | ---: |
| 3 | Receive claim for 30 | 100 | 30 | 70 | 0 |
| 4 | Apply 80 | 20 | 20 | 0 | 10 |
| 5 | Apply remaining 20 | 0 | 0 | 0 | 30 |
| 6 | Reverse first application | 80 | 30 | 50 | 0 |
| 7 | Document revised claim of 12 | 80 | 12 | 68 | 0 |
| 8 | Record resolution | 80 | 0 | 80 | 0 |

**Read the split.** Held is the lesser of the current invoice balance and the active claim amount. Outside claim is open less held. Excess is the nominal claim less held. Positive excess marks `needs_claim_review`, including on a settled invoice. The source claim and its stated amount survive payments and reversals. This conservative overlap calculation cannot identify which specific line or disputed item a payment settled.

The register groups balances by currency. Omit `--customer` for the entire workspace. Supply an exact customer name for an internal view restricted to that customer, including reasons and evidence references. The separate `ar statement` command provides the customer statement. The queue lists an unassigned `review_outside_claim` item for the overdue residual and a `review_claim_excess` item for a claim beyond open. Existing invoice-wide tasks, promises and remittance suggestions keep their conservative dispute holds. A reviewer decides how to handle any residual locally.

## Record and revise evidence

Intake accepts one UTF-8 JSON object with the fields in the example. Positive fixed-point amounts accept 12 integer and six fractional digits. Supply an inclusive calendar date, original notice reference, stable case ID, owner, reason, invoice ID, exact customer and currency. The source file is limited to 128 KiB. A claim must fit the current open balance at intake. A customer notice reference can be used once, including after resolution. One active dispute per invoice avoids overlapping claims. The operator must verify the notice's provenance and scope. Each source must identify a single invoice and one currency.

The journal preserves the original notice bytes. The register shows their SHA-256 digest. Use `ar audit WORKSPACE --revision N` to read the corresponding event and its request, actor and evidence. An identical request key and byte-identical source can be retried safely. Changed bytes, overlapping disputes, reused references, incorrect identity, oversized amounts or an unexpected revision prevent the operation.

Use `amend-dispute-claim` via `ar post` with the case ID in `dispute`, the effective `date`, a positive replacement `amount`, a `reason` and an `evidence` reference. The original notice and previous amendments remain inspectable. Use `resolve` with `date`, `dispute`, `resolution` and `evidence` to close a quantified case. These decisions make no adjustment to cash, credit or invoice balances. Revising or resolving a dispute requires an open accounting date and the current expected journal revision. Previous cutoff views continue to replay.

Legacy disputes have no stated amount. While active they hold the whole open invoice and display `nominal: null`. Their established resolution schema and journal hashes remain valid. Before adopting the two new event types, pin a backup and upgrade the readers and writers together. Keep filled notices and backups in the operator's local evidence store.

## Acceptance evidence

The pre-implementation failure case was an overdue USD 100 invoice with USD 30 in dispute where the operator could see only a whole-invoice hold. The threshold was exact conservation of held plus outside claim at invoice and currency level, with an explicit exception when the claim exceeds the balance. Each dated result in the table was reproduced through the public CLI. The unrelated equal-value invoice preserved its original customer, balance and claim status.

The regression suite checks 2,000 independently constructed integer exposure calculations, rejected partial batches, wrong currency or customer, replay, source-byte integrity and a clean restore with the original claim and its later resolution. It also checks the preceding open-item comparison against its pinned legacy journal. Run both suites with `python -B -m unittest discover -s tests -p 'test_ar_claim*.py'`.
