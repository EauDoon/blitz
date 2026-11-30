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
