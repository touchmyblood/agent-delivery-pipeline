# agent-delivery-pipeline

**A generalised copy (v0.21, December 2026) of the Claude Code skills I use to build a production app with AI agents and no development team.** The live versions keep evolving inside a private product repository; this copy is here to show how the pipeline works, not as a maintained package.

They were built for a TypeScript web/mobile monorepo with a relational database, one engineer and no development team. Product names, original issue and PR identifiers, internal run names, and deployment-specific procedures have been removed. The workflow lessons are real; numbered issue examples are synthetic.

Stack-specific paths and commands illustrate the workflow and are not an inventory of current private deployments. Agent and testing tools are named where they help explain the process.

**What you'd need to replace to run it:** the project's own reviewer agents (security, migrations), its hooks, the script that scopes mobile end-to-end flows, and its docs and CI commands. They are referenced here but not included. The standing authority to merge into staging and the tracker clean-up after a release are the original project's settings, granted by its owner; the skills don't grant them.

## What's here

| File                                                                                                 | What it does                                                                                                                                                                                                                                                                                                                                               |
| ---------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`skills/orchestrate-project/SKILL.md`](skills/orchestrate-project/SKILL.md)                         | The orchestrator. Takes a whole issue-tracker project from an approved design to merged PRs: plans the order, hands each issue to an implementer agent in its own git worktree, gates on the full test suite and device runs, sends the change to fresh reviewers, merges into staging, and ends each milestone with a retrospective that edits this file. |
| [`skills/orchestrate-project/implementer-rules.md`](skills/orchestrate-project/implementer-rules.md) | The 30 rules every implementer and fix round reads, with general examples in place of private incident references. |
| [`skills/orch-review/SKILL.md`](skills/orch-review/SKILL.md)                                         | The reviewer. Review-only: it picks lenses from the diff (correctness, the run's invariants, security, migrations, a second model, architecture and adversarial for large changes), checks every blocking finding against the code itself, and returns BLOCKING / SHOULD-FIX / LOW findings plus a JSON block for the metrics.                             |
| [`skills/orchestrate-project/metrics.py`](skills/orchestrate-project/metrics.py)                     | A per-PR ledger built from the agents' transcripts: minutes by role, tokens, API-equivalent cost, review rounds and findings, with a trend table per skill version and PR size. Prices are in `metrics/prices.json`; the ledger ships empty.                                                                                                               |
| [`skills/orchestrate-project/CHANGELOG.md`](skills/orchestrate-project/CHANGELOG.md)                 | The version history and the lessons behind process changes, with private run references removed and the pipeline's own measurements kept. The latest came from an outside review of this export. |

## How this relates to Superpowers and Spec Kit

It uses [Spec Kit](https://github.com/github/spec-kit) inside each implementer, and its build-then-review loop is close to [Superpowers](https://github.com/obra/superpowers)' subagent-driven development: a fresh agent per task, reviewed by agents that never saw the implementer's reasoning. What it adds comes from running that loop on one production app for weeks:

- **It edits itself.** Every milestone ends in a retrospective that changes these files; the changelog records how the process evolved.
- **It measures itself.** A ledger of time, tokens, cost and findings per PR, compared across skill versions and PR sizes, so model and process changes are judged on numbers.
- **It deals with shared resources.** Locks for the database, test suites and devices; limits on parallel agents after out-of-memory crashes; resume cards for when a usage limit stops every agent.
- **It gates on devices.** Web and mobile end-to-end runs, screenshots at three viewports that the orchestrator inspects, and a mutation for every guard so tests that can't fail don't count.
- **It checks rules across issues.** One invariants file per run (who sees what, who is left out, what happens when access ends) is read by every implementer, reviewer and the milestone security audit.

It is less portable than either: it assumes a TypeScript monorepo, Postgres with row-level security, an issue tracker and one owner.

## How a feature moves through it

1. **Intake.** The orchestrator refuses to start without an approved design, issues a tester can try on staging, and answers to the questions that kept coming back in review: who sees what, who is left out of each list, what happens when access ends, how money is reported.
2. **Plan.** Foundations (schema, security, flags) one at a time, leaves in parallel. Migrations numbered in the planned merge order.
3. **Build.** At most two implementer agents, each in its own worktree, running the Spec Kit flow (spec, plan, tasks, implement). Agents make the small calls themselves and record them; anything touching money, security, personal data or the design goes back to me.
4. **Gate.** Lint, types, unit tests, database security tests against a real Postgres, Playwright and mobile end-to-end runs, and screenshots at three viewports that the orchestrator looks at. A test that has never failed doesn't count: every guard gets a mutation that must break it.
5. **Review.** A fresh reviewer per round that sees only the code and the run's invariants, never the implementer's reasoning. Three rounds at most, then I decide.
6. **Merge and learn.** Merged into staging only when every gate is green; production stays my call. Each milestone ends in a retrospective that adds, merges or removes rules here.

## Numbers from the ledger

Summaries from the private project's ledger (which ships empty here): 64 merged PRs between 12 November and 4 December 2026, about 350 agent-hours. "Active hours" is the union of the agents' session time for a PR, so it includes waits on locks:

- **Where agent time went (rounded shares for the four largest roles):** device gates 34%, building 24%, review 21%, fix rounds 20%.
- **Median per PR, by size:** small (UI or copy) 2.3 active hours; medium (one migration or API change) 3.4 hours; large (money, security, auth or several migrations) 4.9 hours, with two review rounds.

Over the product's life: 140+ features and 5,000+ commits in ten months, with no development team.

These are historical observations from one project, not controlled comparisons between models or process versions. The changelog's individual trials are examples, not general performance guarantees.

`metrics.py` generates private operational data when run: real PR and issue numbers, run names, dates, and usage totals. It does not anonymize that data. Keep generated ledgers and reports private; this snapshot includes only the ledger header. Ambiguous report attribution is warned about and can affect aggregates until resolved.

## Not included

Project-specific helpers (the script that scopes mobile end-to-end flows to a change, the hooks, the security and migration reviewer agents' project rules), the run logs, and the filled ledger. The Spec Kit skills are [GitHub's](https://github.com/github/spec-kit).

## Licence

MIT. Take what's useful.
