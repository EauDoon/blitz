"""Exercise dated invoice terms using raw sources, independent extracts and disposable books."""
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", str(ROOT/"Blitz/setup/company.py"), "ar"]
FIX = ROOT / "Blitz/examples/company"
CUSTOMER = "Cedar Fixture"


def invoice(ident="I", customer=CUSTOMER, currency="USD"):
    return dict(type="invoice", id=ident, date="2024-02-01", due="2024-02-29",
                amount="120.000005", customer=customer, currency=currency)


def terms(ident="Z", **overrides):
    return dict(dict(schema_version=1, id=ident, date="2024-03-02", invoice="I", customer=CUSTOMER,
                     currency="USD", supersedes="I", previous_due="2024-02-29", new_due="2024-03-10",
                     source="Private fixture correspondence", reason="Synthetic approved revised terms"), **overrides)


class InvoiceTerms(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.w = self.root / "book"
        self.state = self.cli("init", self.w)

    def cli(self, *args, code=0):
        p = subprocess.run([*CLI, *map(str,args)], capture_output=True, text=True, timeout=30)
        self.assertEqual((p.returncode, p.stderr), (code, ""), p.stdout)
        return json.loads(p.stdout)

    def write(self, action, document, key, code=0, evidence="books", revision=None):
        if isinstance(document, Path):
            path = document
        else:
            path = self.root / "input.json"
            path.write_bytes(document if isinstance(document, bytes) else json.dumps(document).encode())
        rev = self.state["revision"] if revision is None else revision
        result = self.cli(action, self.w, path, "--revision", rev, "--request", key, "--actor", "operator",
                          "--evidence", evidence, code=code)
        if code:
            self.assertEqual(self.cli("verify", self.w)["head"], self.state["head"])
        else:
            self.state = result
        return result

    def history(self, cutoff, book=None, ident="I"):
        return self.cli("terms-history", book or self.w, "--invoice", ident, "--as-of", cutoff)

    def snapshot(self, name, cutoff, due, value):
        path = self.root / name
        path.write_text(json.dumps(dict(schema_version=1, source="Independent trial balance", as_of=cutoff,
                                        currency="USD", items=[dict(invoice="I", customer=CUSTOMER, due=due, open=value)],
                                        item_count=1, open_total=value)))
        return path

    def test_calendar_aging_statement_and_queue_match_without_financial_changes(self):
        self.write("post", [invoice(), invoice("other",customer="Other"), invoice("euro",currency="EUR")], "books")
        before = self.cli("report", self.w, "--as-of", "2024-03-02")
        raw = b"\xef\xbb\xbf" + json.dumps(terms(), ensure_ascii=False, indent=2).replace("\n","\r\n").encode()
        self.write("terms-intake", raw, "edit")
        h = self.history("2024-03-02")
        change, = h["amendments"]
        self.assertEqual((change["source_sha256"], change["open_at_change"]), (sha256(raw).hexdigest(),"120.000005"))
        event, = self.cli("audit", self.w, "--revision", 2)["batch"]["events"]
        self.assertEqual(event["source_json"].encode(),raw)
        self.write("post", [event], "injected", code=1)
        self.assertEqual(self.write("terms-intake",raw,"edit",revision=1)["result"], "replayed")
        self.write("terms-intake",raw+b" ","edit",revision=1,code=1)
        for when, due in (("2024-02-29","2024-02-29"), ("2024-03-01","2024-02-29"),
                          ("2024-03-02","2024-03-10"), ("2024-03-10","2024-03-10"), ("2024-03-11","2024-03-10")):
            days = (date.fromisoformat(when) - date.fromisoformat(due)).days
            rep = self.cli("report",self.w,"--as-of",when)
            row = next(r for r in rep["open_invoices"] if r["invoice"] == "I")
            self.assertEqual((row["due"],row["days_past_due"],row["bucket"]),
                             (due,max(days,0),"1_30" if days>0 else "due_today" if days==0 else "not_due"))
            queue = self.cli("queue",self.w,"--as-of",when)["items"]
            self.assertEqual(any(r["case"]=="I" and r["kind"]=="invoice" for r in queue),days>0)
        after = self.cli("report",self.w,"--as-of","2024-03-02")
        for ccy, row in before["by_currency"].items():
            self.assertEqual({k:v for k,v in row.items() if k!="overdue"},
                             {k:v for k,v in after["by_currency"][ccy].items() if k!="overdue"})
        self.assertEqual(after["by_currency"]["EUR"], before["by_currency"]["EUR"])
        st = self.cli("statement",self.w,"--as-of","2024-03-02","--customer",CUSTOMER)
        rows = [r for r in st["document_trail"] if r["id"] in ("I","Z")]
        self.assertEqual((rows[0]["due"],rows[1]["new_due"]),("2024-02-29","2024-03-10"))
        self.assertNotIn("Private fixture",json.dumps(st))
        self.assertNotIn("Other",json.dumps(st))

    def test_interval_snapshots_use_separate_due_dates_and_do_not_count_terms_as_money(self):
        self.write("post", [invoice()], "issue")
        self.write("terms-intake", terms(), "extend")
        self.write("terms-intake", terms("A",supersedes="Z",previous_due="2024-03-10",new_due="2024-03-12"),"amend")
        events = [dict(type="receipt",id="R",date="2024-03-03",kind="payment",customer=CUSTOMER,
                       currency="USD",amount="20.000003"),
                  dict(type="apply",id="allocation",date="2024-03-03",settlement="R",invoice="I",amount="20.000003")]
        self.write("post",events,"allocation")
        self.write("terms-intake",terms("B",date="2024-03-04",supersedes="A",previous_due="2024-03-12",
                                        new_due="2024-03-01"),"correct")
        open_file=self.snapshot("open.json","2024-03-01","2024-02-29","120.000005")
        close_file=self.snapshot("close.json","2024-03-04","2024-03-01","100.000002")
        def bridge(opening, closing, book=None, code=0):
            return self.cli("open-item-bridge",book or self.w,opening,closing,"--expect-head",self.state["head"],code=code)
        good=bridge(open_file,close_file)
        row,=good["invoices"]
        self.assertEqual((row["opening_due"],row["closing_due"],row["due"]),("2024-02-29","2024-03-01","2024-03-01"))
        self.assertEqual([change["id"] for change in row["terms_changes"]],["Z","A","B"])
        self.assertEqual([move["kind"] for move in row["activity"]],["cash_applied"])
        self.assertEqual(int(Decimal(good["books_net_change"])*1_000_000),100_000_002-120_000_005)
        boundary=self.snapshot("same.json","2024-03-02","2024-03-12","120.000005")
        self.assertEqual([x["id"] for x in bridge(boundary,close_file)["invoices"][0]["terms_changes"]],["B"])
        for tag, first, last in (("opening",self.snapshot("bad-o.json","2024-03-01","2024-03-01","120.000005"),close_file),
                                 ("closing",open_file,self.snapshot("bad-c.json","2024-03-04","2024-02-29","100.000002"))):
            endpoint=bridge(first,last,code=2)[tag]
            self.assertEqual((endpoint["extract_minus_books"],endpoint["differences"][0]["fields"]),("0",["due"]))
        b, restored = self.root/"copy",self.root/"fresh"
        self.cli("backup",self.w,b,"--expect-head",self.state["head"])
        self.cli("restore",b,restored,"--expect-head",self.state["head"])
        self.assertEqual(bridge(open_file,close_file,restored),good)
        for when in ("2024-02-29","2024-03-01","2024-03-02","2024-03-03","2024-03-04","2024-04-01"):
            self.assertEqual(self.history(when),self.history(when,restored))
        trail=self.cli("statement",self.w,"--as-of","2024-03-04","--customer",CUSTOMER)["document_trail"]
        self.assertEqual([r["id"] for r in trail if r["kind"]=="terms_amendment"],["Z","A","B"])

    def test_identity_prior_frozen_and_settled_rejections_preserve_head(self):
        self.write("post",[invoice(),invoice("other",customer="Other")],"issue")
        for i, source in enumerate((terms(customer="Other"),terms(currency="EUR"),terms(invoice="other"),
                                    terms(supersedes="other"),terms(previous_due="2024-02-28"),
                                    terms(new_due="2024-01-31"),terms(new_due="2024-02-29"),
                                    terms(new_due="2024-02-30"),terms(unknown=True),terms(schema_version=True),
                                    terms(id="I"),b'{"schema_version":1,"schema_version":1}')):
            self.write("terms-intake",source,f"bad-{i}",code=1)
        self.write("terms-intake",terms(),"first")
        self.write("terms-intake",terms("A",supersedes="Z",previous_due="2024-03-10",new_due="2024-02-29"),"restore-due")
        self.write("terms-intake",terms("stale"),"stale-original",code=1)
        events = [dict(type="receipt",id="C",kind="credit_note",date="2024-03-03",customer=CUSTOMER,
                       currency="USD",amount="120.000005"),
                  dict(type="apply",id="used",date="2024-03-03",invoice="I",settlement="C",amount="120.000005")]
        self.write("post",events,"fully-settle")
        source = terms("third",date="2024-03-03",supersedes="A")
        self.write("terms-intake",source,"settled",code=1)
        self.write("post",[dict(type="reverse",date="2024-03-04",application="used",reason="Fixture reference")],"reopen")
        self.write("terms-intake",dict(source,date="2024-03-04"),"reopened")
        controls={"USD":{"open":"240.000010","unapplied_cash":"0","unapplied_credit":"120.000005"}}
        self.write("post",[dict(type="close",id="close",date="2024-03-04",controls=controls)],"freeze")
        last=terms("fourth",date="2024-03-04",supersedes="third",previous_due="2024-03-10",new_due="2024-03-11")
        self.write("terms-intake",last,"frozen",code=1)
        self.write("terms-intake",dict(last,date="2024-03-05"),"later")
        self.assertEqual(self.history("2024-03-03")["current_terms"],"A")

    def test_existing_exception_history_and_head_remain_compatible(self):
        name="Hawthorn Fixture"
        self.write("post",FIX/"invoice-vintages.json","sample")
        self.write("credit-intake",FIX/"account-ceiling.json","terms")
        fill=dict(type="invoice",id="AT-CAP",date="2024-03-10",due="2024-03-20",customer=name,currency="USD",amount="15")
        self.write("post",[fill],"fill")
        self.write("exception-intake",FIX/"invoice-exception.json","grant-17",evidence="local-register")
        issued=dict(fill,id="TRAINING-17",date="2024-03-13",due="2024-04-13",amount="3.000001",credit_exception="EX-BOARD-17")
        self.write("post",[issued],"issue-17",evidence="synthetic-invoice")
        self.assertEqual(self.state["head"],"af4c02e8a5cdd190f7ed9a078ee9438ac2e8104663447a1110d36d244717f65b")
        before=self.cli("exception-register",self.w,"--as-of","2024-04-15")
        self.write("terms-intake",FIX/"invoice-terms.json","change-17")
        self.assertEqual(self.cli("exception-register",self.w,"--as-of","2024-04-15"),before)
        self.assertEqual(self.history("2024-04-15",ident="TRAINING-17")["current_due"],"2024-04-30")


    def test_competing_amendments_preserve_one_chain_and_independent_promised_deadline(self):
        case = dict(type="promise", id="P", date="2024-02-02", invoice="I", owner="Reviewer",
                    due="2024-03-01", amount="2.500001")
        self.write("post", [invoice(), case], "book-and-promise")
        rev = self.state["revision"]
        writers = []
        for ident, deadline in (("RACE-A", "2024-03-07"), ("RACE-B", "2024-03-09")):
            doc = terms(ident, new_due=deadline)
            src = self.root / (ident + ".json")
            src.write_text(json.dumps(doc))
            args = [*CLI, "terms-intake", str(self.w), str(src), "--revision", str(rev), "--request", ident,
                    "--actor", "operator", "--evidence", "books"]
            writers.append((src, ident, subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)))
        outcomes = {}
        for src, ident, process in writers:
            stdout, stderr = process.communicate(timeout=30)
            self.assertEqual(stderr, "")
            outcomes[process.returncode] = (src, ident, json.loads(stdout))
        self.assertEqual(set(outcomes), {0, 1})
        winner_file, winner, self.state = outcomes[0]
        loser_file, loser, _ = outcomes[1]
        self.write("terms-intake", loser_file, loser, code=1)
        self.assertEqual(self.write("terms-intake", winner_file, winner, revision=rev)["result"], "replayed")
        h = self.history("2024-03-02")
        self.assertEqual([row["id"] for row in h["amendments"]], [winner])
        promise, = self.cli("queue", self.w, "--as-of", "2024-03-02")["items"]
        self.assertEqual((promise["case"], promise["due"], promise["status"]), ("P", "2024-03-01", "unconfirmed_past_due"))


