"""Public CLI acceptance for independent statement reconciliation and historical correction."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "ar"]
FIX = ROOT / "Blitz/examples/company"
SOURCE = (FIX / "clearing-statement.csv").read_bytes()
DECISIONS = json.loads((FIX / "clearing-decisions.json").read_bytes())
HEADER = b"type,date,reference,currency,credit,debit,balance\n"


def raw(*rows):
    return HEADER + ("\n".join(rows) + "\n").encode()


def empty_period(first, last, balance, account="Practice"):
    return raw(f"opening,{first},{account},USD,,,{balance}", f"closing,{last},{account},USD,,,{balance}")


def decision(ref, receipt):
    return {"action": "match", "reference": ref, "receipt": receipt, "reason": "Compared synthetic deposit stub",
            "evidence": "test evidence sheet"}


class BankReviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.w = self.root / "workspace"
        self.call("init", self.w)

    def call(self, *args, code=0):
        p = subprocess.run(CLI + list(map(str, args)), capture_output=True, text=True, timeout=12)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        self.assertEqual(p.stderr, "")
        return json.loads(p.stdout)

    def write(self, data, choices=()):
        source = self.root / "statement.csv"
        source.write_bytes(data)
        decisions = self.root / "decisions.json"
        decisions.write_bytes((json.dumps({"schema_version": 1, "statement_sha256": hashlib.sha256(data).hexdigest(),
                                          "decisions": choices}) + "\n").encode())
        return source, decisions

    def post(self, events, rev, code=0):
        path = self.root / "events.json"
        path.write_text(json.dumps(events))
        return self.call("post", self.w, path, "--revision", rev, "--request", f"post-{rev}", "--actor", "operator",
                         "--evidence", "synthetic books", code=code)

    def record(self, source, decisions, ident, date, rev, *extra, code=0):
        return self.call("bank-record", self.w, source, "--decisions", decisions, "--id", ident, "--reviewed-on", date,
                         "--revision", rev, "--request", f"record-{ident}", "--actor", "operator",
                         "--evidence", "test evidence", *extra, code=code)

    def preview(self, source, decisions=None, code=0):
        extras = ["--decisions", decisions] if decisions else []
        return self.call("bank-preview", self.w, source, *extras, code=code)

    def history(self, date, ident=None):
        extras = ["--id", ident] if ident else []
        return self.call("bank-history", self.w, "--as-of", date, *extras)["reviews"]

    def test_raw_practice_sources_conserve_and_restore_after_byte_corrected_supersession(self):
        self.post(json.loads((FIX / "ar-operations.json").read_bytes()), 0)
        source = FIX / "clearing-statement.csv"
        choices = FIX / "clearing-decisions.json"
        before = self.call("verify", self.w)["head"]
        initial = self.preview(source, code=2)
        self.assertEqual((initial["controls"]["unmatched_booked_cash"], initial["controls"]["unresolved_debits"]),
                         ("75", "2"))
        result = self.preview(source, choices)
        self.assertEqual(before, self.call("verify", self.w)["head"])
        self.assertEqual(result["controls"], {"booked_cash":"75","statement_credits":"80","statement_debits":"2",
            "matched":"75","shared_reference_matched":"60","operator_attributed":"15","explained_non_ar_credits":"5",
            "explained_non_ar_debits":"2","unresolved_credits":"0","unresolved_debits":"0","unmatched_booked_cash":"0"})
        self.assertEqual((result["opening"], result["closing"]), ("100", "178"))
        receipt = self.record(source, choices, "bank-one", "2026-04-09", 1)
        self.assertEqual(self.record(source, choices, "bank-one", "2026-04-09", 1)["result"], "replayed")
        corrected = SOURCE.replace(b"Fixture Service Fee", b"Corrected Fee")
        amended = [dict(d, reference="Corrected Fee") if d["reference"] == "Fixture Service Fee" else d
                   for d in DECISIONS["decisions"]]
        changed, mapped = self.write(corrected, amended)
        self.assertIn("different statement bytes", str(self.preview(changed, choices, code=1)))
        self.record(changed, mapped, "bank-two", "2026-04-10", 2, code=1)
        self.assertEqual(self.call("verify", self.w)["head"], receipt["head"])
        accepted = self.record(changed, mapped, "bank-two", "2026-04-10", 2, "--supersedes", "bank-one",
                               "--reason", "Reissued synthetic fee reference")
        original = self.history("2026-04-10","bank-one")[0]
        self.assertEqual([r["status"] for r in original["movements"]],
                         ["shared_reference","non_ar_credit","operator_attribution","non_ar_debit"])
        self.assertEqual(original["movements"][2]["decision"]["evidence"], "fixture-evidence.txt / Stub Five")
        self.assertEqual(self.history("2026-04-08"), [])
        self.assertEqual(self.history("2026-04-09")[0]["status"], "current")
        history = self.history("2026-04-10")
        self.assertEqual([row["status"] for row in history], ["superseded","current"])
        self.assertEqual(history[0]["source_sha256"], hashlib.sha256(SOURCE).hexdigest())
        self.assertEqual(history[1]["source_sha256"], hashlib.sha256(corrected).hexdigest())
        backup, restored = self.root / "bak", self.root / "restored"
        self.call("backup",self.w,backup,"--expect-head",accepted["head"])
        self.call("restore",backup,restored,"--expect-head",accepted["head"])
        self.assertEqual(self.call("bank-history",restored,"--as-of","2026-04-10")["reviews"],history)
        audit = self.call("audit",restored,"--revision",3)["batch"]["events"][0]
        self.assertEqual(audit["statement_csv"].encode(), corrected)
        self.assertEqual(audit["decision_json"].encode(), mapped.read_bytes())

    def test_equal_final_balance_does_not_replace_an_independently_identified_booked_receipt(self):
        self.post([self.payment("A","2026-02-01"),self.payment("B","2026-02-02")], 0)
        substituted = raw("opening,2026-02-01,Practice,USD,,,5","entry,2026-02-01,A,USD,40,,45",
                          "entry,2026-02-03,Different Deposit,USD,40,,85","closing,2026-02-03,Practice,USD,,,85")
        source, choices = self.write(substituted, [decision("A","A")])
        pending = self.preview(source,choices,2)
        self.assertEqual(pending["closing"],"85")
        self.assertEqual(pending["controls"]["unresolved_credits"],"40")
        self.assertEqual(pending["unmatched_booked"],[{"date":"2026-02-02","receipt":"B","amount":"40"}])
        head = self.call("verify",self.w)["head"]
        self.record(source,choices,"unsupported","2026-02-04",1,code=1)
        source, choices = self.write(substituted,[decision("A","A"),decision("Different Deposit","B")])
        self.assertIn("original date",str(self.record(source,choices,"false-link","2026-02-04",1,code=1)))
        self.assertEqual(self.call("verify",self.w)["head"],head)

    @staticmethod
    def payment(ident, date):
        return {"type":"receipt","id":ident,"customer":"Fiction","currency":"USD","kind":"payment",
                "date":date,"amount":"40"}

    def test_partial_decisions_reserve_receipts_before_suggesting_candidates(self):
        self.post([self.payment("P","2026-01-01")],0)
        source, choice = self.write(raw("opening,2026-01-01,Practice,USD,,,1","entry,2026-01-01,X,USD,40,,41",
                                    "entry,2026-01-01,Y,USD,40,,81","closing,2026-01-01,Practice,USD,,,81"),
                                    [decision("Y","P")])
        result = self.preview(source,choice,2)
        self.assertEqual(result["movements"][0]["candidate_receipts"],[])
        self.assertEqual(result["movements"][1]["status"],"operator_attribution")
        wrong = [decision("X","P"),decision("Y","P")]
        source, choice = self.write(source.read_bytes(),wrong)
        self.assertIn("reused",str(self.preview(source,choice,1)))

    def test_fs_replay_stale_same_day_bookings_do_not_invent_reconciliation(self):
        source, choice = self.write(empty_period("2026-03-01","2026-03-01","10"))
        self.record(source,choice,"empty","2026-03-01",0)
        self.post([self.payment("late","2026-03-01")],1)
        stale = self.history("2026-03-01","empty")[0]
        self.assertEqual((stale["status"],stale["additional_booked_receipts"]),("stale",["late"]))
        self.assertEqual(self.preview(source,choice,2)["controls"]["unmatched_booked_cash"],"40")

    def test_neighbor_continuity_and_reasoned_withdrawal_repair(self):
        a, d = self.write(empty_period("2026-01-01","2026-01-01","5"))
        self.record(a,d,"first","2026-01-02",0)
        b, d = self.write(empty_period("2026-01-02","2026-01-02","99"))
        bad = self.preview(b,d,2)
        self.assertEqual(bad["continuity"]["neighbors"][0]["relation"],"preceding")
        self.assertIn("carry-forward",str(self.record(b,d,"bad","2026-01-02",1,code=1)))
        b, d = self.write(empty_period("2026-01-02","2026-01-02","5"))
        self.record(b,d,"next","2026-01-03",1)
        a, d = self.write(empty_period("2026-01-01","2026-01-01","8"))
        self.assertEqual(self.preview(a,d,2)["continuity"]["neighbors"][0]["relation"],"following")
        self.record(a,d,"fixed","2026-01-04",2,"--supersedes","first","--reason","Corrected opening",code=1)
        self.post([{"type":"withdraw-bank-review","date":"2026-01-04","review":"next","reason":"Repair carry-forward"}],2)
        self.record(a,d,"fixed","2026-01-04",3,"--supersedes","first","--reason","Corrected opening")
        b, d = self.write(empty_period("2026-01-02","2026-01-02","8"))
        self.record(b,d,"next-fixed","2026-01-05",4,"--supersedes","next","--reason","Corrected continuation")
        self.assertEqual(self.history("2026-01-04","next")[0]["status"],"withdrawn")
        self.assertEqual(self.history("2026-01-05","next")[0]["status"],"superseded")

    def test_invalid_scopes_and_contradictory_decisions_leave_no_record(self):
        self.post([self.payment("P","2026-01-01")],0)
        source, decision_file = self.write(raw("opening,2026-01-01,Practice,USD,,,0",
            "entry,2026-01-01,P,USD,40,,40","closing,2026-01-01,Practice,USD,,,40"),[decision("P","P")])
        self.record(source,decision_file,"r","2026-01-02",1)
        head = self.call("verify",self.w)["head"]
        for data in [empty_period("2026-01-03","2026-01-03","40","Other"),
                     empty_period("2026-01-01","2026-01-02","40")]:
            source, choices = self.write(data)
            self.assertTrue(self.preview(source,choices,2)["continuity"]["issues"])
            self.record(source,choices,"invalid","2026-01-03",2,code=1)
        chargeback = raw("opening,2026-01-02,Practice,USD,,,40","entry,2026-01-02,P,USD,,40,0",
                         "closing,2026-01-02,Practice,USD,,,0")
        source, choices = self.write(chargeback,[{"reference":"P","action":"non_ar_debit","reason":"fixture",
                                                "evidence":"fixture"}])
        self.assertIn("known receipt",str(self.preview(source,choices,1)))
        forged={"type":"record-bank-review","id":"forged","date":"2026-01-02","statement_csv":"fake"}
        self.assertIn("use bank-record",str(self.post([forged],2,code=1)))
        self.assertEqual(self.call("verify",self.w)["head"],head)

    def payout_files(self, source=None, register=None, decisions=None):
        src = self.root / "fixture-statement.csv"
        csv = self.root / "fixture-register.csv"
        mapping = self.root / "fixture-decisions.json"
        src.write_bytes(source if source is not None else (FIX / "payout-statement.csv").read_bytes())
        csv.write_bytes(register if register is not None else (FIX / "processor-payouts.csv").read_bytes())
        controls = json.loads((FIX / "payout-decisions.json").read_bytes())
        controls.update(statement_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                        payouts_sha256=hashlib.sha256(csv.read_bytes()).hexdigest())
        if decisions is not None:
            controls["decisions"] = decisions
        mapping.write_text(json.dumps(controls))
        return src, csv, mapping

    def test_payout_keeps_three_source_hashes_and_old_fee_attribution_after_reissue_and_restore(self):
        self.post(json.loads((FIX / "ar-operations.json").read_bytes()), 0)
        source = FIX / "payout-statement.csv"
        register = FIX / "processor-payouts.csv"
        choices = FIX / "payout-decisions.json"
        head = self.call("verify", self.w)["head"]
        prior = self.preview(source, code=2)
        self.assertEqual(prior["controls"]["unmatched_booked_cash"], "75")
        open_review = self.call("bank-preview",self.w,source,"--payouts",register,code=2)
        self.assertEqual(open_review["unconfirmed_payouts"][0]["net"],"72.75")
        full = self.call("bank-preview",self.w,source,"--payouts",register,"--decisions",choices)
        c = full["controls"]
        self.assertEqual((c["matched"], c["processor_gross"], c["processor_fees"], c["matched_bank_credits"]),
                         ("75","75","2.25","72.75"))
        self.assertEqual(full["unmatched_booked"], [])
        self.assertEqual(self.call("verify",self.w)["head"],head)
        first = self.record(source,choices,"P1","2026-04-09",1,"--payouts",register)
        replay = self.record(source,choices,"P1","2026-04-09",1,"--payouts",register)
        self.assertEqual((replay["result"],replay["head"]),("replayed",first["head"]))
        # Reissued fees differ by constituent; aggregate bank net is unchanged.
        changed = register.read_bytes().replace(b"1.80",b"1.70").replace(b"0.45",b"0.55")
        s2, p2, d2 = self.payout_files(register=changed)
        self.assertIn("different payout register",str(self.call("bank-preview",self.w,s2,"--payouts",p2,
                                                               "--decisions",choices,code=1)))
        new = self.record(s2,d2,"P2","2026-04-10",2,"--payouts",p2,"--supersedes","P1","--reason","Reissued breakdown")
        self.assertEqual(self.history("2026-04-09","P1")[0]["status"],"current")
        self.assertEqual(self.history("2026-04-10","P1")[0]["status"],"superseded")
        bak, out = self.root / "backup", self.root / "reopened"
        self.call("backup",self.w,bak,"--expect-head",new["head"])
        self.call("restore",bak,out,"--expect-head",new["head"])
        saved = self.call("bank-history",out,"--as-of","2026-04-10","--id","P2")["reviews"][0]
        self.assertEqual((saved["status"],saved["additional_booked_receipts"]),("current",[]))
        self.assertEqual(saved["payouts_sha256"],hashlib.sha256(changed).hexdigest())
        audit = self.call("audit",out,"--revision",3)["batch"]["events"][0]
        self.assertEqual((audit["payout_csv"].encode(),audit["statement_csv"].encode(),audit["decision_json"].encode()),
                         (changed,s2.read_bytes(),d2.read_bytes()))

    def test_falsifiers_reject_net_preserving_wrong_id_and_changed_fee_without_moving_head(self):
        self.post(json.loads((FIX / "ar-operations.json").read_bytes()),0)
        head = self.call("verify",self.w)["head"]
        original = (FIX/"processor-payouts.csv").read_bytes()
        for altered in (original.replace(b"R-102",b"Different-ID"),original.replace(b"0.45",b"0.46"),
                        original.replace(b",2026-04-01,60",b",2026-04-02,60"),
                        original.replace(b",2026-04-01,60",b",2026-03-31,60"),
                        original.replace(b",USD,",b",EUR,")):
            with self.subTest(register=altered):
                source,register,choices = self.payout_files(register=altered)
                preview = self.call("bank-preview",self.w,source,"--payouts",register,code=2)
                self.assertTrue(preview["unconfirmed_payouts"][0]["issues"])
                self.record(source,choices,"invalid","2026-04-09",1,"--payouts",register,code=1)
        self.assertEqual(self.call("verify",self.w)["head"],head)

    def test_processor_evidence_cannot_be_bypassed_or_attached_to_unrelated_cash(self):
        self.post(json.loads((FIX / "ar-operations.json").read_bytes()),0)
        data = json.loads((FIX/"payout-decisions.json").read_bytes())
        decision_row = data["decisions"][0]
        for row in (dict(decision_row,payout="Other Batch"),
                    {"reference":decision_row["reference"],"action":"non_ar_credit","reason":"Example","evidence":"fixture"},
                    decision(decision_row["reference"],"R-102")):
            source,register,choices = self.payout_files(decisions=[row])
            self.call("bank-preview",self.w,source,"--payouts",register,"--decisions",choices,code=1)
        unused = (FIX/"processor-payouts.csv").read_bytes().replace(b"Processor Deposit April Seven",b"Unrelated Deposit")
        source,register,choices = self.payout_files(register=unused,decisions=[])
        preview = self.call("bank-preview",self.w,source,"--payouts",register,"--decisions",choices,code=2)
        self.assertIn("missing original bank reference",preview["unconfirmed_payouts"][0]["issues"])
        self.record(source,choices,"orphan","2026-04-09",1,"--payouts",register,code=1)

    def test_direct_and_payout_receipts_cross_foot_separately_and_cannot_share_identity(self):
        events = json.loads((FIX/"ar-operations.json").read_bytes())
        self.post(events + [self.payment("R3","2026-04-08")],0)
        source_bytes = (FIX/"payout-statement.csv").read_bytes().replace(
            b"closing,2026-04-08,Fixture Collections,USD,,,172.75",
            b"entry,2026-04-08,R3,USD,40,,212.75\nclosing,2026-04-08,Fixture Collections,USD,,,212.75")
        decisions = json.loads((FIX/"payout-decisions.json").read_bytes())["decisions"]
        s,r,d = self.payout_files(source=source_bytes,decisions=decisions+[decision("R3","R3")])
        c = self.call("bank-preview",self.w,s,"--payouts",r,"--decisions",d)["controls"]
        self.assertEqual((c["booked_cash"], c["shared_reference_matched"], c["processor_gross"],
                          c["operator_attributed"], c["matched_bank_credits"]),("115","40","75","0","112.75"))
        s,r,d = self.payout_files(source=source_bytes,decisions=decisions+[decision("R3","R-101")])
        self.assertIn("both a direct decision and a payout",str(self.call("bank-preview",self.w,s,"--payouts",r,
                                                                         "--decisions",d,code=1)))
