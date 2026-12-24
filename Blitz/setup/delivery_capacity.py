"""Assess a supplied delivery plan without allocating resources or adopting it."""

from collections import deque
from decimal import Decimal, localcontext
import hashlib
import json
import re

from company import read_local, valid_label
from verify_archive import require

LIMITS = [
    "Calculated from supplied, unverified hours; no staffing, scheduling, spending or commitment is authorized.",
    "Deadline totals compare cumulative requirements with all hours through each due period. Passing that test does not establish a feasible schedule.",
    "Earliest possible completion ignores competing work and assumes favorable unknowns. Only an impossible deadline rules out a fit.",
    "Periods follow the supplied order. Hours must be comparable within each resource; resources are not interchangeable.",
    "Dependencies require predecessor effort to be fully allocated in an earlier period. Same-period handoffs are not assumed.",
    "Planned completion is conditional on the allocations being delivered; acceptance, quality, leave and support must be accounted for by the owner.",
    "Period totals do not model intraperiod timing, indivisible shifts or tasks, parallelism limits, or resources outside this plan.",
    "Null means unknown. Capacity must be net of obligations outside the plan; no unused hours carry between periods.",
    "Input files are read only. This is neither an adopted resource plan nor a business-readiness decision.",
]


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate capacity JSON key: " + key)
        result[key] = value
    return result


def _fields(value, fields, label):
    require(isinstance(value, dict) and set(value) == set(fields),
            label + " has missing or unsupported fields")


def _identifier(value, field):
    require(isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value),
            field + " must be a lowercase identifier of 1 to 64 characters")
    return value


def _hours(value, field, *, unknown=False, positive=False):
    if unknown and value is None:
        return None
    require(isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,6})?", value),
            field + " must be a nonnegative decimal string with at most 12 integer and 6 fractional digits"
            + (", or null for unknown" if unknown else ""))
    number = Decimal(value)
    require(not positive or number > 0, field + " must be positive")
    return number


