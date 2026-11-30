import copy
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Blitz/setup"))
from receivables import age_bucket, reconcile

EXAMPLE = ROOT / "Blitz/examples/company/receivables.json"
BASE = json.loads(EXAMPLE.read_text(encoding="utf-8"))
def report(obj=None, cutoff="2026-03-01"):
    return reconcile(json.dumps(BASE if obj is None else obj).encode(), cutoff)


class ReceivablesTest(unittest.TestCase):
    def test_partial_and_split_payment_credit_and_control_totals(self):
        r=report();c=r["by_currency"]["USD"]
        self.assertEqual((c["invoiced"],c["cash_applied"],c["credit_applied"],c["open"]),(Decimal("225.50"),70,Decimal("5.50"),150))
        self.assertEqual(c["unapplied_cash"],10);self.assertEqual(len(r["allocation_history"]),3)
        self.assertEqual(r["by_currency"]["EUR"]["open"],45)
    def test_aging_queue_due_schedule_and_concentration(self):
        r=report();self.assertEqual(r["age_buckets"]["USD"]["1_30"],70)
        self.assertEqual([i["invoice"] for i in r["overdue_review_queue"]],["i1"])
        self.assertEqual([i["invoice"] for i in r["due_within_30_days"]],["i3","i2"])
        self.assertEqual(r["customer_exposure"]["USD"][0]["open"],150)
        self.assertEqual([age_bucket(x) for x in [-1,0,1,30,31,60,61,90,91]],["not_due","due_today","1_30","1_30","31_60","31_60","61_90","61_90","over_90"])
    def test_inclusive_as_of_and_future_rows(self):
        self.assertEqual(report()["excluded_after_cutoff"]["settlements"],1)
        self.assertEqual(report(cutoff="2026-03-15")["by_currency"]["USD"]["open"],80)
        self.assertEqual(report(cutoff="2025-01-01")["by_currency"],{})
    def test_fail_closed_on_bad_claims(self):
        for field,value in [("currency","EUR"),("customer","Wrong"),("allocations",{"missing":"1"}),("allocations",{"i1":"99"}),("date","2025-12-01"),("id","i1"),("amount","1e2")]:
            with self.subTest(field=field):
                obj=copy.deepcopy(BASE);obj["settlements"][0][field]=value
                with self.assertRaises(ValueError):report(obj)
        obj=copy.deepcopy(BASE);obj["settlements"][2].update(amount="100",allocations={"i1":"100"})
        with self.assertRaisesRegex(ValueError,"face value"):report(obj)
    def test_dup_keys_and_nested_input(self):
        with self.assertRaisesRegex(ValueError,"duplicate"):reconcile(b'{"schema_version":1,"schema_version":1}',"2026-01-01")
        with self.assertRaises(ValueError):reconcile(b'['*1500+b']'*1500,"2026-01-01")
    def test_cli(self):
        v=subprocess.run([sys.executable,"-B",str(ROOT/"Blitz/setup/company.py"),"receivables",str(EXAMPLE),"--as-of","2026-03-01"],text=True,capture_output=True)
        self.assertEqual(v.returncode,0,v.stderr);self.assertEqual(json.loads(v.stdout)["by_currency"]["USD"]["open"],"150.00")
