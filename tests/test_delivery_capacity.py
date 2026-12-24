"""Independently synthetic capacity, ordering, unknown-input and CLI cases."""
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
from delivery_capacity import assess, calculate_plan, parse_plan


def fixture():
    return {
        "schema_version": 1, "periods": ["P1", "P2", "P3"],
        "resources": [
            {"id": "maker", "name": "Synthetic maker", "available_hours": {"P1": "2", "P2": "2", "P3": "2"}},
            {"id": "checker", "name": "Synthetic checker", "available_hours": {"P1": "1", "P2": "1", "P3": "1"}},
        ],
        "work_items": [
            {"id": "first", "name": "Synthetic first task", "owner": "Example owner", "due_period": "P1",
             "depends_on": [], "required_hours": {"maker": "2", "checker": "1"}},
            {"id": "next", "name": "Synthetic next task", "owner": "Example owner", "due_period": "P2",
             "depends_on": ["first"], "required_hours": {"maker": "2"}},
        ],
        "allocations": [
            {"work_item": "first", "resource": "maker", "period": "P1", "hours": "2"},
            {"work_item": "first", "resource": "checker", "period": "P1", "hours": "1"},
            {"work_item": "next", "resource": "maker", "period": "P2", "hours": "2"},
        ],
    }


def evaluate(value):
    parsed = parse_plan(json.dumps(value).encode())
    before = copy.deepcopy(parsed)
    result = calculate_plan(parsed, "synthetic")
    assert parsed == before, "assessment mutated the parsed input"
    return result