def parse_plan(data):
    try:
        plan = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_object)
    except RecursionError as exc:
        raise ValueError("capacity JSON nesting is too deep") from exc
    _fields(plan, {"schema_version", "periods", "resources", "work_items", "allocations"}, "capacity plan")
    require(type(plan["schema_version"]) is int and plan["schema_version"] == 1, "unsupported capacity schema_version")
    periods = plan["periods"]
    require(isinstance(periods, list) and 1 <= len(periods) <= 120, "provide 1 to 120 periods")
    periods = [valid_label(value, "period") for value in periods]
    require(len({p.casefold() for p in periods}) == len(periods), "duplicate capacity period")
    resources = plan["resources"]
    require(isinstance(resources, list) and 1 <= len(resources) <= 50, "provide 1 to 50 resources")
    parsed_resources = {}
    for resource in resources:
        _fields(resource, {"id", "name", "available_hours"}, "resource")
        identifier = _identifier(resource["id"], "resource id")
        require(identifier not in parsed_resources, "duplicate resource id: " + identifier)
        _fields(resource["available_hours"], periods, identifier + " available_hours")
        parsed_resources[identifier] = {
            "id": identifier, "name": valid_label(resource["name"], "resource name"),
            "available_hours": {p: _hours(resource["available_hours"][p], identifier + " availability", unknown=True)
                                for p in periods},
        }
    work = plan["work_items"]
    require(isinstance(work, list) and 1 <= len(work) <= 500, "provide 1 to 500 work_items")
    parsed_work = {}
    for item in work:
        _fields(item, {"id", "name", "owner", "due_period", "depends_on", "required_hours"}, "work item")
        identifier = _identifier(item["id"], "work item id")
        require(identifier not in parsed_work, "duplicate work item id: " + identifier)
        require(isinstance(item["due_period"], str) and item["due_period"] in periods, identifier + ": unknown due_period")
        dependencies = item["depends_on"]
        require(isinstance(dependencies, list) and len(dependencies) <= 500, "depends_on must be a list of at most 500 ids")
        dependencies = [_identifier(d, "dependency") for d in dependencies]
        require(len(set(dependencies)) == len(dependencies), identifier + ": duplicate dependency")
        effort = item["required_hours"]
        require(isinstance(effort, dict) and effort and set(effort) <= set(parsed_resources),
                identifier + ": required_hours must name at least one known resource")
        parsed_work[identifier] = {
            "id": identifier, "name": valid_label(item["name"], "work item name"),
            "owner": valid_label(item["owner"], "work item owner"),
            "due_period": item["due_period"], "depends_on": dependencies,
            "required_hours": {r: _hours(value, identifier + " effort", unknown=True, positive=True)
                               for r, value in effort.items()},
        }
    # Iterative graph validation avoids recursion limits and never silently drops an edge.
    children = {identifier: [] for identifier in parsed_work}
    remaining = {}
    for identifier, item in parsed_work.items():
        remaining[identifier] = len(item["depends_on"])
        for dependency in item["depends_on"]:
            require(dependency in parsed_work, identifier + ": unknown dependency " + dependency)
            children[dependency].append(identifier)
    ready = deque(identifier for identifier, count in remaining.items() if not count)
    order = []
    while ready:
        identifier = ready.popleft()
        order.append(identifier)
        for child in children[identifier]:
            remaining[child] -= 1
            if not remaining[child]:
                ready.append(child)
    require(len(order) == len(parsed_work), "work dependency graph contains a cycle")
    allocations = plan["allocations"]
    require(isinstance(allocations, list) and len(allocations) <= 20000, "provide at most 20000 allocations")
    parsed_allocations, seen = [], set()
    for allocation in allocations:
        _fields(allocation, {"work_item", "resource", "period", "hours"}, "allocation")
        work_id = _identifier(allocation["work_item"], "allocation work_item")
        resource_id = _identifier(allocation["resource"], "allocation resource")
        period = allocation["period"]
        require(work_id in parsed_work, "allocation names an unknown work item")
        require(resource_id in parsed_work[work_id]["required_hours"], "allocation resource is not required by this work item")
        require(isinstance(period, str) and period in periods, "allocation names an unknown period")
        key = (work_id, resource_id, period)
        require(key not in seen, "duplicate allocation for work item, resource and period")
        seen.add(key)
        parsed_allocations.append({"work_item": work_id, "resource": resource_id, "period": period,
                                   "hours": _hours(allocation["hours"], "allocation hours", positive=True)})
    return {"periods": periods, "resources": parsed_resources,
            "work_items": parsed_work, "dependency_order": order, "allocations": parsed_allocations}


def _optimistic_finishes(periods, resources, work, order, floor=None):
    """Lower bounds only. Give each item all capacity after its earliest handoff."""
    finish = {}
    for identifier in order:
        item = work[identifier]
        start = 1 + max((finish[p] for p in item["depends_on"]), default=-1)
        bounds = []
        for resource, required in item["required_hours"].items():
            total = Decimal(0)
            for index in range(start, len(periods)):
                hours = resources[resource]["available_hours"][periods[index]]
                if hours is None:  # The missing capacity could cover all remaining effort.
                    break
                total += hours
                if (total > 0 if required is None else total >= required):
                    break
            else:
                index = len(periods)
            bounds.append(index)
        finish[identifier] = max(max(bounds), floor.get(identifier, -1) if floor else -1)
    return finish


