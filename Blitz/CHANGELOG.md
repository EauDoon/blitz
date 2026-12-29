# Changelog

## Fixes from a second review, 24-12-2026 (source)

- `amend.py compare` read text that the other side moved with tracked changes as if it still stood in its old place, so it reported the move as an extra clause and counted no tracked changes. It now reads the document as it is after the move. `scan` counts moves too.
- `align_gate.py` ended with `ALIGN PASS` and exited 0 when a contract heading was renamed or two headings changed places. It now fails.
- `amend.py track` wrote the deletion mark of a paragraph in a position that the Word format does not allow, when the paragraph held an earlier tracked insertion, a section break or a formatting revision.
- `company.py calendar --compare-to` exited 0 when the earlier schedule had unknown amounts. It now exits 2, as `cash --compare-to` does.
- `company.py capacity --move` refused a transfer that turned a dependency conflict into an unknown. It now accepts and reports it.
- `frontend-scroll-craft`: `serve.mjs` and `workspace.mjs` did nothing and exited 0 when the skill folder was a symlink, which some installers create. They now run.

## Shorter path for ordinary requests, 24-12-2026 (source)

An ordinary request now reads less before it starts:

- The router (`skills/blitz/SKILL.md`) holds the rules for ordinary work and is about half its earlier length. The operating contract still governs; the router names the cases that need it. Stage, pilot, DELTA and receipt rules moved to `skills/blitz/references/stage-work.md`.
- `skills/blitz/references/outgoing-text.md` is one page for an email, a message or a short memo. Those requests opened four or five style methods before.
- `legal-contract/references/review-checklist.md` is complete for a review that changes no file.
- The router asks for the sum of each quote, invoice and table before its total is used, and sets what a reply must tell the owner.

It was measured on ten synthetic requests, with paired runs of the earlier and the new text and a blind comparison of the results; `docs/ROUTER_SPEED.md` in the source repository has the figures. The 25 method identities, four record names, schemas, scripts and calculations are unchanged.

## Router, contract redline and platform fixes, 23-12-2026 (source)

Router:

- A company workspace made by `company.py init` now says "This is a Blitz project" in file 00 and holds the stage table that the router reads. The router's scope gate declined these workspaces before.
- The router states where each method lives, which copy wins when the host has its own, and what to do when a method names a skill that the kit does not hold. `website-cloner` was missing from the routing matrix and is now in it.
- An ordinary request needs two files before its methods, the router and the operating contract. The entry page no longer sends a reader who came from the router back to it.

Contract redlines (`legal-contract`):

- `amend.py track` moved text past a tab or line break in the same Word run. "Fee: USD 100, tab, due monthly" became "Fee: tab, due monthly, USD 250". It also refused a change next to a tab, and deleted a footnote reference inside the changed text. Text and references now stay in place, also in links, content controls and earlier insertions. LibreOffice confirms the result on 60 synthetic changes; Microsoft Word was not tested.
- `structure_gate.py` exited 0 on `STRUCTURE FAIL`, and `page_gate.py` accepted a file that it could not read. Both now exit 1.
- Both copies now match every row on the original text. Before, the redline searched text that an earlier row had changed, so it could refuse a plan that the clean copy accepted. A deleted paragraph that ends a table cell stays as an empty one, which Word needs.
- The plan file is read as UTF-8 on Windows, so a curly quote or a currency sign reaches the contract unchanged.

Tools:

- A ZIP with damaged compressed data ended the archive opener, the item exporter, the skill package checks and the identity scan with a traceback. Each now reports a failure. The two openers also refuse compression methods that the kit never writes.
- `build-check.py` gave no message when it could not read a package. It now says why. It also rejected a correct multi-line description in a file with Windows line ends.
- `init`, `ar init`, backup, restore and the source compilers work on macOS through its exclusive rename.
- `chatgpt_stage.py` publishes its output in one step, so an interrupted copy leaves nothing behind.
- An empty line in a cash CSV is skipped. A row with the wrong number of fields or a bad period label names its line.
- `verify_kit.py` names leftover cache files and says to delete them.
- `run_all.py` runs up to four suites at the same time, prints the output of a suite that fails and gives the number of skipped tests. An interrupt stops the suites that are running. `tools/run_tests.py` does the same for the repository tests.
- The `meta-skill` scripts read and write their files as UTF-8 on Windows.

The 25 method identities, four record names, schemas and calculations are unchanged. Published v2.1OAI-r1 archives remain unchanged.

## Revised invoice due dates, 03-12-2026 (source)

Operators can record a revised due date for an open invoice. Statements preserve original terms, aging and queues pick up changes on their effective dates, and open-item comparisons distinguish the due date at each cutoff. [Operator guide](setup/ar-invoice-terms.md).

## Single-invoice ceiling exceptions, 02-12-2026 (source)

Operators can retain, revoke and explicitly use an approval for one invoice above a standing ceiling. The register traces the original source and the use or expiry of each approval. [Operator practice](setup/ar-invoice-exceptions.md).

