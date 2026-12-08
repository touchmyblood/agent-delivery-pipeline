---
name: orchestrate-project
description: Run a whole Linear project through the agent pipeline — plan the issue order, hand each issue to an implementer subagent that runs the full Spec Kit flow, verify with the full test suite, review with fresh reviewers, open PRs into staging, and finish with a retrospective that improves this file. Use when the owner says to build a Linear project (or a batch of issues) end to end.
---

# Orchestrate a project

The main session is the orchestrator. It plans, dispatches, checks and reports; subagents write the code. This is a skill rather than an agent file on purpose: only the top-level session is woken by background-agent notifications, only it can ask the owner a question, and only it can drive the emulator from the main checkout.

This file gets better every run: §8's retrospective ends in an edit here. Files beside it:
- `implementer-rules.md`: the rules every implementer and fix round reads (§4);
- `maestro-scope.sh`: which Maestro flows a PR runs (§5a);
- `metrics.py`: the per-PR ledger (`metrics/ledger.csv`: time, tokens, API-equivalent cost, review rounds, findings) and its `--trend` (§8);
- `CHANGELOG.md`: what changed in each version and which run it came from.

Invocation: `/orchestrate-project <Linear project name or URL>`, optionally with a subset of issue IDs.

## 0. Roles

| Who | Does | Never does |
|---|---|---|
| **Owner** | Makes the big decisions up front, answers escalations, merges staging → main, tests on staging | — |
| **Orchestrator** (main session) | Plans order, dispatches, holds the shared-DB lock, runs device checks, verifies evidence, opens PRs, keeps the run log, updates Linear | Writes feature code itself; merges into `staging` before §7's conditions hold, or into `main` at all; trusts an agent's "done" without evidence |
| **Implementer** (one per issue or issue group) | Spec Kit flow, code, tests, fixes from review | Reviews its own work; applies migrations unless its brief allows it (§3); merges; pushes to `staging`/`main` |
| **Reviewer** (fresh per round) | The `orch-review` skill (`.claude/skills/orch-review/`) | Fixes code |
| **Device agent** (at most one) | Runs the PR gate and the milestone gate (Playwright, Maestro, screenshots) from the main checkout (§5a) | Runs beside another device agent, from any session |

## 1. Intake: refuse to start without these