def _deadline_capacity(periods, resources, work):
    """Bound deadline pressure independently of the draft allocations."""
    due = {}
    for identifier, item in work.items():
        for resource, hours in item["required_hours"].items():
            due.setdefault((item["due_period"], resource), []).append((identifier, hours))
    rows = []
    for resource, details in resources.items():
        available, required, unknown = Decimal(0), Decimal(0), 0
        for period in periods:
            hours = details["available_hours"][period]
            available = None if available is None or hours is None else available + hours
            items = due.get((period, resource))
            if not items:
                continue
            for _, amount in items:
                if amount is None:
                    unknown += 1
                else:
                    required += amount
            excess = None if available is None else max(Decimal(0), required - available)
            status = "unknown"
            if available is not None:
                # A missing estimate still describes a strictly positive requirement.
                if required > available or (required == available and unknown):
                    status = "insufficient"
                elif not unknown:
                    status = "within_total_hours"
            rows.append({
                "resource": resource, "through_period": period,
                "work_items_due_this_period": [identifier for identifier, _ in items],
                "known_required_hours": required, "unknown_requirements": unknown,
                "available_hours": available, "known_hours_over_capacity": excess, "status": status,
            })
    return rows


def _handoff_shortfalls(periods, resources, work, positions, optimistic):
    """Find shared demand forced into a window after a predecessor finishes."""
    due = {}
    for identifier, item in work.items():
        start = 1 + max((optimistic[p] for p in item["depends_on"]), default=-1)
        end = positions[item["due_period"]]
        # The prefix check covers unrestricted starts. A task with no
        # possible period already has its own impossible-deadline flag.
        if 0 < start <= end:
            for resource, amount in item["required_hours"].items():
                due.setdefault((resource, end), []).append((start, identifier, amount))

    rows = []
    for resource, details in resources.items():
        by_start = [[] for _ in periods]
        for end, period in enumerate(periods):
            added = due.get((resource, end))
            if not added:
                continue
            for start, identifier, amount in added:
                by_start[start].append((identifier, amount))
            # Grow the window backwards. All tasks counted here are due by
            # its end and cannot start before its beginning, even in isolation.
            available, required, unknown = Decimal(0), Decimal(0), 0
            identifiers, best = [], None
            latest_new_start = max(start for start, _, _ in added)
            for start in range(end, 0, -1):
                hours = details["available_hours"][periods[start]]
                if hours is None:
                    break
                available += hours
                if not by_start[start]:
                    continue
                for identifier, amount in by_start[start]:
                    identifiers.append(identifier)
                    if amount is None:
                        unknown += 1
                    else:
                        required += amount
                if len(identifiers) < 2 or start > latest_new_start:
                    continue
                gap = required - available
                if gap > 0 or (gap == 0 and unknown):
                    if best is None or gap > best["known_hours_over_capacity"]:
                        best = {"resource": resource, "from_period": periods[start], "through_period": period,
                                "work_items": sorted(identifiers), "known_required_hours": required,
                                "unknown_requirements": unknown, "available_hours": available,
                                "known_hours_over_capacity": gap}
            if best is not None:
                rows.append(best)
    return rows


