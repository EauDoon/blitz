"""Synthetic event timing, exact cash arithmetic and malformed calendar regressions."""
import copy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Blitz/setup"))
from cash_calendar import parse_calendar, calculate_calendar, assess


class CashCalendarTests(unittest.TestCase):
    def setUp(self):
        self.path = ROOT / "Blitz/examples/company/service-cash-calendar.json"
        self.raw = json.loads(self.path.read_text())

    def calculate(self):
        data = json.dumps(self.raw).encode()
        return calculate_calendar(parse_calendar(data), hashlib.sha256(data).hexdigest())

    def test_gaps_follow_recovery_recurrence_and_incomplete_events(self):
        episodes = self.calculate()["reserve_episodes"]
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0]["start"]["event_id"], "synthetic-supplier-payment")
        self.assertEqual(episodes[0]["peak_gap"], Decimal("300"))
        self.assertEqual(episodes[0]["end_status"], "recovered")
        self.assertEqual(episodes[0]["ended_by"]["event_id"], "synthetic-customer-collection")
        self.raw["events"][-1]["amount"] = "550"
        second = self.calculate()["reserve_episodes"][1]
        self.assertEqual((second["peak_gap"], second["end_status"]), (Decimal("50"), "horizon_end"))
        self.raw["events"][1]["amount"] = None
        interrupted = self.calculate()["reserve_episodes"]
        self.assertEqual(len(interrupted), 1)
        self.assertEqual(interrupted[0]["end_status"], "unknown")
        self.assertEqual(interrupted[0]["peak_gap"], Decimal("300"))
        self.raw.update(opening_cash="0", events=[])
        self.assertIsNone(self.calculate()["reserve_episodes"][0]["start"]["event_id"])
        self.raw["reserve_floor"] = None
        self.assertEqual(self.calculate()["reserve_episodes"], [])

    def test_same_day_bounds_match_exhaustive_permutations(self):
        from itertools import permutations
        for amounts, risk in [([-500, 800, -50], "order_dependent"), ([-500, 100], "unavoidable"),
                              ([100, -100, -100], "none")]:
            self.raw["events"] = [{"id": f"event-{i}", "date": "2026-10-02", "sequence": i,
                                   "direction": "in" if value >= 0 else "out", "amount": str(abs(value))}
                                  for i, value in enumerate(amounts)]
            lows = [min(300 + sum(order[:i]) for i in range(len(order) + 1)) for order in permutations(amounts)]
            bounds = self.calculate()["days_with_events"][0]["order_bounds"]
            self.assertEqual(bounds, {"lowest_possible_minimum": min(lows),
                                      "highest_possible_minimum": max(lows), "reserve_breach": risk})
        self.raw["events"][-1]["amount"] = None
        self.assertTrue(all(v is None for v in self.calculate()["days_with_events"][0]["order_bounds"].values()))

    def test_compare_timing_even_when_closing_cash_is_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            prior = Path(folder) / "prior.json"
            for event in self.raw["events"][:2]:
                event["sequence"] = 3 - event["sequence"]
            prior.write_text(json.dumps(self.raw))
            cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "calendar", str(self.path)]
            report = json.loads(subprocess.check_output(cli + ["--compare-to", str(prior)]))
            diff = report["comparison"]
            self.assertEqual(diff["summary_changes"], {"ending_cash": "0", "minimum_cash": "-500",
                                                       "additional_opening_cash_to_preserve_floor": "300"})
            self.assertEqual(len(diff["events"]), 2)
            self.assertTrue(all(list(row["fields"]) == ["sequence"] for row in diff["events"]))
            self.assertEqual(diff["prior_sha256"], hashlib.sha256(prior.read_bytes()).hexdigest())
            self.raw["events"][0]["id"] = "replacement"
            self.raw["events"][0]["amount"] = None
            prior.write_text(json.dumps(self.raw))
            diff = assess(self.path, prior)["comparison"]
            self.assertIsNone(diff["summary_changes"]["minimum_cash"])
            self.assertEqual({r["change"] for r in diff["events"]}, {"added", "removed", "revised"})
            for key, value in [("currency", "EUR"), ("end_date", "2026-11-01")]:
                prior.write_text(json.dumps({**self.raw, key: value}))
                with self.assertRaises(ValueError):
                    assess(self.path, prior)

    def test_unknown_prior_amount_makes_the_comparison_incomplete(self):
        with tempfile.TemporaryDirectory() as folder:
            prior = Path(folder) / "prior.json"
            self.raw["events"][0]["amount"] = None
            prior.write_text(json.dumps(self.raw))
            run = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "calendar",
                                  str(self.path), "--compare-to", str(prior)], capture_output=True)
            report = json.loads(run.stdout)
            self.assertEqual((run.returncode, report["result"]), (2, "incomplete"))
            self.assertEqual(report["unknown_inputs"], [])
            self.assertIsNone(report["comparison"]["summary_changes"]["ending_cash"])

    def test_reschedule_replays_all_events_and_refuses_ambiguous_order(self):
        cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "calendar", str(self.path)]
        original = self.path.read_bytes()
        move = ["--reschedule", "synthetic-customer-collection", "2026-10-08", "1"]
        revised = json.loads(subprocess.check_output(cli + move))
        preview = revised.pop("reschedule_preview")
        self.assertEqual(revised, json.loads(subprocess.check_output(cli)))
        self.assertEqual(preview["days_with_events"][0]["closing_cash"], "-200")
        self.assertEqual(preview["reserve_episodes"][0]["ended_by"]["date"], "2026-10-08")
        self.assertEqual(preview["summary"]["ending_cash"], "500")
        swap = move[:2] + ["2026-10-05", "1"]
        other = ["--reschedule", "synthetic-supplier-payment", "2026-10-05", "2"]
        switched = json.loads(subprocess.check_output(cli + swap + other))
        self.assertEqual(switched["reschedule_preview"]["summary"]["minimum_cash"], "300")
        for args in (swap, move + move, move[:-1] + ["10001"], move[:2] + ["2026-11-01", "1"],
                     ["--reschedule", "absent", "2026-10-05", "3"]):
            run = subprocess.run(cli + args, capture_output=True)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(json.loads(run.stdout)["result"], "error")
        self.assertEqual(original, self.path.read_bytes())

    def test_positive_month_close_does_not_hide_intraday_shortfall(self):
        report = self.calculate()
        summary = report["summary"]
        self.assertEqual(summary["ending_cash"], Decimal("500"))
        self.assertEqual(summary["minimum_cash"], Decimal("-200"))
        self.assertEqual(summary["additional_opening_cash_to_preserve_floor"], Decimal("300"))
        self.assertEqual(report["days_with_events"][0]["closing_cash"], Decimal("600"))
        self.assertEqual(report["days_with_events"][0]["minimum_cash"], Decimal("-200"))
        self.assertEqual(summary["first_observed_below_reserve"]["event_id"], "synthetic-supplier-payment")

    def test_explicit_order_not_array_order_controls_settlement(self):
        baseline = self.calculate()
        self.raw["events"].reverse()
        self.assertEqual(self.calculate()["summary"], baseline["summary"])
        for event in self.raw["events"]:
            if event["date"] == "2026-10-05": event["sequence"] = 3 - event["sequence"]
        self.assertEqual(self.calculate()["summary"]["minimum_cash"], Decimal("300"))

    def test_unknown_amount_propagates_and_never_implies_no_breach(self):
        self.raw["events"][0]["amount"] = None
        report = self.calculate()
        self.assertEqual(report["result"], "incomplete")
        self.assertIsNone(report["summary"]["ending_cash"])
        self.assertIsNone(report["summary"]["minimum_cash"])
        self.assertIsNone(report["summary"]["negative_balance_within_horizon"])
        self.assertIsNone(report["summary"]["additional_opening_cash_to_preserve_floor"])
        self.assertTrue(all(event["balance_after"] is None for event in report["events"]))

    def test_known_breach_before_unknown_is_retained(self):
        self.raw["events"][1]["amount"] = None
        summary = self.calculate()["summary"]
        self.assertTrue(summary["negative_balance_within_horizon"])
        self.assertIsNone(summary["minimum_cash"])

    def test_opening_breach_counts_without_events(self):
        self.raw.update(opening_cash="-20", events=[])
        summary = self.calculate()["summary"]
        self.assertEqual(summary["first_observed_negative_balance"]["phase"], "opening")
        self.assertEqual(summary["additional_opening_cash_to_preserve_floor"], Decimal("120"))
        self.assertEqual(summary["minimum_cash"], Decimal("-20"))

    def test_unknown_floor_does_not_hide_known_cash(self):
        self.raw["reserve_floor"] = None
        report = self.calculate()
        self.assertEqual(report["result"], "incomplete")
        self.assertEqual(report["summary"]["ending_cash"], Decimal("500"))
        self.assertIsNone(report["summary"]["below_reserve_within_horizon"])

    def test_missing_opening_cash_remains_unknown(self):
        self.raw["opening_cash"] = None
        report = self.calculate()
        self.assertFalse(report["summary"]["cash_balances_complete"])
        self.assertIsNone(report["summary"]["ending_cash"])

    def test_exact_decimal_arithmetic(self):
        self.raw.update(opening_cash="0.1", reserve_floor="0")
        self.raw["events"] = [{"id": "e", "date": "2026-10-01", "sequence": 1, "direction": "in", "amount": "0.2"}]
        self.assertEqual(self.calculate()["summary"]["ending_cash"], Decimal("0.3"))

    def test_input_is_immutable_and_hashed(self):
        before = self.path.read_bytes()
        parsed = parse_calendar(before)
        copy_before = copy.deepcopy(parsed)
        calculate_calendar(parsed, "fixture")
        self.assertEqual(parsed, copy_before)
        self.assertEqual(assess(self.path)["input_sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(self.path.read_bytes(), before)

    def test_duplicate_ids_or_ambiguous_order_rejected(self):
        for field, value in (("id", self.raw["events"][0]["id"].upper()), ("sequence", 1)):
            with self.subTest(field=field):
                obj = copy.deepcopy(self.raw)
                obj["events"][1][field] = value
                with self.assertRaises(ValueError): parse_calendar(json.dumps(obj).encode())

    def test_invalid_dates_and_out_of_horizon_rejected(self):
        for value in ("2026-02-30", "2026-11-01", "20261005", "2026-W40-1", None):
            with self.subTest(value=value):
                self.raw["events"][0]["date"] = value
                with self.assertRaises(ValueError): self.calculate()

    def test_numbers_must_be_nonnegative_bounded_decimal_strings(self):
        for value in ("-1", "NaN", "1e3", 10, True, "", "1.0000001", "1000000000000000000"):
            with self.subTest(value=value):
                self.raw["events"][0]["amount"] = value
                with self.assertRaises(ValueError): self.calculate()

    def test_duplicate_json_keys_and_unknown_fields_rejected(self):
        with self.assertRaises(ValueError): parse_calendar(b'{"schema_version":1,"schema_version":1}')
        self.raw["events"][0]["currency"] = "EUR"
        with self.assertRaises(ValueError): self.calculate()

    def test_cli_complete_incomplete_and_error(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "calendar.json"
            for value, expected in (("500", 0), (None, 2), ("NaN", 1)):
                self.raw["events"][0]["amount"] = value
                source.write_text(json.dumps(self.raw))
                result = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
                                         "calendar", str(source)], capture_output=True, text=True)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual(json.loads(result.stdout)["result"], {0:"complete", 2:"incomplete", 1:"error"}[expected])


if __name__ == "__main__": unittest.main()
