# Implementer rules

Every implementer and fix-round brief says: "Read `.claude/skills/orchestrate-project/implementer-rules.md` and the run's invariants file (`<path>`) before you start." The brief itself carries only what is specific to the issue (SKILL.md §4). These rules retain the workflow lessons; private incident identifiers and security-failure descriptions are omitted.

## Setup

1. **`cd` into your checkout first.** Subagents start in the orchestrator's working directory, not the one the brief names. Then confirm `git branch --show-current` before the first commit. Never `git stash`: every checkout and session shares the stack; set work aside with a WIP commit.
2. Branch `feature/abc-NNN-slug` from `origin/staging` with `--no-track`. Run `source ~/.nvm/nvm.sh && nvm use` before any pnpm or git commit.
3. Spec Kit flow, in order: `speckit-specify` → `speckit-clarify` → `speckit-plan` → `speckit-tasks` → `speckit-analyze` → `speckit-implement` → `speckit-converge`. Hooks stay disabled; don't let it create its own branch.
4. **Clarify answers itself.** If the design answers a question, cite it. Otherwise make the call and record it as `> **Agent call:** <decision> — <why>`. Escalate to the orchestrator only if the answer contradicts the design, a non-goal or an anti-goal, or touches money movement, security, personal data or legal wording beyond what the design settled. Keep working on something else while you wait.
5. Read `CLAUDE.md`, `docs/SECURITY_STANDARDS.md` (any API route), `docs/KNOWN_ISSUES_SUPABASE.md` (before any SQL, via the `create-migration` skill) and `docs/KNOWN_ISSUES.md`. They cover naming prefixes, shared values in `@app/shared`, rate limiting on write routes, RLS for user reads, image handling and the Expo `(tabs)` rules.
6. **Review yourself before hand-back.** Fix the automatic commit security review's findings as they come (the most useful reviewer in one milestone). Then run the `orch-review` skill once on your own range at round 0 (`--round 0`: correctness and invariants only, no agents) and fix what it finds. Fix rounds took more agent-minutes than building in 11 of the last run's 21 PRs.

## Running things