def calculate_plan(plan, input_sha256):
    """Assess parsed data, preserving it and using exact fixed-point hours."""
    periods, resources, work = (plan[key] for key in ("periods", "resources", "work_items"))
    positions = {period: index for index, period in enumerate(periods)}
    loads = {(p, r): Decimal(0) for p in periods for r in resources}
    contributors = {(p, r): [] for p in periods for r in resources}
    assigned = {identifier: {} for identifier in work}
    last_known_completion, earliest_finish = {}, {}
    unknowns, resource_periods, work_results, dependencies = [], [], [], []
    with localcontext() as context:
        context.prec = 64
        optimistic = _optimistic_finishes(periods, resources, work, plan["dependency_order"])
        deadlines = _deadline_capacity(periods, resources, work)
        shortfalls = _handoff_shortfalls(periods, resources, work, positions, optimistic)
        for allocation in plan["allocations"]:
            identifier, r, p, hours = (allocation[k] for k in ("work_item", "resource", "period", "hours"))
            loads[p, r] += hours
            contributors[p, r].append({"work_item": identifier, "hours": hours})
            assigned[identifier][r, p] = hours
        for p in periods:
            for r, resource in resources.items():
                available, planned = resource["available_hours"][p], loads[p, r]
                if available is None:
                    unknowns.append({"kind": "available_hours", "resource": r, "period": p})
                headroom = available - planned if available is not None else None
                resource_periods.append({
                    "period": p, "resource": r, "resource_name": resource["name"],
                    "available_hours": available, "planned_hours": planned,
                    "headroom_hours": headroom,
                    "overload_hours": max(-headroom, Decimal(0)) if headroom is not None else None,
                    "work_items": contributors[p, r],
                })
        for identifier, item in work.items():
            effort_rows, completion_indexes, due_checks = [], [], []
            earliest_finish[identifier] = {}
            for r, required in item["required_hours"].items():
                total, by_due, completion = Decimal(0), Decimal(0), None
                first_allocation = None
                for index, p in enumerate(periods):
                    total += assigned[identifier].get((r, p), Decimal(0))
                    if total and first_allocation is None:
                        first_allocation = index
                    if index <= positions[item["due_period"]]:
                        by_due = total
                    if required is not None and completion is None and total >= required:
                        completion = index
                if required is None:
                    unknowns.append({"kind": "required_hours", "work_item": identifier, "resource": r})
                # Positive unknown effort cannot finish before its first allocation.
                # None means no possible completion in this plan.
                earliest_finish[identifier][r] = first_allocation if required is None else completion
                completion_indexes.append(completion)
                shortfall = max(required - by_due, Decimal(0)) if required is not None else None
                uncovered = max(required - total, Decimal(0)) if required is not None else None
                if required is None:
                    due_checks.append(None if by_due else False)
                else:
                    due_checks.append(shortfall == 0)
                effort_rows.append({
                    "resource": r, "required_hours": required, "planned_hours": total,
                    "planned_by_due_hours": by_due,
                    "shortfall_by_due_hours": shortfall,
                    "required_hours_planned_late": shortfall - uncovered if required is not None else None,
                    "uncovered_hours": uncovered,
                    "excess_planned_hours": max(total - required, Decimal(0)) if required is not None else None,
                })
            first = min((positions[p] for _, p in assigned[identifier]), default=None)
            # The last known requirement to finish bounds when the whole item could finish.
            last_known_completion[identifier] = max((i for i in completion_indexes if i is not None), default=None)
            complete = last_known_completion[identifier] if None not in completion_indexes else None
            known_gap = any(row["planned_hours"] == 0 or (row["uncovered_hours"] or 0) > 0 for row in effort_rows)
            bound = optimistic[identifier]
            work_results.append({
                "earliest_possible_completion": periods[bound] if bound < len(periods) else None,
                "deadline_impossible": bound > positions[item["due_period"]],
                "id": identifier, "name": item["name"], "owner": item["owner"], "due_period": item["due_period"],
                "first_planned_period": periods[first] if first is not None else None,
                "planned_completion_period": periods[complete] if complete is not None else None,
                "effort_status": "uncovered" if known_gap else "unknown" if None in completion_indexes else "covered",
                "due_status": "missed" if False in due_checks else "unknown" if None in due_checks else "within_due_period",
                "effort": effort_rows,
            })
        result_by_id = {item["id"]: item for item in work_results}
        for identifier, item in work.items():
            first = result_by_id[identifier]["first_planned_period"]
            for predecessor in item["depends_on"]:
                prior = result_by_id[predecessor]
                finish = prior["planned_completion_period"]
                blockers = [] if first is None else [
                    resource for resource, bound in earliest_finish[predecessor].items()
                    if bound is None or positions[first] <= bound
                ]
                if first is None:
                    status, reason = "not_scheduled", "dependent work has no allocation"
                elif prior["effort_status"] == "uncovered":
                    status, reason = "conflict", "predecessor effort is not fully allocated within the horizon"
                elif last_known_completion[predecessor] is not None and positions[first] <= last_known_completion[predecessor]:
                    status = "conflict"
                    reason = ("a known predecessor requirement completes in or after the dependent start period"
                              if finish is None else "dependent work must start in a period after predecessor completion")
                elif blockers:
                    status, reason = "conflict", "a required predecessor resource has no hours before the dependent start"
                elif finish is None:
                    status, reason = "unknown", "predecessor completion depends on unknown effort"
                else:
                    status, reason = "satisfied", "predecessor effort is allocated in earlier periods"
                edge = {"work_item": identifier, "predecessor": predecessor, "status": status, "reason": reason}
                if blockers:
                    edge["blocking_resources"] = blockers
                dependencies.append(edge)
    bottlenecks = [row for row in resource_periods if row["overload_hours"] is not None and row["overload_hours"] > 0]
    uncovered = [item["id"] for item in work_results if item["effort_status"] == "uncovered"]
    missed = [item["id"] for item in work_results if item["due_status"] == "missed"]
    dependency_conflicts = [edge for edge in dependencies if edge["status"] == "conflict"]
    conflicts = bool(bottlenecks or shortfalls or uncovered or missed or dependency_conflicts
                     or any(item["deadline_impossible"] for item in work_results)
                     or any(row["status"] == "insufficient" for row in deadlines))
    return {
        "schema_version": 1, "result": "incomplete" if unknowns else "complete",
        "assessment": "conflicts_found" if conflicts else "unknown" if unknowns else "within_supplied_limits",
        "evidence_status": "calculated_from_supplied_unverified_inputs", "input_sha256": input_sha256,
        "period_order": "as_supplied", "periods": periods,
        "summary": {"resource_count": len(resources), "work_item_count": len(work),
                    "overloaded_resource_periods": len(bottlenecks), "uncovered_work_items": uncovered,
                    "missed_due_work_items": missed, "dependency_conflicts": len(dependency_conflicts),
                    "unknown_input_count": len(unknowns)},
        "deadline_capacity": deadlines, "handoff_shortfalls": shortfalls,
        "bottlenecks": bottlenecks, "resource_periods": resource_periods,
        "work_items": work_results, "dependencies": dependencies, "unknown_inputs": unknowns,
        "limits": LIMITS,
    }


