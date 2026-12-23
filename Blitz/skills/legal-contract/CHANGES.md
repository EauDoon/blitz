# legal-contract adaptation record

## Unreleased, 23-12-2026

Modified by EauDoon. `scripts/amend.py track` split a run at the changed text and left any later tab, line break or text node of that run in front of it. The accepted redline then had its words in the wrong order. In 577 random single changes on synthetic paragraphs with tabs and breaks, the old script moved text in 131 and refused 279; the new script applies all 577, accepting gives the clean copy and rejecting gives the original. A change next to a tab or break in the same run now works. A tracked paragraph deletion also marks runs inside a hyperlink, a content control or an earlier insertion. The plan is read as UTF-8 on every platform, and a missing argument, plan or document gives a message. `structure_gate.py` now exits 1 on `STRUCTURE FAIL`. `page_gate.py` and `align_gate.py` fail when `pdftotext` is missing or cannot read a PDF.

## v2.1OAI, 11-10-2026

Adapted from the corresponding method in Blitz v2OAI. The method identity is retained. Personal profiles, account observations, private-case narratives and internal operating history were removed or replaced with configurable guidance and synthetic examples. The untouched v2OAI source remains a separately preserved baseline, outside this repository.

Method availability is not installation, successful execution, or evidence of business outcomes. Use active host capabilities and task authority. Existing licenses and attribution notices remain applicable; see `../provenance.md`.
