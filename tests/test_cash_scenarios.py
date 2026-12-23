"""Synthetic cash stress regressions, including timing and missing evidence."""
import copy
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Blitz/setup"))
from cash_scenarios import compare, parse_scenarios
from company import COLUMNS, calculate_rows, parse_rows


class CashScenarioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "cash.csv"
        self.source.write_bytes((ROOT / "Blitz/examples/company/service-cash.csv").read_bytes())
        self.spec = self.root / "scenarios.json"

    def test_buffer_tests_one_opening_increment_across_alternative_paths(self):
        spec = ROOT / "Blitz/examples/company/cash-scenarios.json"
        cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "stress",
               str(self.source), "--scenarios", str(spec)]
        report = json.loads(subprocess.check_output(cli + ["--buffer", "500"]))
        preview = report.pop("buffer_preview")
        self.assertEqual(report, json.loads(subprocess.check_output(cli)))
        self.assertEqual([r["required_buffer"] for r in preview["paths"]], ["0", "184", "0", "540.8"])
        self.assertEqual(preview["binding_paths"][0]["peak_gap_period"], "Period 3")
        self.assertEqual(preview["remaining_gap"], "40.8")
        self.assertFalse(preview["covers_all_closing_floors"])
        self.assertTrue(compare(self.source, spec, "540.80")["buffer_preview"]["covers_all_closing_floors"])
        for bad in ("", "-1", "0.0000001", "NaN"):
            with self.assertRaises(ValueError):
                compare(self.source, spec, bad)

    def test_missing_reserve_never_becomes_a_guarantee(self):
        self.edit_rows(lambda rows: rows[1].update(reserve_floor=""))
        preview = compare(self.source, ROOT / "Blitz/examples/company/cash-scenarios.json", "900")["buffer_preview"]
        self.assertIsNone(preview["covers_all_closing_floors"])
        self.assertIsNone(preview["minimum_shared_buffer"])
        self.assertIsNone(preview["remaining_gap"])
        self.assertEqual(preview["binding_paths"], [])

    def run_scenario(self, scenario):
        self.spec.write_text(json.dumps({"schema_version": 1, "scenarios": [scenario]}))
        before = self.source.read_bytes()
        result = compare(self.source, self.spec)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(result["input_sha256"], hashlib.sha256(before).hexdigest())
        return result

    def edit_rows(self, edit):
        with self.source.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        edit(rows)
        with self.source.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    def test_cli_compares_revisions_and_keeps_offsetting_and_carried_changes(self):
        prior = self.root / "prior.csv"
        prior.write_bytes(self.source.read_bytes())

        def revise(rows):
            rows[0].update(cash_receipts="400", one_off_cash_costs="0")
            rows[1]["fixed_cash_costs"] = "300.000001"
            rows[2]["reserve_floor"] = "1520"
        self.edit_rows(revise)
        original = self.source.read_bytes(), prior.read_bytes()
        command = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "cash", str(self.source)]
        default = json.loads(subprocess.check_output(command))
        output = json.loads(subprocess.check_output(command + ["--compare-to", str(prior)]))
        comparison = output.pop("variance")
        self.assertEqual(output, default)
        self.assertEqual(comparison["prior_sha256"], hashlib.sha256(original[1]).hexdigest())
        first, second, third = comparison["periods"]
        self.assertEqual(first["closing_change"], "0")
        self.assertEqual(first["impacts"]["cash_receipts"], "-200")
        self.assertEqual(first["impacts"]["one_off_cash_costs"], "200")
        self.assertEqual(second["impacts"]["fixed_cash_costs"], "-50.000001")
        self.assertEqual(third["impacts"]["opening_cash"], "-50.000001")
        self.assertEqual(third["margin_change"], "-70.000001")
        self.assertEqual(original, (self.source.read_bytes(), prior.read_bytes()))

    def test_cli_revision_requires_aligned_periods_and_known_units_for_deltas(self):
        prior = self.root / "prior.csv"
        original = self.source.read_bytes()
        command = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "cash", str(self.source),
                   "--compare-to", str(prior)]
        prior.write_bytes(original)
        for edit in (lambda rows: rows.reverse(), lambda rows: rows.pop(),
                     lambda rows: [r.update(currency="EUR") for r in rows]):
            self.source.write_bytes(original)
            self.edit_rows(edit)
            result = subprocess.run(command, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("variance", json.loads(result.stdout))
        self.source.write_bytes(original)
        self.edit_rows(lambda rows: rows[0].update(cash_receipts="", fixed_cash_costs="151"))
        result = subprocess.run(command, capture_output=True)
        self.assertEqual(result.returncode, 2)
        rows = json.loads(result.stdout)["variance"]["periods"]
        self.assertIsNone(rows[0]["impacts"]["cash_receipts"])
        self.assertEqual(rows[0]["impacts"]["fixed_cash_costs"], "99")
        self.assertIsNone(rows[-1]["closing_change"])
        prior.write_bytes(self.source.read_bytes())
        self.source.write_bytes(original)
        result = subprocess.run(command, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIsNone(json.loads(result.stdout)["variance"]["periods"][0]["closing_change"])
        self.edit_rows(lambda rows: rows[0].update(currency=""))
        result = subprocess.run(command, capture_output=True)
        self.assertIsNone(json.loads(result.stdout)["variance"]["periods"][0]["impacts"]["fixed_cash_costs"])

    def test_identity_matches_baseline_and_keeps_rows_immutable(self):
        result = self.run_scenario({"name": "Unchanged"})
        self.assertEqual(result["scenarios"][0]["summary"], result["baseline_summary"])
        rows = parse_rows(self.source.read_bytes())
        before = copy.deepcopy(rows)
        calculate_rows(rows, "synthetic")
        self.assertEqual(rows, before)

    def test_cli_reserve_shortfall_runs_distinguish_recovery_missing_data_and_horizon(self):
        def set_floors(rows):
            source = dict(rows[0])
            rows.clear()
            for index, floor in enumerate(["110", "130", "100", "105", "", "125"]):
                row = dict(source, period=f"P{index+1}", opening_cash="100" if index == 0 else "",
                           reserve_floor=floor, cash_receipts="0", variable_cash_costs="0",
                           fixed_cash_costs="0", one_off_cash_costs="0")
                rows.append(row)
        self.edit_rows(set_floors)
        result = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "cash", str(self.source)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)["closing_reserve_shortfalls"]
        self.assertEqual(report["unknown_periods"], ["P5"])
        self.assertEqual(report["episodes"], [
            {"first_period": "P1", "last_period": "P2", "period_count": 2, "peak_gap": "30",
             "peak_gap_period": "P2", "following_period": "P3", "end_status": "recovered",
             "recovery_change": {"closing_cash_change": "0", "reserve_floor_change": "-30"}},
            {"first_period": "P4", "last_period": "P4", "period_count": 1, "peak_gap": "5",
             "peak_gap_period": "P4", "following_period": "P5", "end_status": "unknown"},
            {"first_period": "P6", "last_period": "P6", "period_count": 1, "peak_gap": "25",
             "peak_gap_period": "P6", "following_period": None, "end_status": "horizon_end"},
        ])

    def test_negative_close_proves_a_shortfall_without_inventing_a_floor(self):
        def periods(rows):
            rows[0].update(opening_cash="0", cash_receipts="0", reserve_floor="")
            del rows[2:]
        self.edit_rows(periods)
        report = self.run_scenario({"name": "Identity"})
        self.assertEqual(report["result"], "incomplete")
        for forecast in (report["baseline"], report["scenarios"][0]["forecast"]):
            first = forecast["periods"][0]
            self.assertEqual(first["closing_cash"], -528)
            self.assertIsNone(first["cash_above_reserve"])
            self.assertIs(forecast["closing_below_reserve_within_horizon"], True)
            self.assertEqual(forecast["first_observed_closing_below_reserve_period"], "Period 1")
            self.assertEqual(forecast["closing_reserve_shortfalls"]["unknown_periods"], ["Period 1"])
            self.assertEqual(forecast["closing_reserve_shortfalls"]["episodes"][0]["first_period"], "Period 2")
        self.assertIsNone(report["scenarios"][0]["summary"]["maximum_closing_reserve_gap"])

        def zero(rows):
            rows[0].update(opening_cash="528")
            del rows[1:]
        self.edit_rows(zero)
        for floor, expected in (("", None), ("0", False), ("1", True)):
            self.edit_rows(lambda rows: rows[0].update(reserve_floor=floor))
            baseline = self.run_scenario({"name": "Identity"})["baseline"]
            self.assertIs(baseline["closing_below_reserve_within_horizon"], expected)

    def test_recovery_reports_cash_movement_and_floor_movement_separately(self):
        def set_periods(rows):
            template = rows[0].copy()
            rows.clear()
            for index, (floor, received, spent) in enumerate([
                ("120", "0", "0"), ("90", "0", "5"), ("110", "0", "0"), ("110", "15", "0")
            ]):
                rows.append(dict(template, period=f"P{index+1}", reserve_floor=floor,
                                 opening_cash="100" if index == 0 else "", cash_receipts=received,
                                 fixed_cash_costs=spent, variable_cash_costs="0", one_off_cash_costs="0"))
        self.edit_rows(set_periods)
        self.spec.write_text(json.dumps({"schema_version": 1, "scenarios": [{"name": "Identity"}]}))
        result = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "stress",
                                 str(self.source), "--scenarios", str(self.spec)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        for forecast in (report["baseline"], report["scenarios"][0]["forecast"]):
            recoveries = forecast["closing_reserve_shortfalls"]["episodes"]
            self.assertEqual([episode["following_period"] for episode in recoveries], ["P2", "P4"])
            self.assertEqual([episode["recovery_change"] for episode in recoveries], [
                {"closing_cash_change": "-5", "reserve_floor_change": "-30"},
                {"closing_cash_change": "15", "reserve_floor_change": "0"},
            ])

    def test_delay_never_infers_a_receipt_currency_from_a_later_period(self):
        self.edit_rows(lambda rows: rows[0].update(currency=""))
        report = self.run_scenario({"name": "Late", "receipt_delay_periods": 1})
        late = report["scenarios"][0]
        destination = late["forecast"]["periods"][1]
        self.assertIsNone(destination["cash_in"])
        self.assertIn("cash_receipts", destination["unknown_fields"])
        self.assertEqual(late["receipts_deferred_beyond_horizon"], 1200)
        zero = self.run_scenario({"name": "Zero", "receipt_delay_periods": 1, "receipts_multiplier": "0"})
        self.assertIsNone(zero["scenarios"][0]["forecast"]["periods"][1]["cash_in"])
        unchanged = self.run_scenario({"name": "Unchanged"})
        self.assertEqual(unchanged["scenarios"][0]["forecast"], unchanged["baseline"])
        beyond = {"name": "Beyond", "receipt_delay_periods": 3}
        self.assertIsNone(self.run_scenario(beyond)["scenarios"][0]["receipts_deferred_beyond_horizon"])
        self.edit_rows(lambda rows: rows[0].update(currency="USD"))
        self.assertEqual(self.run_scenario(beyond)["scenarios"][0]["receipts_deferred_beyond_horizon"], 1800)

    def test_delay_conserves_receipts_and_exposes_reserve_shortfall(self):
        case = self.run_scenario({"name": "Late", "receipt_delay_periods": 1})["scenarios"][0]
        self.assertEqual(str(case["receipts_deferred_beyond_horizon"]), "1200")
        self.assertEqual(str(case["summary"]["ending_cash"]), "1316")
        self.assertEqual(str(case["summary"]["maximum_closing_reserve_gap"]), "184")
        self.assertEqual(str(case["ending_cash_difference_from_baseline"]), "-1200")
        self.assertEqual(case["summary"]["first_observed_closing_below_reserve_period"], "Period 1")

    def test_cli_distinguishes_new_and_cleared_reserve_gaps_with_matching_headlines(self):
        def timing(rows):
            for i, row in enumerate(rows):
                row.update(opening_cash="100" if i == 0 else "", cash_receipts="20" if i == 1 else "0",
                           reserve_floor=["150", "110", "120"][i], variable_cash_costs="0",
                           fixed_cash_costs="0", one_off_cash_costs="0", tax_cash="0")
        self.edit_rows(timing)
        self.run_scenario({"name": "One period late", "receipt_delay_periods": 1})
        report = json.loads(subprocess.check_output([
            sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
            "stress", str(self.source), "--scenarios", str(self.spec)]))
        case = report["scenarios"][0]
        self.assertEqual(report["baseline_summary"], case["summary"])
        self.assertEqual(case["reserve_gap_comparison"], {
            "periods_compared": 3, "unknown_periods": [], "changes": [
                {"period": "Period 2", "change": "new", "baseline_gap": "0", "scenario_gap": "10"}]})
        self.edit_rows(lambda rows: rows[1].update(reserve_floor="130"))
        for factor, kind, gap in (("0.5", "larger", 20), ("1.25", "smaller", 5), ("1.5", "cleared", 0)):
            result = self.run_scenario({"name": "Receipt change", "receipts_multiplier": factor})
            changes = result["scenarios"][0]["reserve_gap_comparison"]["changes"]
            self.assertEqual(changes[0], {"period": "Period 2", "change": kind,
                                          "baseline_gap": 10, "scenario_gap": gap})

    def test_margin_comparison_preserves_unknown_gaps_at_negative_closes(self):
        self.edit_rows(lambda rows: rows[0].update(opening_cash="0", cash_receipts="0", reserve_floor=""))
        report = self.run_scenario({"name": "Identity"})
        self.assertEqual(report["scenarios"][0]["reserve_gap_comparison"],
                         {"periods_compared": 2, "unknown_periods": ["Period 1"], "changes": []})
        self.assertTrue(report["baseline"]["closing_below_reserve_within_horizon"])

    def test_cli_temporary_drop_can_leave_both_minimum_and_ending_cash_unchanged(self):
        def timing(rows):
            for index, row in enumerate(rows):
                row.update(cash_receipts="600" if index == 0 else "0", variable_cash_costs="0",
                           fixed_cash_costs="600" if index == 2 else "0", one_off_cash_costs="0", tax_cash="0")
        self.edit_rows(timing)
        self.run_scenario({"name": "One period late", "receipt_delay_periods": 1})
        report = json.loads(subprocess.check_output([
            sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
            "stress", str(self.source), "--scenarios", str(self.spec)]))
        case = report["scenarios"][0]
        self.assertEqual(report["baseline_summary"], case["summary"])
        self.assertEqual(case["ending_cash_difference_from_baseline"], "0")
        self.assertEqual(case["closing_cash_comparison"], {
            "periods_compared": 3, "unknown_periods": [], "largest_observed_drop": "600",
            "first_peak_period": "Period 1", "first_return_to_baseline": "Period 2"})

    def test_drop_keeps_earliest_tie_and_separates_unknown_closes_from_no_drop(self):
        def comparison(delay):
            scenario = self.run_scenario({"name": "Delay", "receipt_delay_periods": delay})
            return scenario["scenarios"][0]["closing_cash_comparison"]
        no_drop = comparison(0)
        self.assertEqual(no_drop["largest_observed_drop"], 0)
        self.assertIsNone(no_drop["first_peak_period"])
        self.assertIsNone(no_drop["first_return_to_baseline"])
        self.edit_rows(lambda rows: rows[-1].update(cash_receipts=""))
        partial = comparison(2)
        self.assertEqual(partial["largest_observed_drop"], 600)
        self.assertEqual(partial["first_peak_period"], "Period 1")
        self.assertEqual(partial["unknown_periods"], ["Period 3"])
        self.assertIsNone(partial["first_return_to_baseline"])
        self.edit_rows(lambda rows: rows[0].update(opening_cash=""))
        unknown = comparison(1)
        self.assertEqual(unknown["periods_compared"], 0)
        self.assertIsNone(unknown["largest_observed_drop"])

    def test_delay_beyond_horizon_preserves_all_deferred_receipts(self):
        case = self.run_scenario({"name": "Later", "receipt_delay_periods": 1200})["scenarios"][0]
        self.assertEqual(str(case["receipts_deferred_beyond_horizon"]), "1800")
        self.assertEqual(str(case["ending_cash_difference_from_baseline"]), "-1800")

    def test_cost_stress_does_not_change_contribution(self):
        result = self.run_scenario({"name": "Cost", "cash_cost_multiplier": "1.2"})
        case = result["scenarios"][0]
        self.assertLess(case["summary"]["ending_cash"], result["baseline_summary"]["ending_cash"])
        self.assertEqual([p["contribution"] for p in case["forecast"]["periods"]],
                         [p["contribution"] for p in result["baseline"]["periods"]])

    def test_unknown_receipts_remain_unknown_even_with_zero_factor(self):
        self.edit_rows(lambda rows: rows[0].update(cash_receipts=""))
        result = self.run_scenario({"name": "Unknown", "receipts_multiplier": "0"})
        self.assertEqual(result["result"], "incomplete")
        self.assertIsNone(result["scenarios"][0]["summary"]["minimum_closing_cash"])

    def test_unknown_deferred_receipts_are_not_reported_as_zero(self):
        self.edit_rows(lambda rows: rows[-1].update(cash_receipts=""))
        result = self.run_scenario({"name": "Unknown late", "receipt_delay_periods": 1})
        self.assertIsNone(result["scenarios"][0]["receipts_deferred_beyond_horizon"])

    def test_invalid_specs_fail_closed(self):
        cases = [
            {"name": "Bad", "receipts_multiplier": 1},
            {"name": "Bad", "receipts_multiplier": "NaN"},
            {"name": "Bad", "cash_cost_multiplier": "10.1"},
            {"name": "Bad", "receipt_delay_periods": True},
            {"name": "Bad", "receipt_delay_periods": -1},
            {"name": "Bad", "receipt_delay_periods": 1201},
            {"name": "Bad", "reciepts_multiplier": "1"},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                parse_scenarios(json.dumps({"schema_version": 1, "scenarios": [case]}).encode())
        with self.assertRaises(ValueError):
            parse_scenarios(b'{"schema_version":1,"schema_version":1,"scenarios":[]}')

    def test_cli_and_invalid_continuity(self):
        self.run_scenario({"name": "CLI"})
        result = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
                                 "stress", str(self.source), "--scenarios", str(self.spec)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(json.loads(result.stdout)["result"], "complete")
        self.edit_rows(lambda rows: rows[1].update(opening_cash="1"))
        with self.assertRaisesRegex(ValueError, "opening_cash differs"):
            compare(self.source, self.spec)

    def test_deeply_nested_scenario_json_is_a_handled_error(self):
        self.spec.write_text("[" * 100000 + "]" * 100000)
        with self.assertRaisesRegex(ValueError, "nesting is too deep"):
            compare(self.source, self.spec)
        result = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
                                 "stress", str(self.source), "--scenarios", str(self.spec)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout)["result"], "error")


if __name__ == "__main__":
    unittest.main()