def trim_preview(report):
    """Keep the earliest required hours for each work item and resource."""
    remaining = {(item["id"], row["resource"]): row["required_hours"]
                 for item in report["work_items"] for row in item["effort"]}
    rows = []
    # resource_periods follows the plan's chronology, regardless of allocation order.
    with localcontext() as context:
        context.prec = 64
        for period in report["resource_periods"]:
            reductions = []
            for allocation in period["work_items"]:
                key = (allocation["work_item"], period["resource"])
                if remaining[key] is None:
                    continue
                kept = min(remaining[key], allocation["hours"])
                remaining[key] -= kept
                excess = allocation["hours"] - kept
                if excess:
                    reductions.append({"work_item": key[0], "hours": excess.normalize()})
            if reductions:
                total = sum(row["hours"] for row in reductions)
                overload = period["overload_hours"]
                rows.append({"resource": period["resource"], "period": period["period"],
                             "excess_hours": total.normalize(), "reductions": reductions,
                             "remaining_overload_hours": (max(Decimal(0), overload - total).normalize()
                                                          if overload is not None else None)})
    return rows


def delay_preview(plan, report, delays):
    """Apply all floors to the same dependency graph, independent of CLI order."""
    periods = plan["periods"]
    positions = {value: index for index, value in enumerate(periods)}
    original = {item["id"]: item for item in report["work_items"]}
    floors = {}
    for identifier, period in delays:
        require(identifier in original, "unknown work item for delay")
        require(identifier not in floors, "duplicate work item for delay")
        require(period in periods, "unknown period for delay")
        earliest = original[identifier]["earliest_possible_completion"]
        require(earliest is not None and positions[period] > positions[earliest],
                "choose a period later than the earliest possible completion")
        floors[identifier] = positions[period]
    with localcontext() as context:
        context.prec = 64
        shifted = _optimistic_finishes(periods, plan["resources"], plan["work_items"],
                                       plan["dependency_order"], floors)
    affected = []
    for key in plan["dependency_order"]:
        item = original[key]
        bound = shifted[key]
        after = periods[bound] if bound < len(periods) else None
        if after != item["earliest_possible_completion"]:
            affected.append({"work_item": key, "before": item["earliest_possible_completion"],
                             "after": after, "due_period": item["due_period"],
                             "newly_impossible": not item["deadline_impossible"] and bound > positions[item["due_period"]]})
    constraints = [{"work_item": key, "not_before": periods[floors[key]]} for key in sorted(floors)]
    target = constraints[0] if len(constraints) == 1 else {"constraints": constraints}
    return {**target, "affected": affected,
            "basis": "Optimistic completion bounds only. Null means beyond the supplied periods."}


