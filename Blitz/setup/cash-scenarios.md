# Compare cash scenarios

Use the local `stress` command to inspect collections timing and cash-cost assumptions before making the next commitment:

```sh
python -B Blitz/setup/company.py stress Blitz/examples/company/service-cash.csv --scenarios Blitz/examples/company/cash-scenarios.json
```

The JSON report includes the original forecast, each scenario's complete period calculations, ending-cash differences, receipts deferred beyond the horizon, and the largest closing reserve gap. Input files remain unchanged. Nothing is saved, adopted, sent or funded by this command.

### Reconcile two saved CSV forecasts

Run `python -B Blitz/setup/company.py cash revised.csv --compare-to prior.csv` with the same period labels in the same order and the same currency. Both files use the ordinary forecast schema. The report retains the revised forecast and adds `variance` with the prior file digest, its completeness and one row per period.

Each row explains the revised close minus the prior close. The signed `impacts` include the difference between effective opening balances, increases in inflows and decreases in outflows. A 200 reduction in receipts and a 200 reduction in one-off costs show up as -200 and +200 even though the closing change is zero. A later period may carry an earlier difference in its opening balance. Avoid adding consecutive closing changes together.

`margin_change` also accounts for changes in the reserve floor. Missing amounts leave the affected comparisons null. A missing currency prevents all money comparisons for that period. Exit 2 means either forecast is incomplete. Mismatched periods, conflicting currencies or inconsistent opening balances reject the comparison with exit 1.

### Find a temporary drop

A delayed collection can leave ending cash unchanged. If the baseline closes at 2600, 2600 and 2000 and the delayed scenario closes at 2000, 2600 and 2000, both minimum balances are also 2000. The first close still falls 600 below its baseline.

Check `reserve_gap_comparison.changes` for shortfalls that the worst gap alone can hide. For example, a baseline has closing gaps of 50, 0 and 0. A delayed receipt changes the second gap to 10. The first shortfall and the largest gap stay the same, but Period 2 now appears as `new` with a baseline gap of 0 and a scenario gap of 10.

Each row compares the two closing shortfalls in the same period. A gap that reaches zero is `cleared`. A gap on both sides can become `larger` or `smaller`. Unchanged gaps are omitted. `unknown_periods` lists periods where either exact gap is missing, even if a negative closing balance proves a breach. Never add gaps across periods to estimate funding needs.

Read each scenario's `closing_cash_comparison`. It compares closes in the same period. `largest_observed_drop` is the largest positive baseline minus scenario difference. `first_peak_period` identifies the earliest tie and `first_return_to_baseline` gives the first later observed close at or above that period's baseline. A return can be temporary. A null return means none was observed after the peak. This difference measures the impact of the scenario, independent of the reserve floor.

Check `periods_compared` and `unknown_periods` first. An unknown close on either side excludes that period, so the observed drop may understate the full impact. With no comparable periods the drop is null. With comparable periods but no observed drop it is zero. Neither case has a peak or return date.

### Supply assumptions

Copy the synthetic scenario file outside the kit and state assumptions with your own evidence. Schema version 1 accepts 1 to 25 uniquely named scenarios. Each may set `receipts_multiplier` and `cash_cost_multiplier` as decimal strings from `0` to `10` (up to six decimal places), and `receipt_delay_periods` as an integer from 0 to 1200. Omitted multipliers are `1`; omitted delay is `0`. Unknown fields and duplicate JSON keys fail rather than silently ignoring a typo.

Receipt delays shift the entire supplied schedule by that many periods, with zero receipts before the shifted schedule begins. Receipts falling after the last period are reported separately, not discarded or added to ending cash. The model assumes no collections arriving from before the supplied horizon. The cost multiplier changes variable, fixed and one-off cash costs. It leaves revenue recognition, contribution, delivery capacity, refunds, financing and tax assumptions unchanged; this is a cash stress test, not a full operating-model simulation.

The baseline first validates any supplied opening balances against prior closing balances. Scenarios retain the first opening balance and recalculate every later one, replacing later supplied anchors. Missing amounts remain unknown, even under a zero multiplier. A delayed receipt with no currency in its original period remains unknown in the receiving period or in the deferred total. Enter the source currency to include it. A missing amount shifted outside the horizon can still make deferred receipts unknown. Complete minimum cash and maximum gap statistics require every relevant period to be known.

Exit codes match `cash`: 0 for complete calculations (including shortfalls), 2 for incomplete inputs, and 1 for invalid inputs. A reserve gap is measured at period close; intraperiod financing needs may be larger. Results do not assign probabilities or establish business readiness.

A negative closing balance is below every permitted reserve floor. With a blank floor, the horizon flag and first observed breach still identify this shortfall. The exact gap remains unknown, the period stays in `unknown_periods`, and the input remains incomplete. A zero or positive close alone cannot establish a breach when the floor is missing.

In both `cash` and each `stress` forecast, `closing_reserve_shortfalls.episodes` groups consecutive closes below the supplied reserve. Each episode identifies its first and last observed periods, the number of closes below reserve and the first period with the largest gap. A close at or above the reserve records recovery. For that transition, `recovery_change` shows the change in closing cash and in the reserve floor since the last close below reserve. For example, if closing cash falls from 100 to 95 while the floor drops from 120 to 90, the reported changes are -5 and -30. The closing margin recovered even though cash fell. An unknown margin interrupts the episode, even when a later period is also below reserve. A shortfall still open at the last close ends with `horizon_end`. The separate `unknown_periods` list identifies gaps in coverage even when there are no observed shortfalls.

## Test an opening cash buffer

Add `--buffer 500` to the example stress command. The `buffer_preview` tests
the same extra opening cash against each path. The first path has a null
scenario name and represents the baseline. The greatest closing reserve gap
across all paths gives the minimum shared buffer. Ties list all binding paths,
with the first peak period on each. The combined downside example still has
a gap of 40.8 in Period 3. A buffer of 540.8 covers every supplied close.

Use a nonnegative decimal in the input currency. An incomplete forecast
leaves overall coverage, minimum buffer and remaining gap unknown. This
calculation assumes a constant increment throughout the horizon, excludes
intraperiod cash needs and leaves all forecasts and input files unchanged.
