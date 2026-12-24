# Assess delivery capacity

Use the local `capacity` command before agreeing the next delivery cycle. It checks a supplied plan across shared people, teams or equipment, including internal departments that do not use the commercial cash schema:

```sh
python -B Blitz/setup/company.py capacity Blitz/examples/company/delivery-plan.json
```

The synthetic example plans 11 analyst hours against 8 available in Week 2, and finishes delivery effort in Week 3 against a Week 2 due period. The report identifies both conflicts, the work contributing to each overloaded period, and the dependency checks. It preserves the supplied plan and emits JSON on standard output. It does not assign work, change a calendar, adopt a budget or authorize a commitment.

Copy the [example](../examples/company/delivery-plan.json) outside reusable source. Keep evidence for available hours, effort estimates, due periods and authority in the existing brief or resource records. This optional file is a calculation input, not an additional required company record. No currency or budget approval belongs in its hour fields.

A missing effort estimate can leave a predecessor's completion period unknown. If a known requirement already finishes in or after the dependent task's first period, the dependency still reports a conflict. If all known requirements finish earlier, each resource with unknown effort must still have some allocation before the dependent start. Without it the ordering conflicts. With it the ordering remains unresolved.

## Check a delayed handoff

Add `--delay first P2` to a plan where task `first` could finish in P1.
The preview assumes it cannot finish before P2. A successor that needs
a full period can now finish no earlier than P3. Read `delay_preview.affected`
for changed completion bounds and newly impossible deadlines. Null means
the earliest finish falls outside the supplied periods. The calculation keeps
the same favorable assumptions for unknown hours and ignores competition.
It leaves allocations, baseline assessment and exit status unchanged for
a valid request. Choose a known task and a later period in the plan.

## Check a plan in a script

Add `--fail-on-conflict` to distinguish a known conflict from a complete,
conflict-free report without parsing JSON. The report stays byte-for-byte
the same. A known conflict returns 3 even if another input is missing.
Unknown inputs alone return 2, invalid input returns 1 and a complete plan
within the supplied limits returns 0. The switch assesses the original plan.

## Preview excess hours by period

Add `--trim-preview` to see where excess allocations could be removed
while keeping each task's earliest planned completion. For each work item
and resource, the calculation keeps the earliest hours up to the stated
requirement and lists only the surplus in `trim_preview`. An unknown
requirement never yields a reduction. Each affected period shows individual
`reductions`, their total `excess_hours` and `remaining_overload_hours`
after those reductions. Unknown availability leaves the last value null.

For example, a task needs 10 hours and has 12 booked this week and 4 next
week. If this week is overloaded by 3 hours, trimming the 2 extra hours
this week still leaves a 1-hour overload. The 4 hours next week cannot
offset it. This preview never edits the plan. Verify that the stated
requirement is current before changing any allocation.

## Schema version 1

The top-level object requires exactly `schema_version`, `periods`, `resources`, `work_items` and `allocations`. Unknown fields and duplicate JSON keys are errors. Files use UTF-8, at most 2 MiB, and the same guarded local-file reader as the cash command.

| Field | Contract |
|---|---|
| `schema_version` | Integer `1` |
| `periods` | 1 to 120 unique labels, in chronological order as supplied; the command does not infer dates or sort labels |
| `resources` | 1 to 50 objects with unique `id`, descriptive `name`, and `available_hours` |
| `available_hours` | One entry for every period; a nonnegative decimal string or `null` when unknown |
| `work_items` | 1 to 500 objects with unique `id`, `name`, `owner`, `due_period`, `depends_on` and `required_hours` |
| `due_period` | One supplied period, interpreted as its end |
| `depends_on` | List of predecessor work item IDs; no duplicates, missing references or cycles |
| `required_hours` | Map of one or more resource IDs to positive decimal strings or `null` when unknown; omit resources the work does not require |
| `allocations` | Up to 20,000 objects with `work_item`, `resource`, `period` and positive decimal-string `hours`; at most one entry for each work/resource/period combination |

IDs are lowercase ASCII letters followed by lowercase letters, digits, underscores or hyphens, at most 64 characters. Names, owners and period labels use the existing 1 to 200 character label rules. Hour strings have at most 12 integer and 6 fractional digits; JSON numbers, booleans, exponent notation, negative values and nonfinite values are rejected. All sums and differences use exact decimal arithmetic. `0` is known zero availability; `null` is missing evidence. An allocation must refer to a resource required by that work item. Empty allocations are permitted and expose uncovered work.

