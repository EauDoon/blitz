# Blitz repository

This is the reusable package source, not a live company workspace. Read Blitz/AGENTS.md and the commission before editing. Keep .baseline originals immutable and excluded from Git. Keep project instances, credentials, personal profiles, actual company evidence and execution logs outside tracked files. Examples and adversarial cases must be independently synthetic.

Preserve the 25 method identities and the four 00/03/09/10 record names. A versioned company profile may add prompts without replacing filled records. Run the release checks and content review before publication. Regenerate the payload manifest after source edits, then validate it; a successful hash check does not establish business readiness or disclosure permission.

Use one owner per writable file set. Changes to imported methods must retain applicable notices. Publishing the private repository does not authorize public release, native installation, company formation, outreach, spending, or filings.

## How much to test

1. While you work, run only the tests for what you changed:

   ```sh
   python -B tools/run_tests.py --out .verification/one test_receivables        # one file in tests/
   python -B Blitz/evals/run_all.py --out .verification/suite --suite company   # one kit suite
   ```

2. When the change is finished, run the full set once. CI runs it again on the pull request.

   ```sh
   python -B Blitz/setup/verify_kit.py
   python -B Blitz/evals/run_all.py --out .verification/local
   python -B tools/run_tests.py --out .verification/tests
   python -B tools/check_publication.py
   ```

   Give each run a new `--out` folder.

3. If a check fails, fix the cause and run only the failed check again.

Do not run a passing check again when no file has changed since. Do not benchmark, or compare the old and new versions, unless the task asks for it.

Check as much as you need to when a bug is hard to reproduce or a change is risky. Here that means contract redlines, cash and receivables calculations, and release builds.

Never skip, weaken or delete a test to get a pass. Report the commands you ran and their results.
