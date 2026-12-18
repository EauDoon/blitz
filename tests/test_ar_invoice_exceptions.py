"""Drive one-invoice approvals through normal posting, history, retries and restore."""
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
FIX = ROOT / "Blitz/examples/company"
CLI = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "ar"]
ACCOUNT = "Hawthorn Fixture"
DATE = "2024-03-11"


def invoice(ident, value, when=DATE, **extra):
    return dict(dict(type="invoice", id=ident, date=when, due=when, customer=ACCOUNT, currency="USD", amount=value), **extra)


def grant(ident="EX", target="I", **updates):
    return dict(dict(schema_version=1, id=ident, date=DATE, customer=ACCOUNT, currency="USD",
                     policy="HAW-USD-1", invoice=target, amount="3.000001", max_open="78.000001",
                     expires="2024-03-13", source="Fixture sheet", reason="One invoice", action="authorize"), **updates)


def revoke(ident="REV", target="EX", when=DATE):
    return dict(schema_version=1, id=ident, date=when, authorization=target, action="revoke",
                source="Fixture correction", reason="Withdraw unused approval")


class InvoiceExceptions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.book = self.root / "book"
        self.head = self.cli("init", self.book)
        self.write("post", FIX / "invoice-vintages.json", "sample")
        self.write("credit-intake", FIX / "account-ceiling.json", "terms")
        self.write("post", [invoice("AT-CAP", "15", when="2024-03-10", due="2024-03-20")], "fill")
        # Byte-identical Loop 10 journal and unchanged normal invoice accounting.
        self.assertEqual(self.head["head"], "2a707bdb640dc4742e606edb7cc6e659a46d106dbac2fdadc34bf2bdcbc4e190")

    def cli(self, *args, code=0):
        p = subprocess.run([*CLI, *map(str, args)], capture_output=True, text=True, timeout=30)
        self.assertEqual((p.returncode, p.stderr), (code, ""), p.stdout)
        return json.loads(p.stdout)

    def write(self, command, doc, key, code=0, revision=None):
        if isinstance(doc, Path):
            path = doc
        else:
            path = self.root / "supplied.json"
            path.write_bytes(doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        revision = self.head["revision"] if revision is None else revision
        result = self.cli(command, self.book, path, "--revision", revision, "--request", key,
                          "--actor", "operator", "--evidence", "books", code=code)
        if code:
            self.assertEqual(self.cli("verify", self.book)["head"], self.head["head"])
        else:
            self.head = result
        return result

    def view(self, when=DATE, book=None, customer=ACCOUNT):
        return self.cli("exception-register", book or self.book, "--as-of", when, "--customer", customer)["authorizations"]

    def test_register_identifies_conflicts_even_when_each_grant_fits(self):
        self.write("exception-intake", grant("C", "third", max_open="95"), "generous")
        self.write("exception-intake", grant("B", "second", max_open="81.000001"), "second")
        self.write("exception-intake", grant("A", "first"), "first")

        def review(when=DATE, customer=ACCOUNT):
            return self.cli("exception-register", self.book, "--as-of", when, "--customer", customer)

        self.assertTrue(all(row["posting_check"] == "within_exception" for row in self.view()))
        self.assertEqual(review()["combined_conflicts"], [{
            "customer": ACCOUNT, "currency": "USD", "authorizations": ["A", "B"],
            "resulting_open": "81.000002", "maximum": "81.000001", "shortfall": "0.000001"}])
        self.assertEqual(review(customer="Other Fixture")["combined_conflicts"], [])
        self.assertEqual(review(when="2024-03-14")["combined_conflicts"], [])
        self.assertEqual(self.cli("verify", self.book)["head"], self.head["head"])
        self.write("exception-intake", revoke(target="B"), "withdraw")
        self.assertEqual(review()["combined_conflicts"], [])
        self.write("exception-intake", grant("D", "fourth", max_open="81.000002"), "exact")
        self.assertEqual(review()["combined_conflicts"], [])

    def test_exact_identity_atomic_batch_last_day_and_clean_restore(self):
        path = FIX / "invoice-exception.json"
        source = b"\xef\xbb\xbf" + path.read_bytes().replace(b"\n", b"\r\n")
        self.write("exception-intake", source, "authorize")
        self.assertEqual(self.view("2024-03-10"), [])
        self.assertEqual(self.view(customer="Other Fixture"), [])
        g, = self.view()
        self.assertEqual((g["status"], g["posting_check"], g["open"]), ("authorized", "within_exception", "75"))
        self.assertEqual(g["source_sha256"], sha256(source).hexdigest())
        event, = self.cli("audit", self.book, "--revision", 4)["batch"]["events"]
        self.assertEqual(event["source_json"].encode(), source)
        self.write("post", [event], "direct-grant", code=1)
        ext = invoice("TRAINING-17", "3.000001", when="2024-03-13", credit_exception="EX-BOARD-17")
        plain = {k:v for k,v in ext.items() if k != "credit_exception"}
        for index, denied in enumerate((plain, dict(ext, id="sibling"), dict(ext, currency="EUR"),
                                        dict(ext, customer="Linden Fixture"), dict(ext, amount="3"),
                                        dict(ext, credit_exception=None))):
            self.write("post", [denied], f"refuse-{index}", code=1)
        self.write("post", [ext, invoice("NO-ROOM", "0.000001", when=ext["date"])], "split", code=1)
        self.assertEqual(self.view(), [g])
        self.write("post", [ext], "issue")
        used, = self.view(ext["date"])
        self.assertEqual(used["status"], "used")
        self.assertEqual(int(Decimal(used["used"]["resulting_open"]) * 1_000_000), 60_000_000 + 15_000_000 + 3_000_001)
        terms, = self.cli("credit-register", self.book, "--as-of", ext["date"])["accounts"]
        self.assertEqual((terms["limit"], terms["over_limit"]), ("75", "3.000001"))
        self.assertEqual(self.write("post", [ext], "issue", revision=4)["result"], "replayed")
        self.write("post", [ext], "reuse", code=1)
        self.write("exception-intake", source + b" ", "authorize", code=1)
        self.write("exception-intake", revoke(target="EX-BOARD-17", when=ext["date"]), "late-revoke", code=1)
        b, restored = self.root / "backup", self.root / "restored"
        self.cli("backup", self.book, b, "--expect-head", self.head["head"])
        self.cli("restore", b, restored, "--expect-head", self.head["head"])
        for when in ("2024-03-10", DATE, ext["date"], "2024-03-15"):
            self.assertEqual(self.view(when, restored), self.view(when))
        self.assertEqual(self.cli("audit", restored, "--revision", 4)["batch"]["events"], [event])

    def test_revoked_expired_and_replaced_policy_cannot_be_used(self):
        self.write("exception-intake", grant(), "a")
        self.write("exception-intake", grant("overlap"), "duplicate-target", code=1)
        self.write("exception-intake", revoke(), "revoke")
        self.write("post", [invoice("I", "3.000001", credit_exception="EX")], "denied", code=1)
        orig, = self.view()
        self.assertEqual((orig["status"], orig["revocation"]["id"]), ("revoked", "REV"))
        self.write("exception-intake", grant("replacement", expires=DATE), "replace")
        after = "2024-03-12"
        self.assertEqual(self.view(after)[1]["status"], "expired")
        self.write("post", [invoice("I", "3.000001", when=after, credit_exception="replacement")], "expired", code=1)
        self.write("exception-intake", grant("next", date=after), "again")
        policy = json.loads((FIX / "account-ceiling.json").read_bytes())
        self.write("credit-intake", dict(policy, id="SAME-AMOUNT-NEW-ID", date=after, supersedes=policy["id"]), "amend")
        self.assertEqual(self.view(after)[-1]["status"], "policy_changed")
        self.write("post", [invoice("I", "3.000001", when=after, credit_exception="next")], "stale", code=1)
        self.write("exception-intake", grant("bad", target="other", date=after), "old-policy", code=1)
        self.write("exception-intake", grant("new", date=after, policy="SAME-AMOUNT-NEW-ID"), "latest")
        self.write("post", [invoice("I", "3.000001", when=after, credit_exception="new")], "usable")
        self.assertEqual([r["status"] for r in self.view(after)], ["revoked", "expired", "policy_changed", "used"])

    def test_outstanding_exposure_and_ordinary_issuance_after_payment(self):
        self.write("exception-intake", grant("A","I-A"), "a")
        self.write("exception-intake", grant("B","I-B"), "b")
        self.write("post", [invoice("I-A","3.000001",credit_exception="A")], "first")
        self.assertEqual(self.view()[1]["posting_check"], "above_exception_maximum")
        self.write("post", [invoice("I-B","3.000001",credit_exception="B")], "stack", code=1)
        self.write("post", [dict(type="apply", id="cash-offset", date=DATE, settlement="CASH-A",
                                 invoice="FEB-A", amount="8.000003")], "apply")
        self.assertEqual(self.view()[1]["posting_check"], "ordinary_ceiling_sufficient")
        self.write("post", [invoice("I-B","3.000001",credit_exception="B")], "unnecessary", code=1)
        self.write("post", [invoice("I-B","3.000001")], "ordinary")
        self.assertEqual((self.view()[1]["status"], self.view()[1]["used"]), ("target_id_used", None))

    def test_source_boundaries_and_conflicting_scope(self):
        for i, bad in enumerate((grant(expires="2024-03-10"), grant(max_open="75"), grant(amount="0"),
                                 grant(currency="EUR"), grant(target="AT-CAP"), grant(target="EX"),
                                 grant(id=["bad"]), grant(added="unknown"), b'{"schema_version":1,"schema_version":1}',
                                 grant(max_open="1e9"), revoke(target="unseen"))):
            self.write("exception-intake", bad, f"bad-{i}", code=1)
        self.assertEqual(self.view(), [])

    def test_competing_explicit_approvals_only_one_can_fill_shared_room(self):
        self.write("exception-intake", grant("A","I-A"), "a")
        self.write("exception-intake", grant("B","I-B"), "b")
        revision = self.head["revision"]
        writers = []
        for key in ("A", "B"):
            src = self.root / (key + ".json")
            src.write_text(json.dumps([invoice("I-" + key, "3.000001", credit_exception=key)]))
            args = [*CLI, "post", str(self.book), str(src), "--revision", str(revision), "--request", "post-" + key,
                    "--actor","operator","--evidence","books"]
            writers.append((key, src, subprocess.Popen(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)))
        outcomes = {}
        for key, src, proc in writers:
            stdout, stderr = proc.communicate(timeout=30)
            self.assertEqual(stderr, "")
            outcomes[proc.returncode] = (key, src, json.loads(stdout))
        self.assertEqual(set(outcomes), {0, 1})
        winner, wsrc, self.head = outcomes[0]
        loser, lsrc, _ = outcomes[1]
        self.write("post", lsrc, "post-" + loser, code=1)
        self.assertEqual(self.write("post", wsrc, "post-" + winner, revision=revision)["result"], "replayed")
        rows = {row["id"]: row for row in self.view()}
        self.assertEqual((rows[winner]["status"], rows[loser]["posting_check"]), ("used", "above_exception_maximum"))

    def test_freeze_keeps_source_and_invoice_out_of_closed_period(self):
        policy = json.loads((FIX / "account-ceiling.json").read_bytes())
        controls = {"USD":{"open":"145","unapplied_cash":"110","unapplied_credit":"30"},
                    "EUR":{"open":"0","unapplied_cash":"0","unapplied_credit":"0"}}
        self.write("exception-intake", grant(), "grant")
        self.write("post", [dict(type="close",date=DATE,id="MARCH",controls=controls)], "close")
        self.write("exception-intake", revoke(), "backdate", code=1)
        self.write("post", [invoice("I", "3.000001", credit_exception="EX")], "backdated-issue", code=1)
        self.write("credit-intake", dict(policy, id="release", action="release", limit=None, date="2024-03-12",
                                        supersedes=policy["id"]), "release")
        self.assertEqual(self.view("2024-03-12")[0]["status"], "policy_changed")
        self.write("post", [invoice("I", "3.000001", when="2024-03-12", credit_exception="EX")], "on-release", code=1)
        self.write("post", [invoice("I", "3.000001", when="2024-03-12")], "ordinary")


class IntegerOracle(unittest.TestCase):
    def test_simulated_order_pairs_match_independent_micro_unit_budget(self):
        sys.path.insert(0, str(ROOT / "Blitz/setup"))
        self.addCleanup(sys.path.remove, str(ROOT / "Blitz/setup"))
        from ar_credit import intake_event as terms
        from ar_credit_exceptions import intake_event, register_view
        from ar_events import apply, empty

        def money(micros):
            return f"{micros // 1_000_000}.{micros % 1_000_000:06}"

        randoms = random.Random(90128)
        for sample in range(96):
            limit = randoms.randrange(10_000_000, 1_000_000_000)
            room = randoms.randrange(1, 1_000_000)
            own = randoms.randrange(1, room + 1)
            second = room - own + (sample % 3)
            if second <= 0:
                second = 1
            state = empty()
            opening = invoice("opening", money(limit))
            apply(state, opening)
            policy = dict(schema_version=1, id="P", date=DATE, customer=ACCOUNT, currency="USD",
                          action="set", limit=money(limit), supersedes=None, source="Fixture decision", reason="Scope")
            apply(state, terms(json.dumps(policy).encode()))
            issued = limit
            for key, value in (("A", own), ("B", second)):
                g = grant(key, "I-"+key, policy="P", amount=money(value), max_open=money(limit + room))
                apply(state, intake_event(json.dumps(g).encode()))
                doc = invoice("I-"+key, money(value), credit_exception=key)
                allowed = issued + value <= limit + room
                if allowed:
                    apply(state, doc)
                    issued += value
                else:
                    with self.assertRaisesRegex(ValueError, "exceeds"):
                        apply(state, doc)
                row = register_view(state, DATE)[-1]
                self.assertEqual(row["status"], "used" if allowed else "authorized")
                self.assertEqual(int(row["open"] * 1_000_000), issued)
                self.assertEqual(doc["id"] in state["invoices"], allowed)