def _replace_availability(plan, changes):
    """Recalculate the plan under explicit staffing assumptions, retaining unknowns elsewhere."""
    resources = {key: {**row, "available_hours": row["available_hours"].copy()}
                 for key, row in plan["resources"].items()}
    replacements = {}
    for identifier, period, hours in changes:
        require(identifier in resources, "unknown resource for availability")
        require(period in plan["periods"], "unknown period for availability")
        require((identifier, period) not in replacements, "duplicate availability change")
        replacements[identifier, period] = _hours(hours, "availability")
        resources[identifier]["available_hours"][period] = replacements[identifier, period]
    return {**plan, "resources": resources}, replacements


def _availability_preview(staffed, report, replacements):
    revised = calculate_plan(staffed, report["input_sha256"])
    rows = []
    for before, after in zip(report["resource_periods"], revised["resource_periods"]):
        if (before["resource"], before["period"]) in replacements:
            rows.append({"resource": before["resource"], "period": before["period"],
                         "before_hours": before["available_hours"], "after_hours": after["available_hours"],
                         "before_overload": before["overload_hours"], "after_overload": after["overload_hours"]})
    changed = []
    for before, after in zip(report["work_items"], revised["work_items"]):
        if before["earliest_possible_completion"] != after["earliest_possible_completion"]:
            changed.append({"work_item": before["id"], "before": before["earliest_possible_completion"],
                            "after": after["earliest_possible_completion"], "due_period": before["due_period"],
                            "newly_impossible": after["deadline_impossible"] and not before["deadline_impossible"],
                            "no_longer_impossible": before["deadline_impossible"] and not after["deadline_impossible"]})
    return {"changes": rows, "affected": changed, "assessment": revised["assessment"],
            "unknown_inputs": revised["unknown_inputs"], "deadline_capacity": revised["deadline_capacity"],
            "handoff_shortfalls": revised["handoff_shortfalls"]}


def _move_allocations(plan, moves):
    """Take every withdrawal from the original plan before crediting destinations."""
    allocations = {(row["work_item"], row["resource"], row["period"]): dict(row) for row in plan["allocations"]}
    transfers = {}
    with localcontext() as context:
        context.prec = 64
        for item, resource, origin, target, raw in moves:
            hours = _hours(raw, "move hours", positive=True)
            require(target in plan["periods"] and origin != target, "choose a different known destination period")
            route = item, resource, origin, target
            require(route not in transfers, "duplicate allocation move")
            transfers[route] = hours
            source = item, resource, origin
            require(source in allocations and allocations[source]["hours"] >= hours,
                    "moves must draw from an existing allocation with enough hours")
            allocations[source]["hours"] -= hours
            if not allocations[source]["hours"]:
                del allocations[source]
        for (item, resource, _, target), hours in sorted(transfers.items()):
            slot = allocations.setdefault((item, resource, target), {
                "work_item": item, "resource": resource, "period": target, "hours": Decimal(0)})
            slot["hours"] += hours
            require(slot["hours"] < 10**12, "destination hours exceed the allocation limit")
    require(len(allocations) <= 20000, "move exceeds the allocation count limit")
    return {**plan, "allocations": list(allocations.values())}, transfers