class DeliveryCapacityTests(unittest.TestCase):
    def test_simultaneous_moves_use_original_hours_and_ignore_argument_order(self):
        path = ROOT / "Blitz/examples/company/delivery-plan.json"
        before = path.read_bytes()
        cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(path)]
        support = ["--move", "support", "analyst", "Week 2", "Week 1", "2"]
        delivery = ["--move", "delivery", "analyst", "Week 3", "Week 2", "1"]
        result = json.loads(subprocess.check_output(cli + support + delivery))
        self.assertEqual(result, json.loads(subprocess.check_output(cli + delivery + support)))
        preview = result.pop("move_preview")
        self.assertEqual(result, json.loads(subprocess.check_output(cli)))
        self.assertEqual([r["after_planned"] for r in preview["changes"]], ["8", "10", "1"])
        self.assertEqual([r["after_overload"] for r in preview["changes"]], ["0", "2", "0"])
        self.assertEqual({r["id"] for r in preview["revised_work"]}, {"delivery", "support"})
        self.assertEqual(preview["dependencies"][0]["status"], "satisfied")
        for other in (support[:-2] + ["Week 3", "2"],  # total withdrawal exceeds the original 3
                      ["--move", "support", "analyst", "Week 1", "Week 3", "1"],  # no onward spending
                      ["--move", "delivery", "analyst", "Week 2", "Week 1", "1"]):  # handoff
            failed = subprocess.run(cli + support + other, capture_output=True)
            self.assertEqual(failed.returncode, 1)
            self.assertNotIn("move_preview", json.loads(failed.stdout))
        self.assertEqual(before, path.read_bytes())

    def test_joint_staffing_and_moves_preserve_standalone_results_and_deadlines(self):
        path = ROOT / "Blitz/examples/company/delivery-plan.json"
        cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(path)]
        move = ["--move", "support", "analyst", "Week 2", "Week 1", "2"]
        capacity = ["--availability", "analyst", "Week 2", "9"]
        combined = json.loads(subprocess.check_output(cli + move + capacity))
        self.assertEqual(combined["move_preview"], json.loads(subprocess.check_output(cli + move))["move_preview"])
        staffing = json.loads(subprocess.check_output(cli + capacity))["availability_preview"]
        self.assertEqual(combined["availability_preview"], staffing)
        joint = combined["combined_preview"]
        self.assertEqual(joint["changes"][1]["after_available"], "9")
        self.assertEqual(joint["changes"][1]["after_planned"], "9")
        self.assertEqual(joint["bottlenecks"], [])
        self.assertEqual(joint["summary"]["missed_due_work_items"], ["delivery"])
        self.assertEqual(joint["assessment"], "conflicts_found")
        self.assertEqual(combined["summary"]["overloaded_resource_periods"], 1)

    def test_joint_unknowns_and_final_handoff_across_resources(self):
        data = fixture()
        data["resources"][0]["available_hours"]["P3"] = None
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            path.write_text(json.dumps(data))
            # Both first-task resources move later along with its dependent task.
            moves = [("first", "checker", "P1", "P2", "1"), ("next", "maker", "P2", "P3", "2"),
                     ("first", "maker", "P1", "P2", "2")]
            report = assess(path, move=moves, availability=[("checker", "P2", "0")])
            self.assertEqual(report["move_preview"]["dependencies"][0]["status"], "satisfied")
            joint = report["combined_preview"]
            self.assertEqual(joint["result"], "incomplete")
            self.assertEqual(joint["unknown_inputs"], report["unknown_inputs"])
            self.assertIsNone(joint["changes"][-1]["after_overload"])
            self.assertEqual(joint["bottlenecks"][0]["resource"], "checker")
            self.assertEqual(joint["bottlenecks"][0]["overload_hours"], Decimal("1"))

    def test_move_preserves_effort_and_rejects_conflicting_handoffs(self):
        path = ROOT / "Blitz/examples/company/delivery-plan.json"
        before = path.read_bytes()
        cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(path)]
        move = ["--move", "support", "analyst", "Week 2", "Week 1", "2"]
        result = json.loads(subprocess.check_output(cli + move))
        preview = result.pop("move_preview")
        self.assertEqual(result, json.loads(subprocess.check_output(cli)))
        self.assertEqual([r["after_overload"] for r in preview["changes"]], ["0", "1"])
        self.assertEqual(preview["revised_work"]["effort"][0]["planned_hours"], "3")
        for args in (move + move, move[:-1] + ["0"], move[:-1] + ["3.000001"],
                     move[:-2] + ["Week 2", "1"], ["--move", "delivery"] + move[2:]):
            self.assertEqual(subprocess.run(cli + args, capture_output=True).returncode, 1)
        self.assertEqual(path.read_bytes(), before)

    def test_move_merges_existing_slot_and_reports_lateness_and_missing_hours(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            plan = fixture()
            plan["resources"][0]["available_hours"]["P3"] = None
            plan["allocations"][-1]["hours"] = "1.25"
            plan["allocations"].append({**plan["allocations"][-1], "period": "P3", "hours": "0.75"})
            path.write_text(json.dumps(plan))
            preview = assess(path, move=[("next", "maker", "P2", "P3", "1.25")])["move_preview"]
            self.assertIsNone(preview["changes"][1]["after_overload"])
            self.assertEqual(preview["revised_work"]["first_planned_period"], "P3")
            self.assertEqual(preview["revised_work"]["due_status"], "missed")
            self.assertEqual(preview["revised_work"]["effort"][0]["planned_hours"], Decimal("2"))

    def test_move_may_turn_a_conflict_into_an_unknown_but_not_a_fit(self):
        plan = fixture()
        plan["work_items"][0]["required_hours"]["maker"] = None
        for origin, target, accepted in (("P2", "P1", True), ("P1", "P2", False)):
            plan["allocations"][0]["period"] = origin
            with self.subTest(origin=origin), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "plan.json"
                path.write_text(json.dumps(plan))
                move = [("first", "maker", origin, target, "2")]
                if accepted:
                    report = assess(path, move=move)
                    self.assertEqual(report["dependencies"][0]["status"], "conflict")
                    self.assertEqual(report["move_preview"]["dependencies"][0]["status"], "unknown")
                else:
                    with self.assertRaisesRegex(ValueError, "disrupts dependency"):
                        assess(path, move=move)

    def test_multiple_delay_floors_are_order_independent_and_validated(self):
        path = ROOT / "Blitz/examples/company/delivery-plan.json"
        cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(path)]
        intake = ["--delay", "discovery", "Week 2"]
        support = ["--delay", "support", "Week 3"]
        both = json.loads(subprocess.check_output(cli + intake + support))
        self.assertEqual(both, json.loads(subprocess.check_output(cli + support + intake)))
        self.assertEqual({r["work_item"]: r["after"] for r in both["delay_preview"]["affected"]},
                         {"discovery": "Week 2", "delivery": None, "support": "Week 3"})
        for first in (support, ["--delay", "missing", "Week 2"]):
            self.assertEqual(subprocess.run(cli + first + support, capture_output=True).returncode, 1)

    def test_staffing_preview_recalculates_dependencies_without_replacing_the_base(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            data = fixture()
            data["resources"][1]["available_hours"]["P3"] = None
            path.write_text(json.dumps(data))
            before = path.read_bytes()
            cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(path)]
            outage = ["--availability", "maker", "P1", "0"]
            result = subprocess.run(cli + outage, capture_output=True)
            self.assertEqual(result.returncode, 2)
            report = json.loads(result.stdout)
            preview = report.pop("availability_preview")
            self.assertEqual(report, json.loads(subprocess.run(cli, capture_output=True).stdout))
            self.assertEqual(preview["changes"][0]["after_overload"], "2")
            self.assertEqual([r["after"] for r in preview["affected"]], ["P2", "P3"])
            self.assertTrue(all(r["newly_impossible"] for r in preview["affected"]))
            self.assertEqual(preview["unknown_inputs"], report["unknown_inputs"])
            for args in (outage, ["--availability", "maker", "P2", "-1"],
                         ["--availability", "missing", "P2", "2"]):
                self.assertEqual(subprocess.run(cli + outage + args, capture_output=True).returncode, 1)
            self.assertEqual(path.read_bytes(), before)

    def test_cli_delay_preview_propagates_without_changing_the_plan(self):
        plan = fixture()
        plan["work_items"].append(dict(plan["work_items"][1], id="last", depends_on=["next"], due_period="P3"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "plan.json"
            path.write_text(json.dumps(plan))
            original = path.read_bytes()
            cli = [sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(path)]
            report = json.loads(subprocess.check_output(cli + ["--delay", "first", "P2"]))
            preview = report.pop("delay_preview")
            self.assertEqual([(r["work_item"], r["before"], r["after"]) for r in preview["affected"]],
                             [("first", "P1", "P2"), ("next", "P2", "P3"), ("last", "P3", None)])
            self.assertTrue(all(r["newly_impossible"] for r in preview["affected"]))
            self.assertEqual(report, json.loads(subprocess.check_output(cli)))
            for target in (["missing", "P2"], ["first", "P1"], ["first", "P4"]):
                self.assertEqual(subprocess.run(cli + ["--delay", *target], capture_output=True).returncode, 1)
            self.assertEqual(path.read_bytes(), original)

    def test_cli_identifies_shared_pressure_after_a_handoff(self):
        plan = fixture()
        plan["allocations"] = []
        plan["resources"][0]["available_hours"]["P1"] = "8"
        plan["work_items"].append({**plan["work_items"][1], "id": "also", "required_hours": {"maker": "1"}})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "parallel.json"
            path.write_text(json.dumps(plan), encoding="utf-8")
            report = json.loads(subprocess.check_output([
                sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(path)]))
        self.assertFalse(any(row["deadline_impossible"] for row in report["work_items"]))
        self.assertTrue(all(row["status"] == "within_total_hours" for row in report["deadline_capacity"]))
        self.assertEqual(report["handoff_shortfalls"], [{
            "resource": "maker", "from_period": "P2", "through_period": "P2",
            "work_items": ["also", "next"], "known_required_hours": "3", "unknown_requirements": 0,
            "available_hours": "2", "known_hours_over_capacity": "1"}])
        plan["work_items"].reverse()
        hours = plan["resources"][0]["available_hours"]
        for amount in ("3", None):
            hours["P2"] = amount
            self.assertEqual(evaluate(plan)["handoff_shortfalls"], [])
        hours["P2"] = "2.999999"
        self.assertEqual(evaluate(plan)["handoff_shortfalls"][0]["known_hours_over_capacity"], Decimal("0.000001"))

    def test_handoff_shortfalls_combine_different_starts_and_deadlines(self):
        plan = fixture()
        plan["allocations"] = []
        first, second = plan["work_items"]
        # P2 and P3 each have two hours. The early job consumes all of P2,
        # and the final job cannot start until P3. The flexible job needs
        # positive time somewhere in that same window.
        plan["work_items"].extend([
            {**second, "id": "final", "due_period": "P3", "depends_on": ["next"]},
            {**second, "id": "flexible", "due_period": "P3", "required_hours": {"maker": None}},
        ])
        plan["resources"][0]["available_hours"]["P1"] = None
        report = evaluate(plan)
        row, = report["handoff_shortfalls"]
        self.assertEqual((row["from_period"], row["through_period"]), ("P2", "P3"))
        self.assertEqual(row["work_items"], ["final", "flexible", "next"])
        self.assertEqual((row["known_hours_over_capacity"], row["unknown_requirements"]), (0, 1))
        plan["work_items"][-1]["depends_on"] = []
        self.assertEqual(evaluate(plan)["handoff_shortfalls"], [])

    def test_dependency_bound_is_independent_of_draft_and_input_order(self):
        plan = fixture()
        plan["allocations"] = []
        plan["resources"][0]["available_hours"]["P1"] = "20"
        plan["work_items"][1]["required_hours"]["maker"] = "2.000001"
        plan["work_items"].append({**plan["work_items"][1], "id": "last",
                                   "depends_on": ["first", "next"], "due_period": "P3",
                                   "required_hours": {"checker": "1"}})
        plan["work_items"].reverse()
        last, second, first = evaluate(plan)["work_items"]
        self.assertEqual([row["earliest_possible_completion"] for row in (first, second, last)],
                         ["P1", "P3", None])
        self.assertEqual([row["deadline_impossible"] for row in (first, second, last)], [False, True, True])
        plan["work_items"][1]["required_hours"]["maker"] = "2"
        self.assertFalse(any(row["deadline_impossible"] for row in evaluate(plan)["work_items"]))

    def test_optimistic_bound_gives_unknowns_the_benefit_of_the_doubt(self):
        plan = fixture()
        plan["work_items"][1]["required_hours"]["maker"] = None
        available = plan["resources"][0]["available_hours"]
        for hours, period in (("0", "P3"), (None, "P2"), ("0.000001", "P2")):
            available["P2"] = hours
            row = evaluate(plan)["work_items"][1]
            self.assertEqual(row["earliest_possible_completion"], period)
            self.assertEqual(row["deadline_impossible"], period == "P3")

    def test_cli_deadline_totals_show_what_moving_hours_cannot_fix(self):
        source = ROOT / "Blitz/examples/company/delivery-plan.json"
        data = source.read_bytes()
        result = json.loads(subprocess.check_output([
            sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(source)]))
        self.assertEqual(source.read_bytes(), data)
        rows = result["deadline_capacity"]
        self.assertEqual(rows[1], {
            "resource": "analyst", "through_period": "Week 2",
            "work_items_due_this_period": ["delivery", "support"],
            "known_required_hours": "19", "available_hours": "16",
            "known_hours_over_capacity": "3", "unknown_requirements": 0, "status": "insufficient"})
        plan = json.loads(data)
        plan["allocations"] = []
        plan["resources"][0]["available_hours"]["Week 3"] = "500"
        self.assertEqual(evaluate(plan)["deadline_capacity"][1]["known_hours_over_capacity"], Decimal("3"))

    def test_deadline_pressure_distinguishes_unknown_hours_and_exact_fits(self):
        plan = fixture()
        self.assertEqual(evaluate(plan)["deadline_capacity"][1]["status"], "within_total_hours")
        plan["work_items"][1]["required_hours"]["maker"] = None
        row = evaluate(plan)["deadline_capacity"][1]
        self.assertEqual((row["status"], row["unknown_requirements"]), ("unknown", 1))
        plan["resources"][0]["available_hours"]["P2"] = "0"
        self.assertEqual(evaluate(plan)["deadline_capacity"][1]["status"], "insufficient")
        plan["work_items"][0]["required_hours"]["maker"] = "2.000001"
        row = evaluate(plan)["deadline_capacity"][1]
        self.assertEqual(row["known_hours_over_capacity"], Decimal("0.000001"))
        self.assertEqual(row["status"], "insufficient")
        plan["resources"][0]["available_hours"]["P2"] = None
        first, second = evaluate(plan)["deadline_capacity"][:2]
        self.assertEqual(first["status"], "insufficient")
        self.assertEqual((second["status"], second["known_hours_over_capacity"]), ("unknown", None))

    def test_complete_plan_checks_every_resource_and_dependency(self):
        result = evaluate(fixture())
        self.assertEqual(result["assessment"], "within_supplied_limits")
        self.assertEqual(result["result"], "complete")
        self.assertEqual(len(result["resource_periods"]), 6)
        self.assertEqual(result["dependencies"][0]["status"], "satisfied")
        self.assertEqual(result["work_items"][1]["planned_completion_period"], "P2")

    def test_handoffs_name_all_proven_blockers_at_each_successor_start(self):
        plan = fixture()
        plan["resources"][0]["available_hours"]["P2"] = "3"
        plan["resources"].append({**plan["resources"][1], "id": "reviewer"})
        plan["work_items"][0].update(due_period="P3", required_hours={"maker": "2", "checker": None, "reviewer": "1"})
        plan["work_items"].append({**plan["work_items"][1], "id": "later", "due_period": "P3"})
        assignments = plan["allocations"]
        assignments[0]["hours"] = "1"
        assignments[1]["period"] = "P2"
        assignments.extend([
            {"work_item": "first", "resource": "reviewer", "period": "P1", "hours": "1"},
            {"work_item": "first", "resource": "reviewer", "period": "P3", "hours": "1"},
            {"work_item": "later", "resource": "maker", "period": "P3", "hours": "2"},
            {"work_item": "first", "resource": "maker", "period": "P2", "hours": "1"},
        ])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plan.json"
            def check(blockers, later_blockers):
                data = json.dumps(plan).encode()
                path.write_bytes(data)
                run = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
                                      "capacity", str(path)], capture_output=True, text=True)
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertEqual(path.read_bytes(), data)
                report = json.loads(run.stdout)
                self.assertEqual(report["summary"]["dependency_conflicts"], bool(blockers) + bool(later_blockers))
                for edge, expected in zip(report["dependencies"], [blockers, later_blockers], strict=True):
                    self.assertEqual(edge["status"], "conflict" if expected else "unknown")
                    self.assertEqual(edge.get("blocking_resources", []), expected)

            check(["maker", "checker"], [])
            assignments[1]["period"] = "P1"
            check(["maker"], [])
            assignments.pop()
            check(["maker"], ["maker"])
            assignments[0]["hours"] = "2"
            check([], [])
            assignments.pop(1)
            check(["checker"], ["checker"])
            assignments.pop(1)
            edge = evaluate(plan)["dependencies"][0]
            self.assertEqual(edge["status"], "not_scheduled")
            self.assertNotIn("blocking_resources", edge)

    def test_shared_load_overload_and_zero_capacity(self):
        plan = fixture()
        plan["work_items"][1]["depends_on"] = []
        plan["allocations"][2]["period"] = "P1"
        result = evaluate(plan)
        self.assertEqual(result["bottlenecks"][0]["overload_hours"], Decimal("2"))
        self.assertEqual({w["work_item"] for w in result["bottlenecks"][0]["work_items"]}, {"first", "next"})
        plan["resources"][0]["available_hours"]["P1"] = "0"
        self.assertEqual(evaluate(plan)["bottlenecks"][0]["overload_hours"], Decimal("4"))

    def test_exact_fractional_hours_and_excess_consume_capacity(self):
        plan = fixture()
        plan["work_items"][1]["required_hours"]["maker"] = "0.3"
        plan["resources"][0]["available_hours"]["P2"] = "0.1"
        plan["resources"][0]["available_hours"]["P3"] = "0.2"
        plan["allocations"][2]["hours"] = "0.1"
        plan["allocations"].append({"work_item": "next", "resource": "maker", "period": "P3", "hours": "0.2"})
        result = evaluate(plan)
        self.assertEqual(result["bottlenecks"], [])
        self.assertEqual(result["work_items"][1]["effort"][0]["planned_hours"], Decimal("0.3"))
        self.assertEqual(result["work_items"][1]["effort_status"], "covered")
        self.assertEqual(result["work_items"][1]["due_status"], "missed")
        plan["allocations"][3]["hours"] = "0.4"
        result = evaluate(plan)
        self.assertEqual(result["bottlenecks"][0]["overload_hours"], Decimal("0.2"))
        self.assertEqual(result["work_items"][1]["effort"][0]["excess_planned_hours"], Decimal("0.2"))

    def test_deadline_checks_all_required_resources(self):
        plan = fixture()
        plan["allocations"][1]["period"] = "P3"
        result = evaluate(plan)
        self.assertEqual(result["work_items"][0]["planned_completion_period"], "P3")
        self.assertEqual(result["work_items"][0]["due_status"], "missed")
        self.assertEqual(result["dependencies"][0]["status"], "conflict")

    def test_same_period_dependency_and_early_partial_work_are_conflicts(self):
        plan = fixture()
        plan["allocations"][2]["period"] = "P1"
        self.assertEqual(evaluate(plan)["dependencies"][0]["status"], "conflict")
        plan["allocations"][2]["hours"] = "0.01"
        plan["allocations"].append({"work_item": "next", "resource": "maker", "period": "P2", "hours": "1.99"})
        self.assertEqual(evaluate(plan)["dependencies"][0]["status"], "conflict")

    def test_uncovered_predecessor_blocks_allocated_successor(self):
        plan = fixture()
        plan["allocations"][0]["hours"] = "1"
        result = evaluate(plan)
        self.assertEqual(result["summary"]["uncovered_work_items"], ["first"])
        self.assertIsNone(result["work_items"][0]["planned_completion_period"])
        self.assertEqual(result["dependencies"][0]["status"], "conflict")

    def test_no_allocations_exposes_work_instead_of_certifying_plan(self):
        plan = fixture()
        plan["allocations"] = []
        result = evaluate(plan)
        self.assertEqual(result["assessment"], "conflicts_found")
        self.assertEqual(result["summary"]["uncovered_work_items"], ["first", "next"])
        self.assertEqual(result["dependencies"][0]["status"], "not_scheduled")

    def test_unknown_capacity_keeps_known_load_and_null_headroom(self):
        plan = fixture()
        plan["resources"][0]["available_hours"]["P1"] = None
        result = evaluate(plan)
        self.assertEqual(result["result"], "incomplete")
        self.assertEqual(result["assessment"], "unknown")
        self.assertEqual(result["resource_periods"][0]["planned_hours"], Decimal("2"))
        self.assertIsNone(result["resource_periods"][0]["overload_hours"])

    def test_unknown_effort_makes_completion_and_dependency_unknown(self):
        plan = fixture()
        plan["work_items"][0]["required_hours"]["maker"] = None
        result = evaluate(plan)
        self.assertEqual(result["work_items"][0]["effort_status"], "unknown")
        self.assertIsNone(result["work_items"][0]["planned_completion_period"])
        self.assertEqual(result["dependencies"][0]["status"], "unknown")

    def test_dependency_cli_keeps_a_known_ordering_conflict_with_unknown_predecessor_effort(self):
        plan = fixture()
        plan["work_items"][0]["due_period"] = "P3"
        plan["work_items"][0]["required_hours"]["maker"] = None
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plan.json"
            for period, expected in (("P3", "conflict"), ("P2", "conflict"), ("P1", "unknown")):
                with self.subTest(period=period):
                    plan["allocations"][1]["period"] = period
                    path.write_text(json.dumps(plan))
                    result = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
                                             "capacity", str(path)], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertIsNone(report["work_items"][0]["planned_completion_period"])
                    self.assertEqual(report["dependencies"][0]["status"], expected)
                    self.assertEqual(report["summary"]["dependency_conflicts"], int(expected == "conflict"))
                    self.assertEqual(report["assessment"], "conflicts_found" if expected == "conflict" else "unknown")
                    self.assertEqual(json.loads(path.read_text()), plan)

    def test_unknown_positive_effort_still_needs_time_before_the_deadline_and_successor(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plan.json"
            for start, due, expected_due, dependency in (
                (None, "P1", "missed", "conflict"),
                ("P3", "P1", "missed", "conflict"),
                ("P2", "P2", "unknown", "conflict"),
                ("P1", "P1", "unknown", "unknown"),
            ):
                with self.subTest(start=start, due=due):
                    plan = fixture()
                    plan["work_items"][0]["required_hours"]["checker"] = None
                    plan["work_items"][0]["due_period"] = due
                    if start is None:
                        plan["allocations"].pop(1)
                    else:
                        plan["allocations"][1].update(period=start, hours="0.000001")
                    data = json.dumps(plan).encode()
                    path.write_bytes(data)
                    run = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
                                          "capacity", str(path)], capture_output=True, text=True)
                    self.assertEqual(run.returncode, 2, run.stderr)
                    self.assertEqual(path.read_bytes(), data)
                    report = json.loads(run.stdout)
                    task = report["work_items"][0]
                    self.assertEqual(task["due_status"], expected_due)
                    self.assertEqual(task["effort_status"], "uncovered" if start is None else "unknown")
                    self.assertIsNone(task["planned_completion_period"])
                    for key in ("shortfall_by_due_hours", "required_hours_planned_late", "uncovered_hours"):
                        self.assertIsNone(task["effort"][1][key])
                    self.assertEqual(report["summary"]["missed_due_work_items"], ["first"] if expected_due == "missed" else [])
                    self.assertEqual(report["dependencies"][0]["status"], dependency)
                    self.assertEqual(report["assessment"], "conflicts_found" if dependency == "conflict" else "unknown")

    def test_known_conflict_survives_other_unknown_inputs(self):
        plan = fixture()
        plan["work_items"][0]["required_hours"]["maker"] = None
        plan["allocations"][1]["hours"] = "0.5"
        result = evaluate(plan)
        self.assertEqual(result["result"], "incomplete")
        self.assertEqual(result["assessment"], "conflicts_found")
        self.assertEqual(result["work_items"][0]["due_status"], "missed")
        self.assertEqual(result["dependencies"][0]["status"], "conflict")

    def test_order_is_supplied_not_alphabetic(self):
        plan = fixture()
        plan["periods"] = ["P3", "P1", "P2"]
        plan["work_items"][0]["due_period"] = "P3"
        self.assertEqual(evaluate(plan)["work_items"][0]["due_status"], "missed")

    def test_missing_period_and_duplicate_allocations_fail(self):
        for change in [lambda p: p["resources"][0]["available_hours"].pop("P3"),
                       lambda p: p["allocations"].append(dict(p["allocations"][0])),
                       lambda p: p["periods"].append("p1")]:
            plan = fixture()
            change(plan)
            with self.assertRaises(ValueError):
                evaluate(plan)

    def test_cycles_missing_edges_and_unrequired_resources_fail(self):
        for change in [lambda p: p["work_items"][0]["depends_on"].append("next"),
                       lambda p: p["work_items"][0]["depends_on"].append("absent"),
                       lambda p: p["work_items"][0]["depends_on"].append("first"),
                       lambda p: p["work_items"][1]["depends_on"].append("first"),
                       lambda p: p["allocations"][2].update(resource="checker")]:
            plan = fixture()
            change(plan)
            with self.assertRaises(ValueError):
                evaluate(plan)

    def test_invalid_hours_are_not_coerced(self):
        for value in [0, True, "-1", "NaN", "1e2", "0.0000001", "1000000000000", " 1", "01", {}, []]:
            plan = fixture()
            plan["resources"][0]["available_hours"]["P1"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                evaluate(plan)
        for value in [None, "0"]:
            plan = fixture()
            plan["allocations"][0]["hours"] = value
            with self.assertRaises(ValueError):
                evaluate(plan)

    def test_strict_schema_and_reference_types_fail_cleanly(self):
        for change in [lambda p: p.update(schema_version=True), lambda p: p.update(unknown=1),
                       lambda p: p["work_items"][0].update(due_period=[]),
                       lambda p: p["allocations"][0].update(period={}),
                       lambda p: p["work_items"][0].update(owner="\n"),
                       lambda p: p["resources"].append(p["resources"][0])]:
            plan = fixture()
            change(plan)
            with self.assertRaises(ValueError):
                evaluate(plan)
        with self.assertRaises(ValueError):
            parse_plan(b'{"schema_version":1,"schema_version":1}')
        with self.assertRaises(ValueError):
            parse_plan(b"[" * 2000 + b"]" * 2000)

    def test_limits_are_enforced(self):
        for field, value in [("periods", ["P"] * 121), ("resources", [{}] * 51),
                             ("work_items", [{}] * 501), ("allocations", [{}] * 20001)]:
            plan = fixture()
            plan[field] = value
            with self.assertRaises(ValueError):
                evaluate(plan)

    def capacity_cli(self, value, *options):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "plan.json"
            data = json.dumps(value).encode()
            path.write_bytes(data)
            run = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"),
                                  "capacity", str(path), *options], capture_output=True)
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(run.stderr, b"")
            return run.returncode, run.stdout

    def test_conflict_exit_code_preserves_report_and_default_status(self):
        for missing, conflict in ((False, False), (False, True), (True, False), (True, True)):
            plan = fixture()
            if missing:
                plan["resources"][1]["available_hours"]["P3"] = None
            if conflict:
                plan["resources"][0]["available_hours"]["P2"] = "1"
            code, output = self.capacity_cli(plan)
            self.assertEqual(code, 2 if missing else 0)
            self.assertEqual(self.capacity_cli(plan, "--fail-on-conflict"), (3 if conflict else code, output))
        self.assertEqual(self.capacity_cli({}, "--fail-on-conflict"), self.capacity_cli({}))

    def test_trim_preview_preserves_completion_and_does_not_borrow_future_excess(self):
        plan = fixture()
        plan["allocations"][-1]["hours"] = "2.000001"
        plan["allocations"].insert(0, {**plan["allocations"][-1], "period": "P3", "hours": "4"})
        plan["resources"][0]["available_hours"]["P2"] = "1"
        plan["resources"][0]["available_hours"]["P3"] = None
        default = json.loads(self.capacity_cli(plan)[1])
        code, raw = self.capacity_cli(plan, "--trim-preview", "--fail-on-conflict")
        self.assertEqual(code, 3)
        result = json.loads(raw)
        rows = result.pop("trim_preview")
        self.assertEqual(default, result)
        self.assertEqual(rows, [
            {"resource": "maker", "period": "P2", "excess_hours": "0.000001",
             "remaining_overload_hours": "1", "reductions": [{"work_item": "next", "hours": "0.000001"}]},
            {"resource": "maker", "period": "P3", "excess_hours": "4",
             "remaining_overload_hours": None, "reductions": [{"work_item": "next", "hours": "4"}]}])
        plan["work_items"][1]["required_hours"]["maker"] = None
        self.assertEqual(json.loads(self.capacity_cli(plan, "--trim-preview")[1])["trim_preview"], [])

    def test_trim_preview_aggregates_only_hours_beyond_each_requirement(self):
        plan = fixture()
        plan["allocations"][0]["hours"] = "3"
        plan["allocations"].append({**plan["allocations"][0], "work_item": "other", "hours": "2"})
        plan["work_items"].append({**plan["work_items"][0], "id": "other", "required_hours": {"maker": "1"}})
        preview = json.loads(self.capacity_cli(plan, "--trim-preview")[1])["trim_preview"]
        self.assertEqual(len(preview), 1)
        self.assertEqual(preview[0]["remaining_overload_hours"], "1")
        self.assertEqual(preview[0]["reductions"], [{"work_item": key, "hours": "1"} for key in ("first", "other")])

    def test_file_hash_read_only_cli_and_exit_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "plan.json"
            plan = fixture()
            for code, expected in [(0, "complete"), (2, "incomplete"), (1, "error")]:
                if code == 2:
                    plan["resources"][0]["available_hours"]["P1"] = None
                elif code == 1:
                    plan["schema_version"] = 9
                data = json.dumps(plan).encode()
                path.write_bytes(data)
                run = subprocess.run([sys.executable, "-B", str(ROOT / "Blitz/setup/company.py"), "capacity", str(path)],
                                     text=True, capture_output=True)
                self.assertEqual(run.returncode, code, run.stderr + run.stdout)
                self.assertEqual(json.loads(run.stdout)["result"], expected)
                self.assertEqual(path.read_bytes(), data)
                if code == 0:
                    self.assertEqual(assess(path)["input_sha256"], hashlib.sha256(data).hexdigest())

    def test_shortfall_splits_late_and_unscheduled_effort_without_excess(self):
        for required, later, shortfall, late, missing in (
            ("2", "0.5", "0", "0", "0"),
            ("2.25", "0.5", "0.25", "0.25", "0"),
            ("3", "0.5", "1", "0.5", "0.5"),
            ("3", None, "1", "0", "1"),
            (None, "0.5", None, None, None),
        ):
            with self.subTest(required=required, later=later):
                plan = fixture()
                plan["work_items"][1]["required_hours"]["maker"] = required
                if later:
                    plan["allocations"].append({"work_item": "next", "resource": "maker", "period": "P3", "hours": later})
                row = evaluate(plan)["work_items"][1]["effort"][0]
                self.assertEqual((row["shortfall_by_due_hours"], row["required_hours_planned_late"], row["uncovered_hours"]),
                                 tuple(Decimal(value) if value is not None else None for value in (shortfall, late, missing)))

    def test_packaged_example_identifies_overload_and_late_delivery(self):
        result = assess(ROOT / "Blitz/examples/company/delivery-plan.json")
        self.assertEqual(result["bottlenecks"][0]["overload_hours"], Decimal("3"))
        self.assertEqual(result["summary"]["missed_due_work_items"], ["delivery"])
        self.assertEqual(result["summary"]["dependency_conflicts"], 0)
        analyst = result["work_items"][1]["effort"][0]
        self.assertEqual(analyst["shortfall_by_due_hours"], Decimal("2"))
        self.assertEqual(analyst["required_hours_planned_late"], Decimal("2"))
        self.assertEqual(analyst["uncovered_hours"], Decimal("0"))


if __name__ == "__main__":
    unittest.main()