Supply availability **net of obligations outside this plan**. Include support, rework and other shared obligations as work items when they consume this plan's capacity. Do not subtract them from availability as well. Use one stable resource ID for the same constrained pool; creating separate IDs for the same person would conceal a bottleneck. Hours cannot move between resources or periods. An equipment resource can use operating hours; all amounts for that resource must describe the same capacity unit.

## Can moving work earlier solve the problem?

In the example, moving the late two analyst hours into Week 2 would worsen an existing overload. By the end of that week, discovery, delivery and support require 6 + 10 + 3 = 19 analyst hours. Only 16 exist across the first two weeks. The plan is short by at least 3 hours even before checking the handoff between discovery and delivery.

Read `deadline_capacity` by resource and due period. Each row compares cumulative required hours through that deadline with all availability through the same period. `work_items_due_this_period` names only the new items. The totals include earlier due work, so never add gaps from different rows. Rescheduling and removing excess allocations do not change these totals.

- `insufficient` means the work cannot all fit by the named deadline with the supplied availability. `known_hours_over_capacity` is a lower bound. It can be zero when known work uses all hours and another required effort is positive but unknown.
- `unknown` preserves missing availability or unresolved effort. A missing availability makes the cumulative capacity null for that and later deadlines.
- `within_total_hours` leaves scheduling open. Dependencies, earlier deadlines and the actual allocation still matter.

## Can the work fit after the earliest handoff?

Check `handoff_shortfalls` for tasks that cannot fit together even though the cumulative hours look sufficient. Suppose two tasks both depend on a Week 1 delivery and are due in Week 2. One needs two maker hours and the other needs one. With only two hours available in Week 2, they are short by one hour even if Week 1 has spare time.

Each row names the resource, inclusive window and tasks that must fit inside it even under optimistic handoffs. For each resource and deadline, the report shows the largest proven shared gap involving a newly due task, preferring the shorter window on a tie. Tasks that cannot even start by their deadline are handled separately below. Unknown availability prevents a conclusion for that window. Unknown effort still requires positive time, so a known gap of zero with an unknown requirement means there is no room for that work. Windows may overlap. Never sum their gaps or assume an empty list proves feasibility.

Each work item's `earliest_possible_completion` is an optimistic lower bound independent of the allocations. It gives the item all of each required resource starting one period after its last predecessor could finish. A null result puts completion beyond this horizon. Unknown availability could cover all remaining work, and unknown effort could fit any positive capacity. Other items can compete for those same hours, so a false `deadline_impossible` leaves feasibility open.

For example, raise Week 1 analyst availability to 12 hours and remove the draft allocations. The 19 analyst hours fit the 20 available through Week 2. Discovery still takes at least one period. Delivery cannot use those first-week hours, so even with the whole of Week 2 to itself it needs Week 3. Its `deadline_impossible` is true.

## Read the report

`resource_periods` gives available and planned hours, signed headroom and overload for every resource/period. `bottlenecks` lists known overloads with contributing work. Unknown availability produces null headroom and overload; a complete-looking total never substitutes zero for it.

Each work item lists required, planned, planned-by-due, uncovered and excess hours for each resource. `planned_completion_period` is the first period by whose end cumulative allocations cover every known requirement; it is null if any requirement is unknown or uncovered. It is conditional on delivering those hours, including when the report separately finds an overload or dependency conflict. Excess allocations still consume capacity, but do not increase the supplied effort requirement. They may indicate that effort estimates need revision.

When a deadline slips, `shortfall_by_due_hours` shows how many required hours are missing by the deadline. It is the sum of `required_hours_planned_late` (hours scheduled after the deadline that would need to move earlier) and `uncovered_hours` (hours still missing at the end of the plan). Excess allocations do not count toward either component. All three are null for unknown effort. In the example, 8 of 10 analyst hours are scheduled by Week 2. The 2 hours in Week 3 cover the entire shortfall but arrive late.

`due_status` is `missed` if any known requirement is not covered by the due period or a required resource has no hours by then, `unknown` if unknown effort prevents a conclusion, and otherwise `within_due_period`. Every listed resource requires positive effort. With no allocation across the entire horizon, its work is uncovered even if the amount is unknown. The missing quantity remains null. A known miss remains visible even if another requirement is unknown. These statuses concern planned hours, not actual delivery or acceptance.