1. **A design the owner approved,** holding the intent, goals, non-goals, anti-goals and every big decision (the Linear project description or a linked `docs/superpowers/specs/*-design.md`). Agents decide everything else, nothing listed there.
2. **Issues sized for a tester.** One issue is one demoable slice a business user can try on staging, with its surfaces (default all three), acceptance criteria and a plain-English "how to test on staging" script. Task breakdowns live in `tasks.md`. A project is roughly 15–25 issues in a few milestones. An issue missing any of this goes back to the owner. **A follow-up bundle** (review lows, "developer only") is the exception: at intake, list each of its items as take, skip or owner call, and settle the owner calls before dispatch. At merge, comment what shipped, move what didn't to a new issue, and close the bundle, so QA never holds a half-done one.
3. **Owner-only blockers listed and started** (accounts, keys, third-party test mode, legal sign-off), each with a "needed by" issue; a blocked issue is skipped, not guessed around. **Staging data writes are owner-only** (CLI logged out, MCP read-only): plan how the owner runs them, and **run every owner command once yourself first** against a dummy env file of the same path shape. Owner walkthroughs for a third-party dashboard say how to confirm sandbox vs live.
4. **Not already done.** `git log origin/staging --grep=<ID>`, a Linear search for a follow-up that copied the issue's feedback, and the code itself.
5. **A dark-launch switch only when the project needs one:** a fail-closed server-side flag checked in every route, the UI flag cosmetic, Expo mirrored. Per-account rollout is the first issue. Ordinary improvements need no flag; the release is the switch.
6. **Visibility per screen:** who sees each thing shown on a profile, post or listing (signed-out, blocked, private), and whether a value copied from another row (a post's title shown on another record) follows its source's live visibility or a snapshot.
7. **Who is left out of each list of people** (followers, search, mention, tagging, new message, suggestions): blocked either way, muted, suspended, opted out of discovery, and the viewer themselves.
8. **Blocks per invite, notification, badge and unread count, asked per direction** (who placed the block; for a team, any member), what the sender is told, and whether contact one side starts needs the other's consent before personal data is shared.
9. **What each side keeps when access ends** (a link ends, a block, a deletion, a shared item removed): what each party still sees, and what every history or disclosure record shows afterwards. Account deletion included.
10. **Ledger questions for any feature that moves or reports money:** which date each amount counts on (and so which month's report), how a reversal or refund shows and in which month, which rows carry the platform's fee, what each team role and admins see, and which existing paths the feature must refuse.
11. **The run's invariants file,** `<save-dir>/orchestration/<run-slug>.invariants.md`, written before the first dispatch. One line per rule that holds across every issue, with how to check it. For example:
    - the flag and per-account switch on every route and RPC;
    - role and suspension checks (caller and account);
    - blocks, and visibility rules (who sees what, e.g. an amount hidden from one team role);
    - shared CHECK lists and their current union of values;
    - reserved migration, spec and fixture numbers.

    Every implementer, reviewer and the milestone audit gets its path. When a review finding is a broken invariant, or a rule turns out to hold project-wide, add it the same day.
12. **A size class per PR,** set at planning and written in the run log and the PR body (`Size: M`): **S** UI or copy only; **M** one migration or one API change; **L** money, security, auth, an RLS rewrite, or several migrations. `metrics.py --trend` compares like with like by it.

## 2. Plan the run

Write the dependency graph to the run log before dispatching anything.

- **Foundation first, one at a time:** flag, schema, RLS, roles, anything others import. Two issues that both add migrations never run at once.
- **Leaves fan out after.**
- **Group into PRs on purpose.** CI minutes are limited. A PR is one demoable slice or one foundation layer and carries every Linear ID in it. **A rule the server enforces ships in the server's PR,** not the UI's (server and client changes must share the same acceptance criteria). **A small single-issue PR joins its neighbour** unless a merge order forces it to land alone (a CHECK list or function another branch re-creates). Each PR costs a full gate, about an hour of device time.
- **Plan the merge order now, and number migrations in that order:** branches that both add migrations merge in number order, so a branch expected to land first takes the lower numbers. Numbering after an open branch that then merges later forces that branch to renumber (renumbering late can force other branches to change).
- **Number specs and RLS fixture blocks at dispatch time** (`ls specs`; grep `apps/web/tests` on `origin/staging` and every open branch for the `800N` block), and reserve them in the resume card. The card alone is stale: one run found its block already taken.

## 3. Concurrency and resources (hard limits, from real incidents)

- **At most 2 code agents, and a device gate runs alone.** These limits reflect resource contention observed during local development. While a gate runs, only read-only work and code-only building run beside it: the audit, reviews that run no suites, and an implementer whose heavy suites wait on `flock /tmp/app-device.lock flock /tmp/app-suite.lock`. **Implementers never spawn their own agents** beyond implementer rule 9's two reviewers.
- **Locks:**
  - `flock /tmp/app-suite.lock` for every heavy command: `ci:local`, `ci:local:rls`, full `vitest`/`jest`, `build`. Test runs are capped (`vitest --maxWorkers=6`, `jest --maxWorkers=4`); check `free -h` first.
  - `flock /tmp/app-device.lock` for every Playwright and Maestro run, **from any session**. Several orchestrators share the one dev server, emulator and database. Device runs take this lock, **not** the suite lock: a long device run should not hold an unrelated suite lock outside a gate.
  - **A gate holds the locks for its whole length:** per-command locks let a push or suite queued on `flock` slip in between (a queued command can otherwise interrupt the gate). The orchestrator takes all three in one background `flock /tmp/app-gate.lock flock /tmp/app-device.lock flock /tmp/app-suite.lock sh -c 'touch /tmp/app-gate-running; echo held; while [ -e /tmp/app-gate-running ]; do sleep 5; done'`, and dispatches the gate only once it prints `held` (commands already queued, and another run's gate, finish first). The hold itself creates the marker, under the locks: never touch it by hand before `held`, or the run ahead removes it and this hold exits at once. The hold lasts as long as the marker, not a fixed time (fixed-duration holds can expire before work finishes): remove the marker when the gate passes, fails or is abandoned. The device agent runs without `flock` while it's held. Nobody else writes to the shared DB while the marker is set.
  - The orchestrator owns the shared DB. **When no gate or other agent is using it, the brief lets the implementer apply its own migration** (`flock /tmp/app-suite.lock flock /tmp/app-db.lock`, `migration up`, never `db reset`, then `NOTIFY pgrst`) and report one overload per function and the grants; the orchestrator checks that report. Otherwise the implementer hands back `MIGRATIONS READY: <file>` and the orchestrator applies it. Migrations are additive and safe before their code is live: they auto-apply on merge.
- **Worktrees only for real parallel work:** `.claude/worktrees/<slug>`, `--no-track` from `origin/staging`. Provision approved development configuration without copying production credentials, and generate any platform types required by the checkout. Shared device tooling may require the main checkout. **A refused configuration operation isn't routed around:** use an approved checkout or ask the owner.
- **A worktree missing migrations another branch applied locally** gets `MigrationMissingLocalError`. Never `migration repair`. Apply through a temporary `--workdir` in the scratchpad (`config.toml`, this branch's migrations, the other branch's applied files via `git show`, approved temporary development configuration, removed after use), with `--include-all` when the new file sorts before an applied one, under `flock /tmp/app-suite.lock flock /tmp/app-db.lock`, then `NOTIFY pgrst, 'reload schema'`. Drop the other branch's hunks from `gen:types`. Give the smaller issue the lower numbers. **While the shared DB holds an open branch's migrations, every other PR gate runs on a local, never-pushed merge with that branch.**
- **Every spawn's `description` starts with its Linear ID(s)**, then the role, then the engine when it isn't the role's default Claude model: "ABC-101 device gate", "ABC-102 fix round 1", "ABC-103 implementer [codex gpt-6.2-sol medium]", "M3 milestone gate". `metrics.py` attributes agents by that prefix and splits an agent naming several PRs' IDs evenly between them; an agent without one is lost from the metrics (descriptions without IDs cannot be attributed reliably).
- **Model and effort per role** (example role configuration). Pass both `model` and `effort` on every spawn:

  | Role | Model | Effort |
  |---|---|---|
  | Orchestrator, reviewer (top level), security audit, verification pass | Opus | high |
  | Implementer: foundation, schema, RLS, money, security, auth, realtime | Opus | medium |
  | Implementer: a leaf UI issue on existing APIs | Sonnet | medium |
  | Fix round with SQL, locks, money, RLS or security findings | Opus | medium |
  | Fix round with UI, copy or test findings only, each with a repro | Sonnet | medium |
  | Device agent | Sonnet | medium |
  | Lookups: post-merge staging reads, Linear updates, free fixture numbers | Haiku | low |
  | **Trial (v0.19):** implementer of a small leaf UI issue (size S); fix round with UI or test findings only | Codex `gpt-6.2-sol` via `subagent_type: "codex:codex-rescue"`, `--model gpt-6.2-sol --effort medium --write`, the same brief | medium |
  | **Trial (v0.19):** round-1 cross-model review lens, size L only | Codex `gpt-6.2-astra`, run by `orch-review` | high |

  Allocate optional cross-model reviews according to available quota and the change's risk. A review whose Codex lens fails goes ahead and says so. Cross-model BLOCKING findings are leads to verify, not verdicts.

  When unsure, use the higher tier. An issue that also touches SQL, money or a privacy rule is not a leaf (the Sonnet trial's record is in CHANGELOG v0.11); money, SQL, RLS and security stay on Opus. Codex's own tokens come from `~/.codex/sessions`, which `metrics.py` credits to the wrapper agent: judge the trial on the ledger's fix share and review findings per size class, not on feel.

  Most tokens are context re-reads, not thinking or output (including repeated context loads):
  - briefs point at files instead of pasting them;
  - agents report counts and failures, never logs;
  - a fix round goes to a fresh agent with a tight brief when the old context is huge.
- **Agents never end a turn on their own running job** (implementer rule 8; the `SubagentStop` hook sends one back once). If one still hands back "still running", read its log yourself when the job exits and resume it with the result; don't wake it to poll.
- **Housekeeping:**
  - **save a reviewer's or fixer's hand-back text to `reviews/` as it arrives, verbatim, as `<ID>-r<N>.md` with the fenced JSON block:** it comes as a message, not in the output file or transcript, and `metrics.py` reads findings only from a fenced block in a file named by ID;
  - **check every commit a hand-back names** (`git cat-file -e <sha>`) and every claim about files: a hand-back can cite a commit that does not exist;
  - TaskStop a finished agent that still has background work;
  - a timed-out Linear call may have saved, so search before retrying;
  - `authentication_failed` means the Claude login expired: stop dispatching and ask the owner to `/login`.
- **Resume card,** `<save-dir>/orchestration/<run-slug>.now.md`, outside git. Overwrite it, never append, before every dispatch, after every hand-back and after every applied migration. It holds:
  - the session, worktrees, branches and HEADs;
  - what the run holds and has reserved (migration, spec and fixture numbers, the DB, the main checkout);
  - each issue's state and next step;
  - the running agents;
  - what's waiting on the owner;
  - the exact commands to resume.

  **On start or resume, list that folder first:** other runs' cards say what's taken.
- **A usage limit stops every agent mid-step.** Resume from the card, remove a `/tmp/app-gate-running` no gate is behind (it holds the locks until removed; check the other runs' cards first, it may be their gate's), re-run the interrupted step from its start, and get each agent's report before trusting its commits.
- **Tooling traps:**
  - `pnpm audit --prod --audit-level=high` at run start and before each push: a new advisory fails the pre-push hook and CI at once (two arrived two days apart);
  - load this skill before the first dispatch, even for two tickets;
  - after an interruption, check that the required local services are running before using the database;
  - the final `ci:local` before a push runs on the branch head with all approved development prerequisites present; verify that a worktree run has the same prerequisites;
  - `source ~/.nvm/nvm.sh && nvm use` before pnpm or git commits;
  - use the project's pinned local database tooling from the documented checkout;
  - kill the dev server by the PID on :3000, never `pkill -f "pnpm dev"`;
  - use an approved read-only connection for remote database checks and verify it is available before a run that ends in a merge.
- Reviews run one at a time.

## 4. The implementer brief

The brief carries only what is specific to the work. Each item is a pointer or a short line:
- the Linear issue(s), their acceptance criteria and the design link;
- the decisions not to revisit;
- the branch, the checkout (absolute path) and the spec number;
- the invariants file path;
- "Read `implementer-rules.md` first";
- the definition of done (§5).

**Write it from `origin/staging`:** every script and command it names must exist there. **Quote settled decisions from where they were settled** (the issue, the spec, the invariants file); a paraphrase can reverse one.

Fix-round briefs are the same, plus the findings to fix (blocking and should-fix only) and the repro for each.

## 5. Definition of done (verification gate)

Nothing is done until all of this is green **on a full run**, with counts pasted into the PR. The orchestrator re-runs anything it doubts.

| Layer | What | Command |
|---|---|---|
| Static | lint, typecheck, build, doctor | `flock /tmp/app-suite.lock pnpm ci:local` |
| Unit | Tests for all new code, web and Expo; web components add `expectNoAxeViolations()` | inside `ci:local` |
| DB integration | Every new table, policy and function, under `apps/web/tests/rls/` | `flock /tmp/app-suite.lock pnpm ci:local:rls` |
| Web e2e | Each new flow, desktop and phone viewport; written by the implementer, run at §5a | `pnpm e2e` |
| Expo e2e | Each new flow; written by the implementer, run at §5a | `pnpm --filter @app/mobile e2e` |
| Surfaces | Each surface at its viewport (desktop 1440, PWA 427×952, emulator), screenshots including new error and empty states | §5a |
| Flag | Invisible and refused with the flag off | test + manual check; a flag-off e2e run sets the flag in the dev server **and** the Playwright process through approved test configuration |

- **A new e2e spec or flow that has never passed is a false green.** Each must pass once before review (§5a step 0).
- **Flakes are fixed, never retried or skipped,** and logged in `docs/KNOWN_ISSUES.md`. **Find the cause on the first sighting when it's visible** (layout shift, paging, a stale socket). **A flake caused by another test's side effect on the shared DB is fixed at that source in the same PR**. **A flake marked fixed that comes back reopens its issue,** not a new log line. **A test trap that recurs after a brief warned about it becomes a lint rule or a shared helper** with every existing site converted: prose in briefs doesn't fix old code (the `toBeNull` wait broke CI in a file no brief covered).
- **Visual baselines don't depend on live data, height included:** pin a live region's height with `page.addStyleTag`. Local seeded data counts: a feed baseline held whichever seeded section led locally, so turning one off failed it.
- Verify which checks CI actually runs for the target branch. Required checks must have evidence on the final commit, whether they run locally or in CI.

### 5a. Device gates: light per PR, full per milestone

Example gate policy: the expensive suites run **once per milestone**. Each PR gets the part that guards its own change and keeps staging usable for the testers.

Playwright needs the one dev server and DB; Maestro needs the one emulator and the main checkout. The device agent runs both, under the device lock.

**Before any device run:** `pnpm seed:e2e`, `rm -rf apps/web/.next` on every restart, restart `pnpm dev` (it grows to 6–17 GB over one full run; restart above 16 GB RSS or under 6 GB available), `free -h`. A gate step that changes local data waits out the server caches before the next run reads it (derive the wait from the configured cache lifetime). The orchestrator owns restarts: kill the PID on :3000 and start `pnpm dev` in the background. A failure that also fails on `origin/staging` is environment or data: fix it if it's small, otherwise log it.

**PR gate (every PR into staging):**
0. **Smoke the issue's new specs and flows** as soon as it passes its unit gate, once each. Failures go back with review round 1. The orchestrator checks the run's log, not the hand-back: specs and flows must have execution evidence before the gate.
1. **Combine the PR's branches** in the main checkout, plus every open branch that re-creates the same functions, so the suites test what ships together (a copied function body can otherwise revert another change). **Several S/M PRs of one batch ready in the same session share one gate** on a local merge of all of them, then merge in order, back to back; the gate's description lists every ID. The gate proved them together, not each alone, so a shared gate is for PRs that each stand alone; PRs that need each other ship as one PR. If one can't merge, re-gate what is now on staging or revert the ones already merged (a revert leaves an applied migration in place: undo it with a new migration).
2. **Full Playwright,** about 15 minutes. It's cheap enough to keep per PR, and it's what protects the web for the testers. Never `--no-deps`: a failed dependency is fixed or explained first, then the dependants re-run with it.
3. **Scoped Maestro** from `maestro-scope.sh` (beside this file; run it from the PR checkout): `pnpm --filter @app/mobile e2e $(…/maestro-scope.sh)`. It runs the touched areas, the PR's new flows and the 7-flow smoke set. It can't see SQL-only changes (a grant, a function): add the flow areas whose screens read the changed tables by hand.
   - An `UNMAPPED:` path on stderr is the orchestrator's call; when unsure, add the area.
   - **The script only sees app paths.** When the PR changes SQL another area calls, add that area by hand: one feature's threads can run on another's SQL functions, and account deletion cascades through everything.
   - If the script prints `FULL` (the root or tab layouts, `lib/auth`, `lib/api`, `lib/supabase`, Expo config or versions, or a `packages/shared` module every screen imports), run the full Maestro suite for this PR.
4. **Screenshots of the PR's new and changed screens,** error and empty states included, at desktop 1440, PWA 427×952 and the emulator. **The orchestrator looks at every one.** Screenshots can reveal layout failures even when automated tests pass. The device brief names the exact input for each refusal state (a shot taken at the limit of a "refuses over the limit" form shows it saved), takes each expected state from staging's code, not memory, and says to scroll the named element into the frame (a third of one run's first shots showed the page top). URLs come from `apps/web/app`, not from a screen's name (two shots addressed by a screen's name were 404s), and a drawer or sheet is shot after its animation settles (a mid slide-in shot looked like an overflow).
5. **A failure** is attributed by re-running only that spec or flow (copy its `test-results` first: a re-run overwrites them; gate scripts keep whole logs, never `tail`), and goes back to its implementer. Then steps 2–3 run again.
6. **The PR gate runs after the last review round and the last owner change,** not alongside either. Only step 0 runs in parallel with review. While a change is still being built, one full Playwright on the integrated branch gives the failure list early; the gate proper runs once, after (early integration can expose interactions between branches).

**Milestone gate (once, when the milestone's last PR is on staging):**
1. **On `origin/staging`,** in the main checkout: full Playwright, then the **full Maestro suite** (about 70 minutes), then a screenshot sweep of every screen the milestone touched at all three viewports. The device report marks every run the brief named done or not done, and the orchestrator lists the shots folder before releasing the gate.
2. **The security audit** (§6.5) and the **ledger update** (§8) run at the same time.
3. **Every flake sighted in the milestone** has a fix PR or an owner-accepted entry before the milestone is done.
4. **A milestone that is one PR on an unmoved staging** runs its PR gate at milestone scope (full Playwright, full Maestro, sweep), and that gate counts as the milestone gate.
5. **A failure becomes a bug issue in the milestone,** fixed through the normal loop (its fix PR takes the PR gate). The milestone isn't done, and nothing from it goes into a staging → main release, until the milestone gate is green.
6. **The staging → main release PR** runs the full suites again on the release commit.

## 6. Independent review loop

1. **A fresh reviewer** gets the branch, the issue and the invariants file, not the implementer's summary, and runs the `orch-review` skill: `orch-review staging --range <first>^..<last> --invariants <file> --preflight-done <sha> --round <N>`, with every earlier round's saved summary as `--context` so fixed findings aren't raised again. The range is the issue's commits when several issues share a branch; `--preflight-done` names the commit `ci:local` just passed on. `orch-review` picks its lenses from the diff (security, migration, Codex in round 1, the wide lenses only for a feature-sized round 1) and carries the reviewer **HARD RULES** itself, so briefs don't paste them. Save its whole hand-back, JSON block included, to the run's `reviews/` folder: the ledger reads the findings from there.
2. **Fix rounds take BLOCKING and SHOULD-FIX findings only.** Lows go to the milestone's one follow-up issue, not one per PR, each with its user, security or data impact; a low with none is dropped, not filed. Unrelated low-priority changes can introduce new defects during a fix round.
3. **A fresh reviewer checks the fixes,** sized to the change:
   - a feature-sized fix set gets a feature-depth review;
   - a small one gets a focused check (revert each fix to prove its test);
   - a one-file fix can be verified by the orchestrator reading the diff.

   **A fix that adds a lock, trigger or constraint** gets a lock-order review of every writer in the same round. **Rounds after the first take one reviewer,** with no lens fan-out, unless the fix set is feature-sized; the brief says which. **After 3 rounds, stop:** no round 4 is dispatched until the owner picks simplify, accept or continue.
4. **Owner questions:** collect them all, ask one at a time, then dispatch the fixes together.
5. **Per milestone,** and before the release PR, run the full `security-audit` skill over everything the project changed. Its brief is the invariants file: for each invariant, check that **every** route and RPC enforces it, since per-issue reviews only see their own issue. Findings become issues in the project.

## 7. PR, Linear and hand-off

- **Standing authority** (example authority, requiring the current owner's grant): push, open the PR and merge into `staging` without asking when all of these hold on the final commit:
  - every review round and audit is done, with nothing blocking;
  - `ci:local`, `ci:local:rls` and the PR gate (§5a: full Playwright, scoped Maestro) passed, with flakes fixed. The full Maestro suite waits for the milestone gate;
  - the screenshots were checked;
  - the acceptance criteria are met.

  Anything less, and every staging → main release, goes to the owner. Production operations remain owner-controlled; prepare a reviewed procedure for the owner's approved environment.
- **Demo hold** (when the owner wants to show the work locally first): the standing authority stops after the PR gate. The orchestrator prepares the demo:
  - the branch (merged with any others that ship with it) checked out in the main checkout, with its migrations applied, the matching demo seed, and a fresh dev server;
  - a demo script in the save folder, built from each issue's "how to test" steps, with the accounts to sign in as, and its uncertain steps checked against the seeded data;
  - the demo seed run end to end;
  - the §6.5 security audit, run beside the PR gate rather than at release (cross-issue audits can find problems missed by individual reviews).

  The main checkout stays on that commit until the owner releases it; other building carries on in a worktree. Anything the demo turns up becomes an issue in the milestone and goes through the normal loop before the push.
- **Before the push:**
  - **Re-check staging's newest migration** (`git fetch && git ls-tree --name-only origin/staging supabase/migrations/ | tail -1`). If it sorts after any of yours: renumber, merge `origin/staging`, rename the local `schema_migrations` rows, re-run the gate.
  - **Diff every re-created function** against the newest body on `origin/staging` (or `pg_get_functiondef` through the read-only staging connection) **and on every open branch**. Only the intended lines may differ: a whole-body copy from an older migration silently reverts another branch's change.
  - **Merge in number order** when parallel branches both add migrations.
  - **Write the PR body** in `<save-dir>/pr-bodies/`, from the gate's real output. It holds:
    - the Linear IDs and the spec link;
    - what changed per surface, and the agent calls;
    - the flag state;
    - the migration note: "additive, safe before code is live", or a **deploy-order** note when a signature changes or a function is dropped;
    - the review rounds, and the verification counts.
- **Push** with `-u` to the branch's own ref, from a clean checkout, under the suite lock, with hooks on (never `--no-verify`). In a worktree, tests must resolve paths from the test file, not `git rev-parse` (hooks set `GIT_DIR`).
- **Wait for CI by commit:** poll `gh api repos/<repo>/actions/runs?head_sha=<sha>`, not `gh pr checks --watch`. CI's Node heap is about 2 GB: measure `tsc` with `--incremental false --extendedDiagnostics`. Then merge with `gh pr merge --merge --match-head-commit <sha>`, as its own step, only after reading that every run for the sha concluded `success`. **Never pipe a push, a CI wait or a gate command through `tail`/`tee` and chain on it:** the pipe's exit code is `tail`'s. A pipeline can otherwise conceal the verification command's failure.
- **Post-merge check, before Linear moves:**
  - database changes have completed before checking the application deployment;
  - the read-only staging connection shows the migrations, grants, triggers and a read proving the new behaviour;
  - the approved deployment check confirms the application is ready.

  Verify changed endpoints through an approved staging test path and record the results. Mark any incomplete verification explicitly for the owner's decision.
- **After the merge:**
  - **Linear:** the issues move to **QA**, with a comment wherever the build differs from the draft. The business team marks QA Passed or Failed. A failure becomes a new bug issue, or a follow-up PR if small. **Done** only when staging → main carries it.
  - **Append to the run log:** the PR, the merge commit, review rounds and findings, gate failures and causes, owner decisions, and the retro notes. Don't leave the retro in your context: compaction loses it.
  - **Update the invariants file and the resume card,** then tell the owner it's a good moment to `/clear`. The orchestrator's re-read history is the largest single context. The `SessionStart` hook (`clear|compact`) lists the resume cards, so a fresh session resumes from the card. Only the owner can run `/clear`; no hook or tool can.
  - **Run `graphify update .`**
- **A hotfix into main** runs the Playwright specs and Maestro flows of the screens it changes before its merge. Record the evidence on the release commit and escalate any incomplete check to the owner.
- **After each release,** export Done and Cancelled issues with their attachments, then delete them from the tracker.

## 8. Run log and retrospective

The run log is `docs/orchestration/runs/YYYY-MM-DD-<project-slug>.md`, kept from the first minute and appended at every merge. Per issue it records:
- start and end, the agents used and the checkout;
- agent calls and escalations, and how long each escalation waited;
- review rounds, findings by severity, and who found what;
- gate failures and their cause;
- anything redone, and why.

At each milestone, write the retrospective in the log, then edit this skill:
1. **Faster:** where did wall-clock go? What could safely run in parallel?
2. **Safer:** what did reviewers or the audit find that the implementer should have caught? Add it to `implementer-rules.md`, or to the invariants file if it's project-wide.
3. **More battle-hardened:** which bugs reached review or staging, and which test layer should have caught them?
4. **Cheaper:** in the private working copy, run `metrics.py --since <run start> --run <slug> --reviews-dir <save>/orchestration/<run>/reviews` (it upserts `metrics/ledger.csv`, one row per merged PR), fill each PR's `escaped_bugs` from Linear (QA Failed, or a Bug issue traced to the PR within 14 days), then paste `metrics.py --trend` into the private run log and compare with the previous skill version per size class. Where did time, tokens and cost go, and what would move them? Retain the ledger with the private run records. The public export keeps only the ledger header; publish only separately reviewed aggregate measurements. Then CI minutes and PR count: was the grouping right?
5. **Decisions:** which escalations should intake have asked?
6. **Process debt:** anything non-standard in the repo goes into CLAUDE.md, and the owner is told.

**Keep it short.** For every rule added, merge or remove one that hasn't earned its place. The incident story goes in the run log, the rule gets one clause. Record the version in `CHANGELOG.md`.
