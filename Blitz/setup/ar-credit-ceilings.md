# Apply a supplied ceiling to new local invoices

An operator can enter a dated decision about how much open invoice balance one customer may carry in one currency. A posting that would cross the ceiling fails before any part of the batch reaches the journal. A receipt, application correction or newly entered ceiling can still be recorded when an account is over its ceiling.

## Practice with a synthetic account

From the checkout, use a fresh directory outside the kit. The sample customer already owes USD 60 and has unapplied cash. The supplied ceiling of USD 75 leaves room for USD 15 in new invoices.

```sh
workspace="${PWD}-ceiling-practice"
fixtures=Blitz/examples/company
ar() { python -B Blitz/setup/company.py ar "$@"; }
ar init "$workspace"
ar post "$workspace" "$fixtures/invoice-vintages.json" --revision 0 --request sample --actor operator --evidence books
ar credit-intake "$workspace" "$fixtures/account-ceiling.json" --revision 1 --request register-terms --actor operator --evidence terms-sheet
ar credit-register "$workspace" --as-of 2024-03-10 --customer 'Hawthorn Fixture'
```

To test the boundary, save the following array as a local file alongside the workspace. Post it through the usual entry point with a new request key and the current revision.

```json
[{"type":"invoice","id":"HAW-PRACTICE","date":"2024-03-10","due":"2024-04-10","customer":"Hawthorn Fixture","currency":"USD","amount":"15"}]
```

```sh
ar post "$workspace" "$workspace-invoice.json" --revision 2 --request practice-issue --actor operator --evidence fixture-invoice
ar credit-register "$workspace" --as-of 2024-03-10 --customer 'Hawthorn Fixture'
```

The result is USD 75 open, zero available and zero over the ceiling. A further invoice for even 0.000001 USD with a fresh ID fails. A group of invoices whose first item fits and second item fails leaves the head, open invoices and unused IDs unchanged.

When a supplied approval covers only one over-limit invoice, use the [single-invoice exception workflow](ar-invoice-exceptions.md).

## Enter or replace a decision

The UTF-8 [example decision](../examples/company/account-ceiling.json) contains all ten required fields. Source size is limited to 256 KiB. Use a globally unique record ID, a journal-ordered ISO effective date, exact case-sensitive customer label, uppercase three-letter currency, and local source and reason labels. Use additional decisions to retain the history.

| Decision | action | limit | supersedes |
| --- | --- | --- | --- |
| First ceiling | set | Nonnegative fixed-point decimal string | null |
| Replace an existing ceiling | set | New decimal string | Latest ID for the same customer and currency |
| Release an active ceiling | release | null | Latest active decision ID |
| Reinstate a released ceiling | set | New decimal string | Release ID |

Limits accept 18 integer and six fractional digits. Zero stops new positive invoices. A first or replacement ceiling below the existing open balance reports the excess immediately. Release has no numeric ceiling. The register still shows the open amount, source hashes and prior decisions. Released accounts have null available and over-limit amounts. Accounts with no decisions are absent. The as-of date is inclusive, and same-day decisions follow journal order.

The gate uses gross open invoice balances in the exact account. Posting cash or a credit note alone creates no capacity. Applying either to an invoice reduces exposure, including applications made through remittance acceptance. A reversal increases exposure, even above the ceiling. The next invoice is checked against that higher amount. Disputes, promises, bank evidence and unapplied funds leave the gate unchanged. Each new invoice must fit when its event is processed, including within a batch. Other customers and currencies keep their own history and capacity.

## Audit and recovery

The intake retains the original UTF-8 bytes, including whitespace, in the immutable event. Inspect the source and the posting actor and evidence with `ar audit WORK --revision N`. Retrying an accepted request with identical content returns its original committed revision. A changed file, reused record ID, stale revision or wrong predecessor fails. The ordinary close prevents backdating a decision into the frozen period. Keep the journal head for `ar backup` and restore into a fresh directory. [Journal recovery](ar-operations.md#verify-and-recover)

This control uses only the operator's local decision and the journal's exact customer labels and currency codes. It provides no identity resolution, credit assessment, external approval, currency conversion or bank connection. A policy release or replacement uses the same local workspace permissions as other journal writes. Store private sources outside the kit.

## Verification

Before this change the ordinary CLI accepted 80, 15 and 15 of synthetic invoices for one account without a place to express a ceiling of 100. The acceptance check requires the two additional invoices together to fail atomically at that ceiling. A separately computed micro-unit balance checks issued faces minus active allocations through a reversal and two restored report dates. Other tests cover two currencies and customers, unapplied funds, at-limit issuance, same-day replacement and release, remittance acceptance, prior close digests, zero ceilings and malformed sources.

```sh
python -B -m unittest discover -s tests -p 'test_ar_credit*.py'
```
