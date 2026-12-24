# Migrate from v2OAI

## Invoice due-date amendments

Existing journals replay with their original hashes. Upgrade every reader and writer before recording a `record-invoice-terms` event. A pinned restore reproduces original and amended deadlines and their corresponding aging. The bridge retains the previous `due` field as the closing date. [Source and recovery](../Blitz/setup/ar-invoice-terms.md).

## Invoice-specific approvals

Existing invoice, ceiling and close records replay with their original digests. Upgrade all readers and writers before recording `record-credit-exception` events or posting an invoice that cites `credit_exception`. Save a pinned backup to reproduce the approval, revocation and posting history. [Source contract and recovery](../Blitz/setup/ar-invoice-exceptions.md).

## Local invoice ceilings

Older V2 journals keep their original digests and initially have no ceilings. Upgrade readers and writers together before recording the first `record-credit-decision` event. A pinned backup restores the original sources and enforcement from journal history. [Source contract and operator guide](../Blitz/setup/ar-credit-ceilings.md).

## Document-supported close

Existing V2 journals and aggregate close events replay without conversion. A document-supported freeze adds a `record-subledger-close` event carrying its reviewed head and local source bytes. Retain an independent head and backup, and upgrade each reader and writer before recording one. Historical aggregate closes remain visibly labeled `close`. [Source contract and recovery](../Blitz/setup/ar-subledger-close.md).

## Amount-specific disputes

Existing journals replay without conversion. Legacy disputes retain full-invoice scope. Before documenting a quantified dispute, pin a backup and upgrade every reader and writer to support `record-dispute-claim`, `amend-dispute-claim` and the evidence field on its resolution. The workspace format stays at V2. [Source schema, comparison and recovery](../Blitz/setup/ar-dispute-claims.md).

## Processor payout reviews

Existing statement-only decisions use version 1 and replay under this reader without conversion. When supplying a payout register, use version 2 decisions with both source digests. The new `record-payout-review` event embeds the statement, register and decision bytes. Pin the latest workspace head and update each reader and writer before recording this event. Original records and workspace format stay intact. [Source contract and recovery](../Blitz/setup/ar-payouts.md).

## Local clearing-statement reviews

No conversion is required for previous AR workspaces. The optional `record-bank-review` and `withdraw-bank-review` events add a statement review to the same versioned journal. Upgrade readers and writers together before recording these events and retain the existing trusted head. Completed reviews embed the supplied evidence files. Use the single-account, single-currency scope and privacy boundaries described in the [statement guide](../Blitz/setup/ar-bank.md).

## Grouped remittance advice

Single-receipt files keep advice schema version 1. Use advice schema version 2 for a notice that identifies multiple booked receipts. The underlying AR workspace remains `blitz-ar-workspace.v2`. Upgrade readers and writers together before posting group events. Existing single-receipt journal hashes remain verifiable without conversion. A retained round-two fixture verifies its original head after backup and restore with the grouped reader. Older readers reject unknown grouped events. See the [group input and review examples](../Blitz/setup/ar-operations.md#review-one-advice-covering-several-receipts).

## Remittance review and installment evidence

The updated source replays existing V2 journals without rewriting entries or changing their digests. Upgrade every reader and writer before recording an intake, remittance decision or installment promise. Older readers recognize only their original event types and fields. Preserve a pinned backup before adopting the new events.

Older source allowed a workspace to be created inside another workspace. The outer workspace then reports an unexpected member. Verify the inner workspace against its independently retained head, export it to a fresh sibling directory, and verify the copy. Relocate the original child intact outside the outer workspace with the operator’s approval. Verify the outer workspace against its own retained head. The init, backup and restore reject such nested destinations before writing.

## Local AR workspace V2 on main

To move a supplied V1 receivables file into a durable workspace, create an empty destination with `company.py ar init`, then run `company.py ar migrate`. Compare a historical cutoff before posting new events. Migration records the source digest and preserves the original file. Operating limits, date ordering, controls, and pinned restore instructions are in the [AR guide](../Blitz/setup/ar-operations.md). The V2 identifier applies to the source workspace format. Existing tagged downloads retain their original kit version.

v2.1OAI is a separately commissioned successor. The original v2OAI archive and manifest identities remain in Blitz/manifest.json; they identify the source, not this new release. The repository begins with sanitized v2.1 files. No original archive, private source history, personal profile or live company case is committed.

## Existing company or item

1. Preserve the working records, instruction body and source snapshot. Verify the old artifact using its own trusted digest. Do not use the v2.1 digest for a v2 archive.
2. Read the company profile and adopt only the prompts needed for the next decision. Reuse filled 00/03/09/10 records. Keep names, identities, adopted position and decision log history; never replace them with initializer output.
3. Record the adopted package version and any changed company assumptions through the responsible owner. A new package does not silently amend the company's position of record.
4. Add collection timing, cash floor, contribution and delivery capacity to an existing model if absent. Blank remains unknown, zero explicit. Record currency, periods and source/assumption dates.
5. Review any working-copy startup instructions and active revision after a change. Keep its parent's identity only in lineage. Recompute the copy's manifest and rerun affected checks; do not retain a claim of byte identity with an earlier revision.
6. Test the requested next task, save, reopen and resume with declared prerequisites. Actual host routing, installation and adoption require their own evidence.

The initializer only creates a new directory. It does not import, merge or migrate existing records, and refuses an occupied destination.

## Compatibility

The 25 method folder identities and four core record names remain. Personal voice guidance now asks for an explicitly supplied style brief or approved examples; it does not emulate a bundled personal profile. Optional host role suggestions are not an installed-account inventory.

The Blitz compiler/opener/item-exporter interfaces and 17-file source-set shape remain. Generated filenames now use v2.1OAI, so saved v2 references must be updated only when that host application is explicitly authorized. Company guidance is included in Shared, and new local scripts/templates in the runtime. Builder tests, answer keys, historical review notes and worked examples stay in the master/repository rather than the runtime.

Python 3.12+ is the supported release-test target. Runtime generation and atomic directory publication support Windows, Linux and macOS. The inherited no-replace publication helper fails closed on unsupported platforms. Windows native symlink cases can be blocked by OS privilege; Linux CI exercises them on every change and macOS CI once a week. No package pass proves every imported optional script's external dependencies or arbitrary host behavior.

Export contract schema 1 and archive manifest schema 2 remain compatible. CSV scoping is an opt-in preparation tool before the existing exporter, not a silent schema change. File allowlisting still requires content and permission review. A source projection preserves source hash/revision/filter and selected columns without bundling the raw mixed dataset.

## Rollback

Stop using the new package and reopen the preserved original with its trusted digest. Preserve company decisions and legitimate working-copy changes independently; do not restore blank templates over them. Reverse host application only when authorized, using the saved exact prior instructions/sources. This release performs no host installation to undo.

## v2.1OAI-r1 content revision

Adopt the new immutable master and begin at `Blitz/START.md`. The source compiler is now `Blitz/setup/build_context.py`; its source guide is `Blitz/setup/source-use.md`. Generated names use the `Blitz_` prefix and `v2.1OAI-r1` version. Regenerate the complete source set together; do not mix an old register/index with new runtime bytes. Reapply any host source changes only with their own authority and verify saved readback. Existing public history and private originals are retained, not rewritten.

Preserve filled records and adopted decisions. This revision corrects method guidance and helpers; it grants no installation, external action or live-company readiness. The optional reference stage includes one unchanged master snapshot for dependency closure and remains a comparison artifact.
