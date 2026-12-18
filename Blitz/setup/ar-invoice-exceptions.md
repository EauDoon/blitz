# Authorize one invoice above a local ceiling

A customer can have a standing invoice ceiling and a separate written approval for one invoice above it. Record the approval from its local source, then cite it when posting that invoice. The journal compares the invoice and the resulting outstanding balance with the decision. The customer's ordinary ceiling continues to govern every other invoice.

## Practice on a synthetic account

In a source checkout, use a fresh temporary directory to keep the exercise outside the kit. The sample account starts with USD 60 open. Its ceiling is USD 75. The first additional invoice uses the remaining USD 15.

```sh
practice=$(mktemp -d)
book="$practice/books"
fixtures=Blitz/examples/company
ar() { python -B Blitz/setup/company.py ar "$@"; }
ar init "$book"
ar post "$book" "$fixtures/invoice-vintages.json" --revision 0 --request sample --actor operator --evidence books
ar credit-intake "$book" "$fixtures/account-ceiling.json" --revision 1 --request terms --actor operator --evidence books
cat > "$practice/fill.json" <<'JSON'
[{"type":"invoice","id":"AT-CAP","date":"2024-03-10","due":"2024-03-20","customer":"Hawthorn Fixture","currency":"USD","amount":"15"}]
JSON
ar post "$book" "$practice/fill.json" --revision 2 --request fill --actor operator --evidence books
ar exception-intake "$book" "$fixtures/invoice-exception.json" --revision 3 --request grant-17 --actor operator --evidence local-register
ar exception-register "$book" --as-of 2024-03-11 --customer 'Hawthorn Fixture'
```

The example authorizes invoice TRAINING-17 for USD 3.000001 through March 13, inclusive. Its maximum resulting open balance is USD 78.000001. The register shows an outstanding authorization and a posting check of `within_exception`. Recording it alone creates no invoice.

```sh
cat > "$practice/issue.json" <<'JSON'
[{"type":"invoice","id":"TRAINING-17","date":"2024-03-13","due":"2024-04-13","customer":"Hawthorn Fixture","currency":"USD","amount":"3.000001","credit_exception":"EX-BOARD-17"}]
JSON
ar post "$book" "$practice/issue.json" --revision 4 --request issue-17 --actor operator --evidence synthetic-invoice
ar exception-register "$book" --as-of 2024-03-13 --customer 'Hawthorn Fixture'
ar credit-register "$book" --as-of 2024-03-13 --customer 'Hawthorn Fixture'
```

The exception register now shows `used`, the invoice and USD 78.000001 open at posting. The account register shows its original ceiling of USD 75 and USD 3.000001 over that ceiling. The first register's latest `open` can change with subsequent allocations and corrections. Its `used.resulting_open` retains the posting-time amount.

## Prepare an approval or revocation

Use one local UTF-8 JSON object, up to 256 KiB. The [practice authorization](../examples/company/invoice-exception.json) shows every required field.

- Set `schema_version` to integer 1 and `action` to `authorize`. Give the source decision a unique ID distinct from the proposed invoice ID. Include its effective `date`, local `source` and `reason`.
- Identify the exact `customer`, `currency`, active ceiling decision ID in `policy`, future invoice ID in `invoice` and positive invoice face in `amount`. The invoice and authorization must use the same numeric face. A due date is an invoice field outside this source contract.
- Set `max_open` to the highest permitted **total outstanding invoice balance after posting** for that customer and currency. It must exceed the standing ceiling and cover the invoice face. Use a fixed-point decimal string with up to 18 integer and six fractional digits. The invoice face permits 12 integer and six fractional digits. Enter the last permitted date in `expires`.
- A target can have one outstanding approval at a time. Use a new source after an earlier approval expires or is revoked. Any subsequent standing-ceiling decision ends outstanding approvals under the previous decision, including a numerical restatement. The journal retains the first reason an unused approval ended.
- To revoke an outstanding approval, supply exactly `schema_version`, `action` set to `revoke`, a new `id`, the original ID in `authorization`, effective `date`, `source` and `reason`. Use the same `exception-intake` command. Revocation leaves the books untouched. A used approval retains its historical disposition.

## Review and recover

For an outstanding approval, `ordinary_ceiling_sufficient` means that a change in exposure lets the invoice post normally. Omit the optional invoice field in that case. The unused grant subsequently shows `target_id_used`. A posting check of `above_exception_maximum` means that the result would exceed the approved total. A later qualifying allocation can reduce it. Expired, revoked and replaced-policy authorizations cannot be used. Two separate grants never reserve or pool capacity. The journal checks the latest balance at each posting.

The register also lists `combined_conflicts` for accounts with multiple outstanding approvals. For example, if USD 75 is open, two invoices of USD 3.000001 each fit separate maxima of USD 78.000001. Together they would reach USD 81.000002. Whichever invoice posts last, its maximum is exceeded by USD 3.000001.

For each customer and currency, the check considers active targets in increasing order of their maximum, breaking ties by authorization ID. It reports the first group whose combined exposure exceeds that maximum. This is a lower bound on the conflict if the balance does not otherwise change. A later payment application could change it. An empty list neither reserves capacity nor approves posting. Check each target individually and use the latest journal.

All entries in a failed batch roll back, including an otherwise valid use. An identical request can be replayed after an interrupted response. A new request cannot reuse the same approved invoice. `ar audit WORK --revision N` returns the original authorization or revocation bytes. Keep a trusted head for backup and restore. Upgrade readers and writers together before recording the first exception. Previously recorded journals retain their original hashes. [Workspace recovery](ar-operations.md#verify-and-recover)

An operator supplies the approval and its source. The local journal records attribution and enforces its terms. It does not authenticate a signer, assess a customer, reserve capacity with another system or submit an invoice externally.

## Acceptance checks

The preceding workflow could enforce or change an account-wide ceiling. It could not represent a one-invoice exception. The acceptance threshold was to admit the exact approved face at its maximum and reject an equal-value substitute, an outdated decision or excess resulting exposure, preserving the previous head on rejection. The tests include a clean restore, two competing writers, an inclusive expiry boundary, source-byte retention, closed periods and 96 independent integer-accounting cases.

```sh
python -B -m unittest discover -s tests -p 'test_ar_invoice_exceptions.py'
```
