# Start with Blitz

**Minimum Viable Initiative kit**

Listen, collect, sprint.<br>
Reduce cycle time.

Start with one owner and a change small enough to test. Write down who benefits, the intended outcome, one authorized reversible test, the evidence to inspect and the observation that would make the owner proceed, hold or stop.

Before use, check the [license eligibility and permission terms](setup/licensing/LICENSE) and [component exceptions](setup/licensing/NOTICE.md). Public availability does not grant every use. Keep applicable notices and credit with your authorized copy.

If you ask for a plan, finish with the plan, its supporting evidence and any untested assumptions. Leave outreach out unless requested. Drafting materials and contacting named recipients have separate permission requirements.

## Choose your starting point

Use the [lean profile](profiles/lean.md) by default. A plan is complete when it answers the request and labels its assumptions. When you choose to test it, record the attempt, the actual observation and any gaps. Claim the outcome only when evidence shows the agreed criteria were met. A one-off can finish there. Further observed cycles are needed to claim repetition.

For example, an owner could compare two handoff checklists on copies of five past requests. Record the missing fields before and after, and decide from the agreed threshold whether to keep the change, revise it or stop. The comparison can be useful even if the change fails.

For a paid launch or an ongoing department operating cycle, also use the [company and department profile](profiles/company.md).

| Company | Department |
|---|---|
| Name one customer/user, payer and accountable owner. | Name one internal user, accepting stakeholder, sponsor and accountable owner. |
| Define a bounded offer, price hypothesis, delivery promise and next test. | Define a bounded internal service, intake route, acceptance and next test. |
| Bound time, cash obligations and delivery capacity. | Establish who may commit budget and people; bound resource use and obligations. |
| Test observed customer/payer behavior, then deliver and obtain acceptance. | Test actual user/sponsor need, then deliver and obtain the agreed acceptance. |
| Reconcile actual exchange, cash timing and obligations; assess the next cycle. | Reconcile authorized budget, actual spend/resource use and obligations; assess the next cycle. An allocation is not revenue. |

For the next commitment, the owner records **Proceed, Hold or Walk** (stop), the supporting evidence and the permitted next action, if any. Missing authority holds the affected action. Formation, payment, outreach, hiring, signing, filing and account changes each need authority for the specific action. Resolve relevant activity or jurisdiction questions before the affected commitment.

## Read only what you need

Start with this page and the [operating contract](setup/operating-contract.md). The 25 methods, source compiler and host staging are optional advanced routes.

Use existing records or the [commission brief](templates/commission-brief.md). When a handoff needs durable records, keep source locations, owner and next action in **00 Read Me First**, adopted positions in **03 Position Of Record**, consequential gaps in **09 Open Questions** and actual rulings in **10 Decision Log**. Keep filled records outside the source kit with one canonical writer.

## Set up one useful workflow