## Customer and currency invoice ceilings, 01-12-2026 (source)

A dated local decision can set, replace or release a ceiling on new invoices. The account register retains its source history, available amount and any overage caused by a correction. [Operator guide and practice file](setup/ar-credit-ceilings.md).

## Document-supported AR period close, 01-12-2026 (source)

The period owner can compare all outstanding invoices, unapplied payments and unapplied credit notes with an independent local extract, then freeze the period against the exact source and journal digests. Reports distinguish this close from the previous totals-only record. [Operator guide and practice files](setup/ar-subledger-close.md).

## Invoice-age cash application cohorts, 01-12-2026 (source)

Compare monthly invoice cohorts at fixed calendar ages. The report separates mature and immature face, cash and credit applications, allocation reversals and open balances. Paged invoice evidence preserves the full cohort denominator. Existing journals require no migration. [Fixture, controls and operator guide](setup/ar-cash-vintages.md).

## Amount-specific invoice disputes, 01-12-2026 (source)

A local claim notice can establish a partial dispute against a named invoice. The operator register shows its held, residual and excess amounts through cash applications, reversals, amendments and resolution. Historical claim evidence and the previous whole-invoice dispute schema remain readable. [Walkthrough and fixtures](setup/ar-dispute-claims.md).

## Open-invoice period comparison, 01-12-2026 (source)

Compare two independent open-item extracts to the books at their stated cutoffs and trace the movement between them to issued invoices, cash and credit applications and reversals. Equal currency totals still require matching invoice identities, customers, due dates and balances. Existing workspace files work without migration. [Operator guide and fixtures](setup/ar-open-items.md).

## Local net processor payout reconciliation, 30-11-2026 (source)

Period owners can account for a single bank deposit covering multiple booked payments less processor fees. A reviewed payout ties every original receipt ID, date and gross to one register, its net to the dated bank credit and both files to an explicit decision. Source corrections preserve prior fee breakdowns. [Fixture, controls and operating limits](setup/ar-payouts.md).

## Local collection-statement reconciliation, 30-11-2026 (source)

Period owners can compare original statement movements to booked payment evidence, explain non-AR movements and retain a digest-bound review in the existing journal. Different references require explicit attribution, and inconsistent running balances, unresolved credits/receipts, overlapping periods or contradictory adjacent balances prevent recording. Historical source bytes, corrections and superseded reviews survive pinned restore. [Source format, fixtures, failure criteria and evidence](setup/ar-bank.md).

## Grouped remittance advice and shared invoice checks, 30-11-2026 (source)

Local advice schema 2 supports multiple booked payments on one customer notice. Review individual evidence, decide a subset or an atomic group, recover an incorrect receipt match, and replay partial or corrected coverage by date. Both advice formats now suppress individually plausible suggestions that together exceed a shared invoice's open balance. The previous reader suggested USD 75 against a USD 50 invoice in a two-receipt case. [Group workflow](setup/ar-operations.md#review-one-advice-covering-several-receipts).

## AR remittance review and recovery fixes, 30-11-2026 (source)

Operators can stage local advice with byte-level provenance, inspect matching reasons, defer ambiguous rows, and post an explicit split or link an existing allocation trail. Reversals reopen review for the whole matched receipt. Kept promises can cite multiple dated cash installments and reopen after subsequent evidence corrections. Initializing, backing up, or restoring into another AR workspace now fails before writing; older source could make the outer journal unreadable. [Operator guide](setup/ar-operations.md).


## AR operations workspace V2, 30-11-2026 (source)

The new local AR journal records invoice and receipt intake, delayed allocations, corrections, dispute holds, payment promises and operator tasks. A checked period close preserves the historical cutoffs, and a pinned backup can be replayed in a fresh directory. Operators can migrate a V1 ledger, inspect source evidence and produce a customer-scoped statement. The workspace format is `blitz-ar-workspace.v2`. The original V1 calculator remains available. [Workflow, acceptance cases and limits](setup/ar-operations.md).

## Unreleased tool input fixes, 27-11-2026

Fixes three tool defects found by running the commands with malformed input. `company.py stress` now reports a deeply nested scenario file as a handled error with exit code 1; it previously ended in an uncaught `RecursionError` traceback. The shared `verify_archive.load_json` helper converts the same condition to a `ValueError`, so `scope_csv.py inspect` reports a deeply nested receipt as a failed check. The repository tool `tools/update_manifest.py` now parses its arguments before writing, so `--help` or a mistyped flag no longer rewrites `manifest.json`. The root README states that directory-creating commands support Windows and Linux only and that paths with a `.` or `..` component are rejected. Calculations, schemas, method identities and record names are unchanged. This is an unreleased source change; published v2.1OAI-r1 archives remain unchanged.

## Unreleased delivery capacity, 13-11-2026