def _load_changes(report, revised, cells, *, compact=False):
    changes = []
    for a, b in zip(report["resource_periods"], revised["resource_periods"], strict=True):
        if (a["resource"], a["period"]) not in cells:
            continue
        row = {"period": a["period"], "before_planned": a["planned_hours"], "after_planned": b["planned_hours"],
               "before_overload": a["overload_hours"], "after_overload": b["overload_hours"]}
        if not compact:
            row.update(resource=a["resource"], before_available=a["available_hours"], after_available=b["available_hours"])
        changes.append(row)
    return changes


def _move_preview(moved, report, transfers):
    """Check handoffs on the final allocations, including simultaneous transfers."""
    revised = calculate_plan(moved, report["input_sha256"])
    for before, after in zip(report["dependencies"], revised["dependencies"], strict=True):
        # A conflict that becomes unknown is an improvement: the missing effort was there before.
        if (before["status"], after["status"]) in (("satisfied", "conflict"), ("satisfied", "unknown"),
                                                  ("unknown", "conflict")):
            raise ValueError("move disrupts dependency from " + after["predecessor"] + " to " + after["work_item"])
    items = {item for item, _, _, _ in transfers}
    cells = {(resource, period) for _, resource, origin, target in transfers for period in (origin, target)}
    changes = _load_changes(report, revised, cells, compact=len(transfers) == 1)
    rows = [{"work_item": item, "resource": resource, "from": origin, "to": target, "hours": hours}
            for (item, resource, origin, target), hours in sorted(transfers.items())]
    work = [row for row in revised["work_items"] if row["id"] in items]
    preview = {"changes": changes, "assessment": revised["assessment"], "summary": revised["summary"],
               "dependencies": [edge for edge in revised["dependencies"]
                                if edge["work_item"] in items or edge["predecessor"] in items]}
    if len(rows) == 1:
        # Preserve the original one-transfer report.
        preview.update(rows[0], revised_work=work[0])
    else:
        preview.update(moves=rows, revised_work=work)
    return preview


def move_preview(plan, report, moves):
    moved, transfers = _move_allocations(plan, moves)
    return _move_preview(moved, report, transfers)


def availability_preview(plan, report, changes):
    staffed, replacements = _replace_availability(plan, changes)
    return _availability_preview(staffed, report, replacements)


def _combined_preview(moved, report, transfers, staffed, replacements):
    revised = calculate_plan({**moved, "resources": staffed["resources"]}, report["input_sha256"])
    cells = {(resource, period) for _, resource, origin, target in transfers for period in (origin, target)}
    return {"changes": _load_changes(report, revised, cells.union(replacements)),
            **{key: revised[key] for key in ("result", "assessment", "summary", "bottlenecks", "unknown_inputs",
                                             "deadline_capacity", "handoff_shortfalls")}}


def assess(raw_input, delay=None, availability=None, move=None):
    data = read_local(raw_input)
    plan = parse_plan(data)
    report = calculate_plan(plan, hashlib.sha256(data).hexdigest())
    if delay:
        # Retain the original single-pair Python call.
        report["delay_preview"] = delay_preview(plan, report, [delay] if isinstance(delay[0], str) else delay)
    if move:
        moved, transfers = _move_allocations(plan, move)
        report["move_preview"] = _move_preview(moved, report, transfers)
    if availability:
        staffed, replacements = _replace_availability(plan, availability)
        report["availability_preview"] = _availability_preview(staffed, report, replacements)
    if move and availability:
        report["combined_preview"] = _combined_preview(moved, report, transfers, staffed, replacements)
    return report
