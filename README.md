<p align="center"><img src=".github/assets/banner.svg" alt="Blitz. Minimum Viable Initiative kit. Listen, collect, sprint. Reduce cycle time. The cycle is frame, test, deliver, operate. Shown as one offer passing through four gates, each lighting green once it is passed." width="100%"></p>

# Blitz

**Minimum Viable Initiative kit**

Listen, collect, sprint.  
Reduce cycle time.

Autoscale and quickly launch a minimum viable initiative or department that can stand up in minimal time.

Take one offer or internal service from a first test to an accepted delivery. Use the evidence, cash or budget, and available people to decide whether you can deliver it again.

Frame → Test → Deliver → Operate. [Static illustration](docs/assets/blitz-motion-poster.svg).

[Quick Start](#1-quick-start) · [Run a cycle](#2-run-a-cycle) · [Local tools](#3-local-tools) · [Verification](#4-verification) · [License](#5-license)

## 1. Quick Start

Paste this into the AI assistant you use for work.

```text
Set up Blitz from https://github.com/EauDoon/blitz. Read Blitz/START.md,
Blitz/profiles/company.md and Blitz/setup/operating-contract.md. Ask for
copies if needed.

Before saving, adapt Blitz to this assistant’s tools, my team, our first
deliverable, its approver and our permitted sources. Ask only for missing
context.

Put these rules where the assistant chooses workflows for my Blitz project:
- When I ask for a plan, deliver it with existing evidence and label untested
  assumptions. Finish there. Outreach is optional.
- To design an offer test, set success and stop criteria.
- When I ask what to send after a meeting, draft a reply from my notes.
- For a weekly operating review, summarize delivery, cash or resources,
  and the next decision.
- Skip casual questions, minor edits and unrelated or private work.
  Keep reviews read-only.

A match selects a workflow. Draft outreach only when I request it. Contact or
invite people only when I authorize that action for those recipients. Show me
the exact message before a requested send. Get my approval before publishing,
changing business records, spending or committing to terms.

Save the project instructions and tell me where, or give me the text to
paste. If auto-trigger is unavailable, show me how to ask directly:
“Use Blitz to [outcome] from [named records].”
```

Try asking “Use Blitz to review these delivery notes and this week’s budget. Can we accept one more request on Friday? Flag any missing figures.” Check its answer against your records before deciding.

Prefer working by hand? Open [Blitz/START.md](Blitz/START.md), choose **company** or **department**, and use your existing records or the [company brief](Blitz/templates/company-brief.md). No installation is needed for this route.

## 2. Run a cycle

Start with one owner and one customer offer or internal service. Aim for one or two days when people, permissions and delivery times allow.

<picture>
  <source media="(max-width: 820px)" srcset="docs/assets/workflow-mobile.svg">
  <img src="docs/assets/workflow.svg" alt="Frame the work, Test observed user behavior, Deliver and verify acceptance, then reconcile company cash or department resources for the next cycle. At each gate the owner checks evidence and authority, then records Proceed, Hold or Walk. Return to the affected gate when evidence changes." width="100%">
</picture>

| Gate | What the owner needs to see |
| --- | --- |
| **Frame** | Name the user, payer or sponsor and the promised result. Set the acceptance criteria and the time, cash or staff hours available for a test. |
| **Test** | Write down what would make you proceed, change course or stop. Run the permitted test and compare actual customer or stakeholder behavior with those criteria. |
| **Deliver** | Keep the result, who accepted it, what delivery cost and who handles a failure. |
| **Operate** | For a company, verify payment and reconcile collections and obligations. For a department, reconcile actual spend and staff time against the authorized budget. Check capacity for the next cycle. |

At each gate the owner records **Proceed, Hold or Walk** for the next commitment. Return to the affected gate when the evidence changes. A plan is preparation. To demonstrate one cycle, keep evidence from all four gates and name the owner who can run the next one. Expand when repeated delivery, capacity and authority support it.

For a handoff, keep the owner, sources and next action in **00 Read Me First**, adopted positions in **03 Position Of Record**, gaps in **09 Open Questions**, and decisions in **10 Decision Log**. Keep one writer for each set of records. [Company and department guide](Blitz/profiles/company.md) · [First-user walkthrough](docs/FIRST_USER.md)

**Worked example.** A fictional CSV cleanup earns USD 600 and costs USD 78 before fixed costs and founder time. If collection slips, the forecast ends at USD 1,316, below the owner’s USD 1,500 floor. That gap changes the decision about the next job. [Service example and cash schedule](Blitz/examples/company/service-example.md)

### Choose a method for the job

The [skills guide](Blitz/setup/skills-guide.md#from-outcome-to-method) maps tasks to 25 packaged methods and their dependencies. Use `pitch-architect` for a proposal from a brief and supported costs, `meeting-to-action` for a follow-up from actual notes, and `research-protocol` for a call brief from permitted sources. For a weekly review, start with the [operating contract](Blitz/setup/operating-contract.md).

Automatic selection depends on the host discovering the method. This checkout exposes `blitz` and `website-cloner` as Claude Code project skills. On other hosts, use their supported skill setup or ask the assistant to read the relevant `Blitz/skills/<name>/SKILL.md` and its required references. A recurring review needs a separate, authorized schedule. [Source use](Blitz/setup/source-use.md) · [Optional runtime setup](Blitz/setup/runtime.md)

## 3. Local tools

Use the source on `main` for [customer discovery and price tests](Blitz/profiles/customer-discovery.md), cash scenarios, capacity checks and the V2 accounts receivable workspace. For the original tagged kit, [download the v2.1OAI-r1 ZIP](https://github.com/EauDoon/blitz/releases/download/v2.1OAI-r1/Blitz_v2.1OAI-r1.zip), verify it against the [release checksums](https://github.com/EauDoon/blitz/releases/tag/v2.1OAI-r1), extract it and open `Blitz/START.md`.

For a fictional practice workspace, run from the parent of `Blitz/` with **Python 3.12+**. The helpers use the standard library. Directory creation is supported on Windows and Linux. On macOS, copy the [brief](Blitz/templates/company-brief.md) and [cash template](Blitz/templates/company-cash.csv) by hand.

```sh
python -B Blitz/setup/verify_kit.py
python -B -c "from pathlib import Path; Path('.work').mkdir(exist_ok=True)"
python -B Blitz/setup/company.py init --out .work/my-company --name "My company" --owner "Example founder"
python -B Blitz/setup/company.py cash Blitz/examples/company/service-cash.csv
```

`init` needs a new directory under an existing parent and creates seven draft files. Keep real records outside the repository. For a department, adapt the brief and record 00, then track budget and staff in the [department resource template](Blitz/templates/context/04%20Economics%20And%20Budget.md).

The cash calculation separates earned revenue from collections in one currency. Exit `0` means the calculation completed, even with a shortfall. A blank cash template returns `2` for missing inputs. Invalid input or another handled error returns `1`.

| To answer this question | Open this guide |
| --- | --- |
| What if customers pay late or costs rise? | [Cash scenarios](Blitz/setup/cash-scenarios.md) |
| Can the team meet the due date with its available hours? | [Delivery capacity and dependencies](Blitz/setup/delivery-capacity.md) |
| Which invoices are overdue, disputed or partly paid? | [Receivables snapshot](Blitz/setup/receivables.md) · [V2 local journal and remittance walkthrough](Blitz/setup/ar-operations.md) |
| Do receipts and open invoices match independent records? | [Clearing statements](Blitz/setup/ar-bank.md) · [Processor payouts](Blitz/setup/ar-payouts.md) · [Open items](Blitz/setup/ar-open-items.md) · [Period close](Blitz/setup/ar-subledger-close.md) |
| How have collections or an invoice’s terms changed? | [Cash by invoice age](Blitz/setup/ar-cash-vintages.md) · [Disputes](Blitz/setup/ar-dispute-claims.md) · [Revised due dates](Blitz/setup/ar-invoice-terms.md) · [Credit ceilings](Blitz/setup/ar-credit-ceilings.md) · [Single-invoice exceptions](Blitz/setup/ar-invoice-exceptions.md) |

Share only the rows, columns or files approved for the recipient. Inspect the actual contents and keep credentials and private customer or employee data outside tracked files. [Scoped item export](Blitz/setup/item-export.md) · [Release guide](Blitz/setup/release-guide.md)

## 4. Verification

[Verify Blitz](https://github.com/EauDoon/blitz/actions/workflows/verify.yml) checks the kit, runs registered evaluations and regression tests, scans tracked content and history, and tests reproducible packaging on Linux with Python 3.12 and 3.13. The [verification guide](docs/VERIFICATION.md) gives local commands and explains what they establish. For customer discovery, pair the [100 frozen cases](tests/evals/customer-discovery/README.md) with the [corrected scoring guide](tests/evals/customer-discovery-scoring-v3/README.md) when evaluating behavior.

For contributions, describe the user problem, use synthetic examples and include the checks you ran. [Repository instructions](AGENTS.md)

## 5. License

The [Blitz Internal Use License 1.0](LICENSE) allows free internal use with attribution for individuals acting for themselves and startups with **fewer than 100 employees OR a valuation below US$50 million**. Other organizations need [written permission](mailto:daniel@danieloon.ai). The license prohibits providing the covered material or its functionality as a third-party service or as consulting. Third-party and previously licensed components retain their own terms. [Licensing and component scope](docs/LICENSING.md) · [Provenance](docs/PROVENANCE.md)