Start with a small result you can inspect, such as a revised handoff checklist or a proposal from a supplied brief. The [outcome-to-method guide](setup/skills-guide.md#from-outcome-to-method) also covers follow-ups, call briefs and weekly reviews.

1. **Supply the relevant context.** Identify the owner, intended beneficiary, desired change, constraints and accessible evidence.
2. **Agree the brief.** Name the output, permitted sources, acceptance criteria and next decision. For a test, agree on the reversible action, resource limit and stop condition before it runs. Record the save location when a saved output is needed.
3. **Confirm the needed tools.** Readable files may be enough. If a connector is needed, check access to the particular source and its allowed actions on the chosen host. Do not connect every account or expand access to fill a checklist. Missing access can mean a supplied file or a clearly marked gap.
4. **Run and review the first result.** Check the result against its sources and decide the next permitted action. If the work was saved, reopen it to check what was delivered. Once useful, repeat the same bounded request manually or configure an authorized schedule on a supporting host. The kit itself supplies no scheduler.

Connector availability, cost, scheduling and whether work can run while your device is closed depend on the host, plan and configuration. Confirm those capabilities before relying on them. Choosing a method during a session does not arrange a future run.

## Decide what the assistant may do

| Responsibility | Examples for the first workflow |
|---|---|
| **Human owns** | The outcome, acceptance criteria, risk limits and decisions to publish, spend, sign or make an external commitment |
| **AI prepares for approval** | A proposal, exact follow-up text, sourced recommendation or proposed change to an adopted position |
| **AI executes within explicit limits** | Read the named sources, calculate supplied inputs, or save and check a draft in the authorized folder, when the necessary tools are available |

Permission to read is not permission to send, charge, delete, commit changes or agree to terms. Approval for one action does not create standing authority for later runs. Retain any selected method's stricter approval requirements; the meeting follow-up method requires approval of the exact text before sending.

Before granting broader or unattended action, try representative cases and exceptions: missing evidence, a duplicate request, a failed tool and an uncertain previous result. Keep the observed results. Name the allowed action, scope and limits; obtain approval appropriate to its risk. Define how to prevent duplicates, check whether an interrupted action already happened, handle failures and pause or stop the routine. If a result is uncertain, hold an unsafe retry and ask the owner to resolve it. Two elapsed weeks or one successful run is not enough evidence. These are checks for a separately authorized host workflow, not capabilities installed by Blitz.

## Create the practice records

A one-off initiative can stay in existing notes. For an optional fictional **company** practice workspace, use Python 3.12+ from the parent of the extracted `Blitz/` directory. If your system has no `python` command, use `python3`:

```sh
python -B Blitz/setup/verify_kit.py
python -B Blitz/setup/company.py init --out company-practice --name "Practice company" --owner "Example owner"
```

The output must be new and its parent must exist. The initializer creates seven unadopted, company-oriented drafts. For a department, adapt the brief to the right-hand column above and change record 00's `venture` type before adoption; use existing resource records or [Economics and Budget][budget]. The CLI does not allocate staff or budgets. You can fill the templates manually instead.

Company cash check:

```sh
python -B Blitz/setup/company.py cash company-practice/company-cash.csv
```

Blank inputs intentionally produce **incomplete**, exit 2. Unknown is not zero. The command calculates supplied commercial cash inputs; it does not verify their truth or prove readiness. Departments should not enter allocations as customer receipts. See the [release guide](setup/release-guide.md) for complete examples, exit codes and limitations.

For delivery work, the optional [capacity command](setup/delivery-capacity.md) checks supplied delivery hours across shared resources, due periods and dependencies. Run the synthetic example with `python -B Blitz/setup/company.py capacity Blitz/examples/company/delivery-plan.json`. It reports conflicts and unknowns without assigning staff or changing the plan. This tool is available in the updated source kit, not the original tagged archive.

## Use an assistant with explicit sources

For a first practice run, request a plan or local draft and leave sending and scheduling outside the request.

Give the assistant readable copies of the named kit files and only authorized records. Replace the brackets before use:

```text
Use Blitz for this bounded initiative: [outcome and who benefits].
Read the supplied Blitz/START.md and Blitz/setup/operating-contract.md,
then these authorized records: [exact files]. For a paid launch or a department
operating cycle, also read Blitz/profiles/company.md.
Confirm which files you could actually read. Keep missing inputs visible.
Name the owner, smallest reversible test, expected evidence, acceptance and
stop criteria, and time or resource limit. If I ask for a plan, deliver it
with assumptions labeled and finish there. Outreach is optional.
Draft outreach only when I request it. Contact or invite people only when
I authorize that action for those recipients. Show me the exact message
before a requested send.
Keep consequential commitments for the named human decision maker.
Use an optional method only if needed; read its full instructions and required
resources, report missing tools, and do not install skills or alter settings.
Identify the next permitted action and unresolved gaps. If I request a saved
output, use [authorized working directory], preserve existing records and
reopen the result to check it.
```

Close and reopen saved work when a handoff or later decision depends on it. Another authorized operator should be able to recover the outcome, owner, evidence, verdict and any next action or stop condition. For ongoing commercial or department operations, also recover the obligations and capacity for the next cycle. Expand only when repeated outcomes, capacity and authority support it.

## When you need more

- [Skills guide](setup/skills-guide.md): choose a relevant method and inspect its dependencies.
- [Source use](setup/source-use.md) and [runtime preparation](setup/runtime.md): optional generated sources, no native installation.
- [Release guide](setup/release-guide.md): verification, migration and rollback. Never overwrite filled records with an initializer or upgrade.
- [Item export](setup/item-export.md): commissioned, allowlisted handoff; it grants no disclosure or receiving-host authority.

[budget]: templates/context/04%20Economics%20And%20Budget.md