class CalendarOracle(unittest.TestCase):
    def test_historical_aging_and_endpoint_dates_agree_with_calendar_and_micro_unit_oracles(self):
        sys.path.insert(0,str(ROOT/"Blitz/setup"))
        self.addCleanup(sys.path.remove,str(ROOT/"Blitz/setup"))
        from ar_events import apply,empty
        from ar_terms import intake_event
        from ar_bridge import interval
        from ar_views import report
        rng=random.Random(130376)
        origin=date(2024,2,27)
        for sample in range(48):
            state=empty()
            issued=origin.isoformat()
            face=rng.randrange(1,10_000_000)
            initial=(origin+timedelta(days=rng.randrange(0,8))).isoformat()
            due_date=initial
            prev="I"
            timeline={}
            apply(state,dict(invoice(),date=issued,due=initial,amount=f"{face//1_000_000}.{face%1_000_000:06d}"))
            for offset in range(8):
                when=(origin+timedelta(days=offset)).isoformat()
                for attempt in range(rng.randrange(3)):
                    candidate=(origin+timedelta(days=rng.randrange(15))).isoformat()
                    if candidate==due_date:
                        continue
                    ident=f"C-{offset}-{attempt}"
                    source=terms(ident,date=when,previous_due=due_date,new_due=candidate,supersedes=prev)
                    apply(state,intake_event(json.dumps(source).encode()))
                    due_date,prev=candidate,ident
                timeline[when]=due_date
                row,=report(state,when)["open_invoices"]
                delta=(date.fromisoformat(when)-date.fromisoformat(due_date)).days
                self.assertEqual((row["days_past_due"],int(row["open"]*1_000_000)),(max(delta,0),face))
            for when,expected in timeline.items():
                book,totals=interval(state,when,"USD")
                self.assertEqual((book["I"]["opening_due"],book["I"]["closing_due"]),(expected,due_date))
                self.assertEqual(sum(totals.values()),0)
