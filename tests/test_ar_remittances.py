"""Exercise advice intake, operator review, correction and recovery by CLI."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "ar"]
SAMPLES = ROOT / "Blitz/examples/company"
SCENARIO = json.loads((SAMPLES / "ar-operations.json").read_bytes())
ADVICE = json.loads((SAMPLES / "remittance-advice.json").read_bytes())
DECISIONS = json.loads((SAMPLES / "remittance-decisions.json").read_bytes())
GROUP = json.loads((SAMPLES / "remittance-group.json").read_bytes())
GROUP_DECISIONS = json.loads((SAMPLES / "remittance-group-decisions.json").read_bytes())


class RemittanceWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.w = self.root / "work"
        self.call("init", self.w)
        self.book("post", SCENARIO, 0)

    def call(self, *args, good=True):
        p = subprocess.run(CLI + list(map(str, args)), text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0 if good else 1, (p.stdout, p.stderr))
        self.assertEqual(p.stderr, "")
        return json.loads(p.stdout)

    def book(self, mode, data, rev, key=None, good=True):
        file = self.root / "events.json"
        file.write_bytes(json.dumps(data).encode())
        return self.call(mode, self.w, file, "--request", key or f"request-{rev}",
                         "--actor", "fixture operator", "--evidence", "local example", "--revision", rev, good=good)

    def review(self, when="2026-04-11", *extra):
        return self.call("remittances", self.w, "--as-of", when, *extra)

    def balances(self, when="2026-04-11"):
        return self.call("report", self.w, "--as-of", when)["by_currency"]

    def test_continue_only_after_visible_advice_in_the_selected_list(self):
        self.book("intake", ADVICE, 1)
        self.book("intake", GROUP, 2)
        before = self.balances()
        for when, flags in [
            ("2026-04-09", ["--after", "ADV-999"]),
            ("2026-04-09", ["--groups", "--after", "ADV-101"]),
            ("2026-04-09", ["--after", "GROUP-75"]),
            ("2026-04-08", ["--after", "ADV-101"]),
            ("2026-04-08", ["--groups", "--after", "GROUP-75"]),
        ]:
            with self.subTest(when=when, flags=flags):
                error = self.call("remittances", self.w, "--as-of", when, *flags, good=False)
                self.assertIn("cursor", error["errors"][0])
        first = self.review("2026-04-09", "--limit", "1")
        rest = self.review("2026-04-09", "--after", first["next_after"])
        self.assertEqual([line["id"] for line in rest["lines"]], ["ADV-102", "ADV-201"])
        self.assertEqual(self.review("2026-04-09", "--groups", "--after", "GROUP-75")["groups"], [])
        self.assertEqual(self.balances(), before)

    def test_needs_review_filters_before_paging_and_restores_unresolved_reversals(self):
        self.book("intake", ADVICE, 1)
        receipt = self.book("post", DECISIONS, 2)
        args = ("remittances", self.w, "--as-of", "2026-04-10", "--needs-review")
        filtered = self.call(*args, "--limit", 1, "--expect-head", receipt["head"])
        self.assertEqual((filtered["review_count"], filtered["next_after"]), (1, None))
        self.assertEqual(filtered["lines"], self.review()["lines"][2:])
        self.assertNotIn("review_count", self.review())
        for flags in [("--line", "ADV-201"), ("--after", "ADV-101")]:
            self.call(*args, *flags, good=False)
        self.book("post", [dict(SCENARIO[13], date="2026-04-11", application="A-101")], 3)
        self.call(*args, "--expect-head", receipt["head"], good=False)
        self.assertEqual(self.call(*args)["lines"], filtered["lines"])
        first = self.review("2026-04-11", "--needs-review", "--limit", 1)
        self.assertEqual((first["review_count"], first["next_after"]), (2, "ADV-101"))
        self.assertEqual(first["lines"][0]["unresolved_reversals"], ["A-101"])
        second = self.review("2026-04-11", "--needs-review", "--after", "ADV-101")
        self.assertEqual((second["review_count"], second["next_after"]), (2, None))
        self.assertEqual(second["lines"], filtered["lines"])
        self.assertEqual(self.review("2026-04-11", "--needs-review", "--after", "ADV-201")["lines"], [])
        self.assertEqual(self.call("verify", self.w)["head"], first["head"])

    def test_mixed_closed_group_only_reopens_for_unreviewed_correction(self):
        self.book("intake", GROUP, 1)
        _, event = GROUP_DECISIONS
        first = event["decisions"][0]
        dismiss = {"member": "second", "action": "dismiss", "reason": "Outside the fixture"}
        self.book("post", [dict(event, decisions=[first, dismiss])], 2)
        options = ("--groups", "--needs-review")
        self.assertEqual(self.review("2026-04-09", *options)["review_count"], 1)
        self.assertEqual(self.grouped()["status"], "partially_accepted")
        self.assertEqual(self.review("2026-04-10", *options)["groups"], [])
        self.book("post", [dict(SCENARIO[13], date="2026-04-11", application="A-101")], 3)
        result = self.review("2026-04-11", *options)
        self.assertEqual(result["groups"], [self.grouped()])
        self.assertEqual(result["groups"][0]["status"], "needs_correction")
        self.assertEqual(result["groups"][0]["members"][1]["status"], "dismissed")
        correction = dict(first, action="correct",
                          allocations=[{"id": "restored", "invoice": "I-101", "amount": "20"}])
        self.book("post", [dict(event, date="2026-04-12", decisions=[correction])], 4)
        self.assertEqual(self.review("2026-04-12", *options)["review_count"], 0)

    def test_fixture_intake_evidence_explanation_and_decisions(self):
        before = self.balances()
        receipt = self.book("intake", ADVICE, 1)
        sha = hashlib.sha256(json.dumps(ADVICE).encode()).hexdigest()
        self.assertEqual(self.book("intake", ADVICE, 1)["result"], "replayed")
        self.assertEqual(self.review("2026-04-08")["lines"], [])
        page = self.review("2026-04-09", "--limit", 1)
        self.assertEqual(page["next_after"], "ADV-101")
        first = page["lines"][0]
        self.assertEqual(first["input_sha256"], sha)
        self.assertEqual(first["reason"], "explicit_invoice_reference")
        self.assertEqual(first["suggestion"], [{"invoice": "I-102", "amount": "10"}])
        page2 = self.review("2026-04-09", "--after", page["next_after"])
        self.assertEqual([r["reason"] for r in page2["lines"]],
                         ["reference_balances_require_split", "no_unlinked_matching_cash"])
        self.assertEqual(self.balances(), before)
        self.book("post", DECISIONS, 2)
        self.assertEqual(self.balances()["USD"]["open"], "55")
        self.assertEqual(self.balances()["EUR"], before["EUR"])
        self.assertEqual(self.balances("2026-04-09"), before)
        self.assertEqual([r["status"] for r in self.review()["lines"]], ["accepted", "accepted", "deferred"])
        st = self.call("statement", self.w, "--as-of", "2026-04-10", "--customer", "Juniper Fixture")
        self.assertNotIn("LINE-011", str(st))
        self.assertEqual(self.call("audit", self.w, "--revision", 2)["batch"]["sha256"], receipt["head"])

    def test_matching_uses_entire_receipt_then_reopens_on_previous_application_reversal(self):
        self.book("intake", ADVICE, 1)
        self.book("post", DECISIONS, 2)
        row = self.review("2026-04-10", "--line", "ADV-101")["lines"][0]
        self.assertEqual(set(row["applications"]), {"A-101", "A-102", "A-104"})
        reversal = {"type": "reverse", "date": "2026-04-11", "application": "A-101", "reason": "Correction"}
        self.book("post", [reversal], 3)
        row = self.review("2026-04-11", "--line", "ADV-101")["lines"][0]
        self.assertEqual(row["unresolved_reversals"], ["A-101"])
        self.assertEqual(self.balances()["USD"]["unapplied_cash"], "20")
        self.assertEqual(self.review("2026-04-10", "--line", "ADV-101")["lines"][0]["unresolved_reversals"], [])
        correction = dict(DECISIONS[0], date="2026-04-11", action="correct",
                          allocations=[{"id": "correct", "invoice": "I-101", "amount": "20"}])
        committed = self.book("post", [correction], 4)
        backup, restored = self.root / "backup", self.root / "restored"
        self.call("backup", self.w, backup, "--expect-head", committed["head"])
        self.call("restore", backup, restored, "--expect-head", committed["head"])
        live = self.review("2026-04-11")
        self.assertEqual(live, self.call("remittances", restored, "--as-of", "2026-04-11"))
        self.assertEqual(live["lines"][0]["unresolved_reversals"], [])
        self.assertEqual(self.balances()["USD"]["unapplied_cash"], "0")

    def test_manual_allocations_then_evidence_only_link(self):
        self.book("intake", ADVICE, 1)
        partial = dict(SCENARIO[4], id="fully", date="2026-04-10", invoice="I-102", amount="10")
        self.book("post", [partial], 2)
        row = self.review("2026-04-10", "--line", "ADV-101")["lines"][0]
        self.assertEqual(row["reason"], "receipt_fully_applied")
        before = self.balances()
        link = {"type":"qualify-remittance","date":"2026-04-10","line":"ADV-101","action":"link",
                "settlement":"R-101","applications":["fully","A-101","A-102"],"reason":"Matched full allocation trail"}
        self.book("post", [dict(link, applications=["fully","A-101"])], 3, good=False)
        self.book("post", [link], 3)
        self.assertEqual(self.balances(), before)
        reverse = dict(SCENARIO[13], application="fully", date="2026-04-11")
        reapply = dict(partial, id="new", date="2026-04-11")
        relink = dict(link, date="2026-04-11", applications=["new","A-101","A-102"])
        self.book("post", [reverse,reapply,relink], 4)
        self.assertEqual(self.review()["lines"][0]["unresolved_reversals"], [])

    def test_ambiguous_amount_requires_an_operator_and_no_double_use(self):
        when = "2026-04-09"
        invoices = [dict(SCENARIO[0], id=name, date=when, due=when, amount="10") for name in ("X", "Y")]
        self.book("post", invoices, 1)
        row = dict(ADVICE["lines"][0], invoices=[])
        doc = dict(ADVICE, lines=[row])
        self.book("intake", doc, 2)
        self.assertEqual(self.review()["lines"][0]["reason"], "ambiguous_equal_balances")
        duplicate = dict(row, id="other", reference="another line")
        self.book("intake", dict(doc, lines=[duplicate]), 3)
        self.assertEqual(self.review()["lines"][0]["reason"], "multiple_advice_lines_reference_same_cash")
        decision = dict(DECISIONS[2], line="other", action="dismiss")
        self.book("post", [decision], 4)
        before = self.balances()
        self.book("post", [dict(decision, action="reopen"), dict(decision, action="defer")], 5)
        self.assertEqual(self.balances(), before)
        self.book("post", [DECISIONS[0]], 6)
        self.assertEqual(self.review()["lines"][1]["reason"], "no_unlinked_matching_cash")
        self.book("post", [dict(DECISIONS[0], line="other")], 7, good=False)

    def test_reject_duplicate_source_stale_review_invalid_or_cross_customer_evidence_atomically(self):
        staged = self.book("intake", ADVICE, 1)
        duplicate = dict(ADVICE["lines"][0], id="renamed")
        self.book("intake", dict(ADVICE, lines=[duplicate]), 2, good=False)
        self.book("post", DECISIONS, 1, good=False)
        malformed = dict(ADVICE["lines"][0], type="stage-remittance", source="different", date=ADVICE["date"],
                         input_sha256="0"*64)
        self.assertIn("through intake", str(self.book("post", [malformed], 2, good=False)))
        for invalid in [dict(DECISIONS[0], settlement="R-102"),
                        dict(DECISIONS[0], allocations=[{"id":"bad","invoice":"I-201","amount":"10"}]),
                        dict(DECISIONS[0], allocations=[{"id":"partial","invoice":"I-102","amount":"8"}])]:
            self.book("post", [DECISIONS[2], invalid], 2, good=False)
        self.assertEqual(self.call("verify", self.w)["head"], staged["head"])

    def test_init_backup_restore_refuse_nested_workspace_and_preserve_both_heads(self):
        new = self.root / "other"
        zero = self.call("init", new)["head"]
        head = self.call("verify", self.w)["head"]
        for command in ("init", "backup", "restore"):
            args = [new/"nested"] if command == "init" else [self.w, new/"nested", "--expect-head", head]
            self.assertIn("inside an existing AR workspace", str(self.call(command, *args, good=False)))
            self.assertFalse((new/"nested").exists())
            self.call("verify", new, "--expect-head", zero)
        self.call("verify", self.w, "--expect-head", head)

    def test_suggestions_are_scoped_by_customer_currency_receipt_kind_and_due_balance(self):
        row = dict(ADVICE["lines"][0], invoices=["I-201"])
        self.book("intake", dict(ADVICE, lines=[row]), 1)
        self.assertEqual(self.review()["lines"][0]["reason"], "invoice_reference_unavailable")
        dispute = dict(SCENARIO[6], id="hold", date="2026-04-09", invoice="I-101")
        duplicate = dict(ADVICE["lines"][1], invoices=["I-101"])
        self.book("post", [dispute], 2)
        self.book("intake", dict(ADVICE, lines=[duplicate]), 3)
        self.assertEqual(self.review()["lines"][1]["reason"], "referenced_invoice_disputed")
        missing = dict(ADVICE["lines"][2], currency="USD", received="2026-04-05", amount="15")
        self.book("intake", dict(ADVICE, lines=[missing]), 4)
        self.assertEqual(self.review()["lines"][2]["reason"], "no_unlinked_matching_cash")

    def grouped(self, when="2026-04-11", group="GROUP-75"):
        return self.review(when, "--group", group)["groups"][0]

    def test_group_partial_acceptance_mixed_link_and_pinned_restore(self):
        baseline = self.balances()
        self.book("intake", GROUP, 1)
        self.assertEqual(self.book("intake", GROUP, 1)["result"], "replayed")
        self.assertEqual(self.review("2026-04-08", "--groups")["groups"], [])
        self.assertEqual(self.balances(), baseline)
        group = self.grouped()
        self.assertEqual(group["coverage"]["outstanding_advice_amount"], "75")
        self.assertEqual([m["id"] for m in group["members"]], ["first", "second"])
        old, decisions = GROUP_DECISIONS
        first, second = decisions["decisions"]
        self.book("post", [old, dict(decisions, decisions=[first])], 2)
        part = self.grouped()
        self.assertEqual(part["status"], "partially_accepted")
        self.assertEqual(part["coverage"]["by_status"]["accepted"]["advice_amount"], "60")
        self.assertEqual(part["coverage"]["outstanding_advice_amount"], "15")
        self.assertEqual(self.balances()["USD"]["open"], "55")
        self.book("post", [dict(decisions, decisions=[second], date="2026-04-11")], 3)
        self.assertEqual(self.grouped()["status"], "accepted")
        self.assertEqual(self.grouped("2026-04-10")["status"], "partially_accepted")
        self.assertEqual(self.grouped()["coverage"]["outstanding_advice_amount"], "0")
        self.assertEqual(self.balances()["USD"]["open"], "55")
        self.assertEqual(self.balances()["EUR"], baseline["EUR"])
        reversal = dict(SCENARIO[13], date="2026-04-12", application="A-101")
        rec = self.book("post", [reversal], 4)
        changed = self.grouped("2026-04-12")
        self.assertEqual(changed["status"], "needs_correction")
        self.assertEqual(changed["members"][0]["unresolved_reversals"], ["A-101"])
        self.assertEqual(changed["members"][1]["status"], "accepted")
        self.assertEqual(changed["coverage"]["outstanding_advice_amount"], "60")
        self.assertEqual(self.balances("2026-04-12")["USD"]["unapplied_cash"], "20")
        backup, restored = self.root / "group-backup", self.root / "replayed"
        self.call("backup", self.w, backup, "--expect-head", rec["head"])
        self.call("restore", backup, restored, "--expect-head", rec["head"])
        recovered = self.call("remittances", restored, "--as-of", "2026-04-12", "--group", "GROUP-75")
        self.assertEqual(recovered["groups"][0], changed)
        correction = dict(first, action="correct", allocations=[{"id":"fixed-predecessor","invoice":"I-101","amount":"20"}])
        self.book("post", [dict(decisions, date="2026-04-13", decisions=[correction])], 5)
        self.assertEqual(self.grouped("2026-04-13")["status"], "accepted")
        self.assertEqual(self.grouped("2026-04-12"), changed)

    def test_group_invalid_member_rolls_back_other_members_and_previous_event(self):
        self.book("intake", GROUP, 1)
        old, event = GROUP_DECISIONS
        first, second = event["decisions"]
        before = self.balances()
        head = self.call("verify", self.w)["head"]
        malformed = [dict(second, settlement="R-101"), dict(second, applications=["A-101"]),
                     dict(second, member="unknown"), dict(second, member="first"), dict(second, date="2026-03-01")]
        for bad in malformed:
            self.book("post", [old, dict(event, decisions=[first,bad])], 2, good=False)
            self.assertEqual(self.call("verify", self.w)["head"], head)
            self.assertEqual(self.balances(), before)
        self.assertEqual(self.grouped()["status"], "pending")
        self.book("post", GROUP_DECISIONS, 2)
        self.assertEqual(self.grouped()["status"], "accepted")

    def test_group_shared_receipt_ownership_across_groups_and_single_advice(self):
        group2 = dict(GROUP["groups"][0], id="G2", reference="other-reference")
        self.book("intake", dict(GROUP, groups=[*GROUP["groups"], group2]), 1)
        self.book("intake", ADVICE, 2)
        self.assertEqual(self.grouped()["members"][0]["reason"], "multiple_advice_lines_reference_same_cash")
        self.assertEqual(self.review()["lines"][0]["reason"], "multiple_advice_lines_reference_same_cash")
        self.book("post", GROUP_DECISIONS, 3)
        old, event = GROUP_DECISIONS
        first = event["decisions"][0]
        self.book("post", [dict(event, group="G2", decisions=[first])], 4, good=False)
        self.book("post", [DECISIONS[0]], 4, good=False)
        self.assertEqual(self.grouped(group="G2")["members"][0]["receipt_candidates"], [])
        self.assertEqual(self.review()["lines"][0]["receipt_candidates"], [])

    def test_group_release_preserves_prior_entries_and_allows_reattachment(self):
        self.book("intake", GROUP, 1)
        self.book("post", GROUP_DECISIONS, 2)
        event = GROUP_DECISIONS[1]
        release = {"member":"first","action":"release","reason":"Incorrect receipt selected","settlement":"R-101"}
        self.book("post", [dict(event, decisions=[release])], 3, good=False)
        rev = dict(SCENARIO[13], date="2026-04-11", application="GROUP-NEW")
        self.book("post", [rev,dict(event,date="2026-04-11",decisions=[release])], 3)
        member = self.grouped()["members"][0]
        self.assertEqual(member["status"], "pending")
        self.assertEqual(member["last_action"]["applications"], ["A-101", "A-102", "GROUP-NEW"])
        self.assertEqual(member["last_action"]["settlement"], "R-101")
        self.assertEqual(self.balances()["USD"]["unapplied_cash"], "10")
        self.assertEqual(self.grouped("2026-04-10")["status"], "accepted")
        self.book("intake", dict(ADVICE,date="2026-04-11"), 4)
        self.book("post", [dict(DECISIONS[0],date="2026-04-11")], 5)
        self.assertEqual(self.review()["lines"][0]["status"], "accepted")
        self.assertEqual(self.grouped()["members"][0]["receipt_candidates"], [])

    def test_group_mismatched_hint_can_be_reviewed_without_rewriting_source(self):
        source = GROUP["groups"][0]
        members = [dict(source["members"][0], receipt_hint="R-102"),source["members"][1]]
        doc = dict(GROUP,groups=[dict(source,members=members)])
        rec = self.book("intake", doc, 1)
        self.assertEqual(self.grouped()["members"][0]["reason"], "receipt_hint_unavailable_or_mismatched")
        event = GROUP_DECISIONS[1]
        self.book("post", [dict(event, decisions=[event["decisions"][0]])], 2, good=False)
        fix = {"member":"first","action":"hint","receipt_hint":"R-101","reason":"Compared the original evidence"}
        self.book("post", [dict(event, decisions=[fix])], 2)
        member = self.grouped()["members"][0]
        self.assertEqual(member["receipt_hint"], "R-101")
        self.assertEqual(member["last_action"]["previous_hint"], "R-102")
        self.assertEqual(self.call("audit", self.w, "--revision", 2)["batch"]["sha256"], rec["head"])

    def test_group_source_rejection_leaves_preexisting_state_intact(self):
        source = GROUP["groups"][0]
        invalid = [dict(source,amount="75.01"),dict(source,members=source["members"][:1]),
                   dict(source,members=source["members"] * 2),dict(source,amount=75),
                   dict(source,members=[dict(source["members"][0], received="2026-04-10"),source["members"][1]])]
        head = self.call("verify", self.w)["head"]
        for bad in invalid:
            self.book("intake", dict(GROUP, groups=[bad]), 1, good=False)
        forged = dict(source,type="stage-remittance-group",source="other",date="2026-04-09",input_sha256="0"*64)
        self.book("post", [forged], 1, good=False)
        self.assertEqual(self.call("verify", self.w)["head"], head)
        self.book("intake", GROUP, 1)
        self.book("intake", dict(ADVICE,source=GROUP["source"],lines=[dict(ADVICE["lines"][0],reference=source["reference"])]), 2, good=False)

    def test_legacy_separate_receipts_cannot_jointly_recommend_more_than_invoice_balance(self):
        when = "2026-04-09"
        docs = [dict(SCENARIO[0],id="I-small",date=when,due=when,amount="50")]
        rows = []
        for i, value in enumerate(("40", "35")):
            docs.append(dict(SCENARIO[3],id=f"cash-{i}",date=when,amount=value))
            rows.append(dict(ADVICE["lines"][0],id=f"line-{i}",reference=f"ref-{i}",received=when,
                             amount=value,invoices=["I-small"]))
        self.book("post", docs, 1)
        self.book("intake", dict(ADVICE,lines=rows), 2)
        for line in self.review()["lines"]:
            self.assertEqual((line["reason"],line["conflicting_invoices"],line["suggestion"]),
                             ("shared_capacity_requires_review",["I-small"],[]))
        # An operator can still decide which advice to defer or dismiss.
        event = dict(DECISIONS[2],line="line-0",action="dismiss")
        self.book("post", [event], 3)
        self.assertEqual(self.review()["lines"][1]["suggestion"], [{"invoice":"I-small","amount":"35"}])

    def test_round_two_single_advice_retains_its_original_head_and_restore(self):
        self.book("intake", ADVICE, 1)
        self.book("post", DECISIONS, 2)
        # Generated independently by merged round-two main ae115cb.
        pin = "23eaced279a2df4614cd3f380b90c43d413ce1c1354f69ae298258cb3ee9fadd"
        self.assertEqual(self.call("verify", self.w, "--expect-head", pin)["events"], 23)
        backup, restored = self.root / "single-backup", self.root / "single-restored"
        self.call("backup", self.w, backup, "--expect-head", pin)
        self.call("restore", backup, restored, "--expect-head", pin)
        self.assertEqual(self.review(), self.call("remittances", restored, "--as-of", "2026-04-11"))
        self.assertEqual(self.call("remittances", restored, "--groups", "--as-of", "2026-04-11")["groups"], [])
