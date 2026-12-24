# legal-contract adaptation record

## Unreleased, alignment check, 24-12-2026

Modified by EauDoon. `scripts/align_gate.py` now fails when a heading was renamed or two headings changed places. It printed `ALIGN FAIL: heading list changed` and then `ALIGN PASS`, and exited 0, when the number of headings stayed the same.

## Unreleased, second review, 24-12-2026

Modified by EauDoon. `scripts/amend.py` now leaves out the old place of text that a tracked move took elsewhere, in `compare`, `apply` and `track`, and `compare` and `scan` count move marks. A tracked paragraph deletion puts its mark in schema order beside an earlier insertion, section break or formatting revision. Microsoft Word was not tested.

## Unreleased, 24-12-2026

Modified by EauDoon. `references/review-checklist.md` is now complete for a review that changes no file, so a review does not open the full method. It sets the order of the output, asks for the cost of each departure from the deal, leaves a blank where no source gives a price, date or name, and gives a length. The four review passes are unchanged. "Ok to sign" still waits for the integrity pass, which the review lists.

## Unreleased, 23-12-2026

Modified by EauDoon. `scripts/amend.py track` had three defects. It moved text past a tab, line break or text node in the same run. It deleted a footnote reference inside the changed text, which the clean copy kept. It moved an earlier tracked deletion to the end of the change. The accepted redline then differed from the clean copy, or the rejected one from the original. Each changed run is now marked where it stands, which also covers text that starts or ends inside a hyperlink, a content control or an earlier insertion.

`tests/test_contract_scripts.py` in the source repository generates 466 synthetic plans of one to four changes. The earlier script gave wrong text in 103 and refused 249. The new script applies all 466: accepting gives the clean copy and rejecting gives the original. LibreOffice gave the same result on a separate document with 60 changes. Microsoft Word was not tested.

Both copies now match every row on the original text and refuse the same plans: rows that overlap, and a change across a tab, break or field. Text that the script adds no longer copies a formatting revision or section break from its neighbour. A deleted paragraph that ends a table cell stays as an empty paragraph, and a tracked deletion of a field uses `w:delInstrText`. A tracked paragraph deletion also marks runs inside a hyperlink, a content control or an earlier insertion. The plan is read as UTF-8 on every platform. A missing argument, plan or document and a damaged document give a message. `structure_gate.py` exits 1 on `STRUCTURE FAIL`. `page_gate.py` and `align_gate.py` fail when `pdftotext` is missing or cannot read a PDF.

## v2.1OAI, 11-10-2026

Adapted from the corresponding method in Blitz v2OAI. The method identity is retained. Personal profiles, account observations, private-case narratives and internal operating history were removed or replaced with configurable guidance and synthetic examples. The untouched v2OAI source remains a separately preserved baseline, outside this repository.

Method availability is not installation, successful execution, or evidence of business outcomes. Use active host capabilities and task authority. Existing licenses and attribution notices remain applicable; see `../provenance.md`.