Added a separate read-only resource planning module for ventures and departments. `company.py capacity` assesses supplied hours across shared resources and ordered periods, reports capacity overloads with contributing work, compares required effort with planned and by-due hours, and checks finish-to-start dependencies. Strict versioned JSON rejects ambiguous references, cycles, duplicates and misspelled fields. Unknown capacity and effort remain explicit; known conflicts remain visible alongside missing inputs. Calculations use exact decimals and include an input digest. Added a synthetic plan, schema/interpretation guide and regression coverage for hours, dependencies, unknowns and CLI exits. This is an unreleased source addition; published v2.1OAI-r1 archives remain unchanged.

## Unreleased cash scenarios, 13-11-2026

Adds a read-only `company.py stress` command with named collection-delay, receipt-multiplier and cash-cost scenarios. Reports complete period calculations, deferred collections, baseline differences and closing reserve gaps. Reuses the Decimal forecast engine, validates baseline cash continuity, retains unknown amounts and leaves input files unchanged. Includes a synthetic scenario set, usage guide and regression tests. This source change does not replace tagged archives or publish a release.

## Unreleased source update, 24-10-2026

Adds an optional customer-discovery and price-testing guide within the existing Frame/Test gates, selected past-behavior prompts in the call card, and commercial experiment fields for exact offers, buying units, evidence and objections. Distinguishes billing dates, payment due dates and collections when comparing cash timing. Clarifies that the call-card debrief clock belongs to a selected measured pilot. Preserves the lean default, department route, 25 method identities, four core record names and source/authority/recovery rules.

The 100 synthetic behavioral cases in `tests/evals/customer-discovery` were frozen before implementation. Case authoring, actual runs and semantic review are distinct evidence; results are reported separately. This is a source revision on main, not a replacement of the v2.1OAI-r1 tag, published archives or installed host copies.

## v2.1OAI-r1, 11-10-2026

Repairs the independent audit findings: preview containment/error handling; ZIP metadata and complete-history publication checks; scoped collection and recording; explicit unknown permissions; contrast thresholds; nested/styled SVG export; reference geometry; classic/module JavaScript checking; evidence-faithful rewriting; and transitive staging context. Adds a company/department START route, smaller graphic headings and inclusive resource wording.

Uses standalone Blitz naming across latest guides, compiler entrypoint, generated startup/runtime files and references. Existing public history is preserved. This content revision has distinct archive/tag identities; it does not replace earlier bytes. Licensing terms, 25 method identities, core record names, no-overwrite safeguards and human approval boundaries remain. Actual check results are recorded against the saved candidate separately.

## v2.1OAI, 11-10-2026

Presentation update: identifies Blitz as the Minimum Viable Initiative kit with the tagline “Listen, collect, sprint. / Reduce cycle time.” Adds an explicit founder walkthrough, output map and complete 25-method skills guide. Distinguishes source use, reference staging and native invocation without claiming measured automatic-selection reliability. Replaces repository artwork with an original responsive visual system and bounded motion, preserving the four business gates and all tool behavior.

Founder edition based on the verified v2OAI master. Adds a proportionate minimum viable initiative workflow, editable brief/cash inputs, local starter and cash calculation, independently synthetic examples and first-user checks. Adds shared-CSV scope/provenance tooling and truthful working-copy handoff guidance.

Preserves the 25 method identities, four core record names, evidence/authority/recovery rules, archive safety, explicit item export and reproducible Blitz-compatible runtime. Generalizes owner/host wording and removes personal profiles, private account history, live-case-derived examples and unneeded private environment dependencies from the reusable edition. Original v2 bytes remain separate and unchanged.

Adds reproducible release packaging, CI, regression/adversarial cases and publication checks over tracked content and reachable Git history. Test outcomes are recorded separately against the actual candidate; this changelog does not certify them.

Publication preparation adds a founder-facing repository README and original responsive workflow artwork. Component notice repairs retain the verified Gauntlet CC BY/MIT and presentation/Meta Skill Apache terms. Anti-slop carries an explicit CC BY-SA 4.0 adapter scope for its two adapted instruction files and the verified upstream notices. The 37 product entries use newly drawn, labeled generic symbols, including two former placeholders; copied product artwork is replaced throughout the bundled examples. The 50 generic Tabler entries, all 87 catalog keys and all 25 method identities remain. A standalone release guide brings first use, migration, verification and rights boundaries into the kit archive. The README uses its readable vertical workflow through 820-pixel viewports. The README also includes an original 4.8-second motion illustration with a static fallback. Public distribution uses a fresh reviewed source snapshot; these changes do not authorize publication of earlier Git snapshots.

## v2OAI, 02-10-2026

Unified operating contract, natural request routing guidance, complete source compiler, runtime closure, archive integrity and safe extraction, and reference/working-copy export rules. Historical release identity is recorded in the new manifest. Historical live application or test results do not transfer to v2.1.

## Earlier lineage

v1.1 through v1.5 developed lean execution, context acquisition, operating-loop recovery and item exports. Source originals preserve the full audit history. This repository begins with a sanitized v2.1 tree and does not import personal source histories.