Dependencies are finish-to-start at period boundaries: **all allocations** for dependent work must begin in a period strictly after its predecessor's planned completion. A same-period handoff is a conflict because its timing is not evidenced at this resolution. Uncovered predecessor work is a conflict when dependent work has allocations; unknown predecessor effort leaves the check unresolved only when no conflict is already proven. A dependent work item with no allocations is `not_scheduled`, and its uncovered effort is reported separately. A satisfied edge does not override another constraint or certify the predecessor's delivery.

Each conflicting dependency lists all proven `blocking_resources` in the predecessor's requirement order. This includes uncovered requirements, known effort completed too late, and required resources with no time before the dependent start. Excess allocations after completion do not block a handoff. The conflict count still counts edges, even when several resources block the same start. Other dependency rows omit this field.

`assessment` is `conflicts_found` whenever there is a known overload, uncovered effort, missed due period or dependency conflict. Otherwise it is `unknown` when inputs are missing, or `within_supplied_limits` when the supplied plan satisfies these checks. This last result is not a readiness gate, acceptance decision or proof of operational feasibility: intraperiod concurrency, indivisible shifts, external dependencies, quality and actual execution remain outside the model. The command checks a plan without optimizing it. The deadline totals and optimistic bounds can rule out a fit before any hours are allocated.

`result` describes input completeness separately from conflicts. By default, exit **0** means all inputs are known, including when conflicts exist; exit **2** means one or more inputs are unknown; exit **1** means invalid input. Inspect `assessment`, not only the process exit code, before reviewing a commitment. `input_sha256` binds the report to the exact input bytes. Retain the report with the source revision and resolve conflicts in the owner's records; the command never changes them.

## Review simultaneous delays and changes in staffing

With the supplied delivery plan, add `--delay discovery "Week 2" --delay support "Week 3"`.
The joint preview moves discovery to Week 2 and support to Week 3. Delivery
then runs beyond the horizon. Each task may appear once. The order of the
arguments makes no difference. Single-delay reports retain their original fields.

Add `--availability analyst "Week 2" 0` to see the effect of losing the
analyst for one week. In `availability_preview` the overload rises from 3
to 11 hours. Delivery was already impossible by Week 2. Its earliest
completion now falls beyond the horizon. Repeat the flag for distinct
resource and period pairs. Each amount replaces the hours in that cell.
A null completion means beyond the horizon, and losing an impossibility
flag leaves feasibility open. Staffing and delay previews each start from
the original plan. The baseline and exit status stay unchanged.

## Preview a transfer of hours

Add `--move support analyst "Week 2" "Week 1" 2` to the example capacity command.
The analyst now has 8 and 9 hours planned. Week 2 still has one hour of overload.
The `move_preview` lists both loads, revised timing, due status and related dependencies.

Supply one work item, resource, source period, destination period and positive
hour amount. Existing destination hours are combined. The command rejects
overdraws and changes that introduce a dependency conflict or uncertainty.
A move that turns a conflict into an unknown is accepted and reported as unknown.
An unknown capacity stays unknown. The file, main assessment and conflict exit code are unchanged.

### Check several transfers together

Repeat `--move` for each transfer. For example:

```sh
python -B Blitz/setup/company.py capacity Blitz/examples/company/delivery-plan.json --move support analyst "Week 2" "Week 1" 2 --move delivery analyst "Week 3" "Week 2" 1
```

The analyst now has 8, 10 and 1 hours planned. Week 2 has 2 hours of overload.
Read `move_preview.moves` for the transfers and `move_preview.revised_work` for
the affected tasks. With one transfer, the original fields and single task remain.

Each transfer draws from the original allocation. You can split it across
destinations, but cannot move more than the original hours, repeat the same
route or reuse incoming hours. The command checks dependencies after applying
all transfers together. Argument order does not affect the result.

### Check staffing against a revised schedule

Use `--move support analyst "Week 2" "Week 1" 2 --availability analyst "Week 2" 9`
on the original example. The transfer alone leaves 1 hour of overload. Staffing
alone leaves 2. In `combined_preview`, the analyst has 9 hours planned against
9 available in Week 2. No period is overloaded, but delivery still misses its
deadline. Review the summary and deadline constraints before drawing conclusions.

The individual previews still start from the original plan. The combined
preview includes just the transfers and staffing changes. Any `--delay` preview
remains separate. Missing availability stays unknown unless explicitly supplied.