7. Every heavy command runs under `flock /tmp/app-suite.lock`, capped (`ci:local` caps itself). Commit before the first heavy run. Never `--no-verify`, and never spawn agents of your own (rule 9's two reviewers are the exception; `orch-review` round 0 spawns none).
8. **Never end your turn while your own job is still running.** A turn that ends with "still running, I'll report later" hands back nothing, and every poll re-reads your whole context. Run the job in the foreground when it fits in 10 minutes. Otherwise start it in the background and wait in foreground calls of up to 10 minutes each (`until grep -qE '<done marker>' <log>; do sleep 30; done`) until it finishes. Then report.
9. **Migrations:** apply one yourself only when your brief allows it, under `flock /tmp/app-suite.lock flock /tmp/app-db.lock` with the pinned CLI's `migration up` (never `db reset`), then `NOTIFY pgrst, 'reload schema'`. Report the file, one overload per function, and the grants. Otherwise end your turn with `MIGRATIONS READY: <file>`. **Before either, run `security-reviewer` and `migration-reviewer` on the new file** (`run_in_background: false`, both in one message) and fix what they find in that file: late findings can otherwise require additional migrations. An applied migration is never edited; a change goes in a new file. No explicit `BEGIN`/`COMMIT` and no `LOCK TABLE` in a migration: the CLI and the GitHub integration wrap each file in a transaction, and CI applies files with plain `psql -f`, where a bare `LOCK` fails. Set the lock order by statement order.

## Database

10. **A CHECK list that names every allowed value** (an event-kind or notification-type constraint) is rewritten whole by each migration that adds a value. Your list is the union of `origin/staging`'s list, every open branch's values (the invariants file names them) and your own. A list that drops a value breaks inserts.
11. **Re-creating a function by copying its whole body** starts from the newest definition on `origin/staging`, never from an older migration, and keeps every open branch's change to it (the invariants file lists them). Report which version you copied; the orchestrator diffs it before merge (SKILL.md §7).
12. **A privacy promise holds in the database, not just the route.** Check the RLS policy on every table the screen reads, and probe PostgREST with a member JWT. Test every team route as the least-privileged team role too. A value copied from another row for display (a title) re-checks that row's live visibility for each viewer when read.
13. **Authority is checked when it's used, and fails closed.** Email-bound invites check verification at redeem; granted authority is re-checked at use; a NULL input to an authorization check refuses.
14. **A fix that adds a lock, trigger or constraint on a shared table:** list every writer of that table and its lock order, including the new trigger firing on your own DML. Prove concurrent cases with a two-connection test.
15. **When you change UI text or a testID, grep `apps/web/e2e` and `apps/mobile/.maestro` for it** and update those specs in the same commit.

## Tests

16. Test first where the code has logic. Every bug found along the way gets a regression test proven to fail without the fix. **A reported visual bug you can't reproduce in a test isn't "not reproduced"** until a screenshot at the reported surface and viewport says so: ask for one in the hand-back.
17. **A fake does what the real thing does with the inputs that matter:** it applies selects and filters, and a mocked DB function keeps its own checks. Queries whose result depends on the database (ordering, cursors, RLS) are tested against the real local DB under `tests/rls/`, through PostgREST where the app uses PostgREST. Those files share one database, so a test never takes a table-wide lock on a shared table (`VACUUM FULL`, `LOCK TABLE`, `ALTER TABLE`, `TRUNCATE`, `CLUSTER`): it queues every other file's locks. Don't depend on physical row order; run both orders.
18. **Prove a new assertion can fail, against the real thing** (browser representations must match the assertion; a property generator must reach its edges). Report each new spec's own green run and its failure with the fix reverted, on the assertion that matters. **Every guard the brief or an invariant names gets its own mutation** (delete or invert that line, a test must fail); a sample isn't enough. A spec the host can't run uses an approved test environment; a flag-off spec runs with the flag off.
19. **A third-party API that can't run locally is probed for real before review,** and the fakes are built from the probe.
20. **Maestro selects by testID or text and scrolls.** No position taps, nothing below the fold without `scrollUntilVisible`, no bare label the keyboard may also show. Text selectors are case-insensitive full-match regexes, so a pattern can match another line: assert by testID. Android flattens nested `<Text>`, so a testID on the inner one is lost: put it on the outer one (jest can't see this). A flow that deep-links into a screen navigates back to a tab before using that tab's header controls. Data in a pattern is escaped (a title held `+`) and matched case-insensitively (screens uppercase titles); a helper returns the escaped form. A horizontal swipe starts on the row it means to move: centre that row first, or it moves whatever sits mid-screen.
21. **Playwright:** `getByText` on a fresh page filters to visible elements; long multi-account journeys call `test.slow()`; a step waits for its mutation's response, never a fixed time (the first compile after a dev-server restart ate a 5 s budget). A test that acts on a whole table (a bulk action) runs last and alone, and the app takes a table lock for it.
22. **A new layout asserts its geometry** at its widest and narrowest viewport (no truncated name, minimum card width, no page scroll), before anything that needs the new markup (a board with 108px columns).
23. **A new error or empty state gets a screenshot at each viewport** in the device gate list. Error text inside an absolutely positioned menu painted over the card.
24. **A flow that depends on live updates asserts the live update** without reloading.
25. **A seed change checks who else renders the row,** including every e2e search that could match a new public row, and a test executes its SQL against Postgres.

## Code

26. **When a key, pointer or focus handler changes, ask what else receives the event** (descendant inputs, video, dialogs, nested buttons).
27. **Never widen a shared endpoint with a client flag that relaxes a privacy rule;** an exception gets its own gated route.
28. **A rate limit of several buckets checks all before charging any,** and still honours each `limit()`'s own `success`. A cap on people counts distinct people.
29. **A field that saves on its own gets one save path:** single in-flight, latest wins, timeout, rollback, keyed per user.

## Report

30. Commit as soon as a piece works. Report: branch, commits, agent calls, escalations, the verification output pasted (counts and failures, never full logs), and **every line of the invariants file ticked**: holds, with evidence (a test name or file:line), or "n/a because …".
