#!/usr/bin/env python3
"""Per-PR ledger of time, tokens and cost for orchestrate-project runs (SKILL.md §8).

Agents are attributed by the Linear IDs at the start of their description ("ABC-101 device gate");
PRs by the Linear IDs in their title, branch and "Linear:" line. An agent naming IDs from several PRs
(a combined gate, "ABC-103/104 gate") splits its minutes, tokens and cost evenly across them.
Nested agents inherit their parent's attribution. A description starting with "M<n>" or "G<n>" is
milestone work and is reported on one summary line, not in the ledger.

Usage, from the repo:
  python3 -I .claude/skills/orchestrate-project/metrics.py --since YYYY-MM-DD [--run <slug>] \
      [--reviews-dir <save>/orchestration/<run>/reviews] [--skill-version v0.19]
      # upserts metrics/ledger.csv, one row per merged PR, by PR number
  python3 -I .claude/skills/orchestrate-project/metrics.py --trend   # medians per size and skill version
  python3 -I .claude/skills/orchestrate-project/metrics.py --self-test
Generated ledgers contain real operational metadata; this script does not anonymize it.
Keep generated ledgers and reports private. Examples below use synthetic IDs and fixtures.
Agent-minutes are wall time per agent (lock waits included); elapsed_h is first agent to merge;
active_h is the union of agent-session intervals and includes waits within those sessions.
"""
import argparse, collections, csv, datetime as dt, glob, json, os, re, statistics, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER, PRICES = os.path.join(HERE, "metrics", "ledger.csv"), os.path.join(HERE, "metrics", "prices.json")
ROLES = ("build", "review", "fix", "device", "audit", "other")
COLS = (["pr", "merged_at", "run", "skill_version", "size", "size_source", "issues"]
        + [f"min_{r}" for r in ROLES]
        + ["orchestrator_tokens", "tok_input", "tok_cache_write", "tok_cache_read", "tok_output",
           "cost_usd", "cost_note", "codex_tokens", "codex_agents", "models", "elapsed_h", "active_h",
           "review_rounds", "findings_blocking", "findings_should_fix", "findings_low", "findings_by_lens",
           "gate_runs", "escaped_bugs"])
COST_NOTE = "API-equivalent, Claude only (agents + orchestrator share); Codex unpriced"
ts = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def ids(text):
    """ABC-101, ABC-101/102, "ABC-101, 102 and 106"; not the project ID P-ABC-20."""
    out = set()
    for m in re.finditer(r"(?i)(?<!p-)\babc-(\d+)((?:\s*(?:,|\+|/|and)\s*\d{3}\b)*)", text or ""):
        out.add(int(m.group(1))); out.update(int(n) for n in re.findall(r"\d{3}", m.group(2)))
    return out


def cost(usage, price):
    """USD for one message's usage at one model's $/MTok; 0 when the model is unpriced."""
    if not price: return 0.0
    cc = usage.get("cache_creation") or {}
    w1h = cc.get("ephemeral_1h_input_tokens") or 0
    w5m = (usage.get("cache_creation_input_tokens") or 0) - w1h
    return ((usage.get("input_tokens") or 0) * price["input"] + w5m * price["cache_write_5m"]
            + w1h * price["cache_write_1h"] + (usage.get("cache_read_input_tokens") or 0) * price["cache_read"]
            + (usage.get("output_tokens") or 0) * price["output"]) / 1e6


def split(prs_of_agent):
    """An agent's share per PR: a combined gate counts 1/n toward each of its n PRs."""
    prs_of_agent = sorted(set(prs_of_agent))
    return {p: 1 / len(prs_of_agent) for p in prs_of_agent}


def union_hours(spans):
    spans = sorted(spans); tot = 0.0; cur = None
    for a, b in spans:
        if cur and a <= cur[1]: cur[1] = max(cur[1], b)
        else:
            if cur: tot += (cur[1] - cur[0]).total_seconds()
            cur = [a, b]
    return (tot + ((cur[1] - cur[0]).total_seconds() if cur else 0)) / 3600


def size_heuristic(files):
    mig = [f for f in files if f.startswith("supabase/migrations/")]
    if len(mig) > 1 or any(re.search(r"payment|payout|billing|lib/auth", f) for f in files): return "L"
    if mig or any(f.startswith("apps/web/app/api/") for f in files): return "M"
    return "S"


def skill_version(day, commit=None):
    """The top CHANGELOG entry on staging just before `commit` merged; else the newest dated on or before `day`."""
    text = subprocess.run(["git", "show", f"{commit}^1:.claude/skills/orchestrate-project/CHANGELOG.md"],
                          capture_output=True, text=True).stdout if commit else ""
    for line in text.splitlines() or open(os.path.join(HERE, "CHANGELOG.md")):
        m = re.match(r"- \*\*(v[\d.]+) \((\d{4}-\d\d-\d\d)\)", line)
        if m and m.group(2) <= day: return m.group(1)
    return ""


def owner(prs, i, t0=None):
    """The PR an agent started at t0 worked toward: not merged before it started, ID in its title or
    branch rather than only cited in the body, then the earliest merged. No t0: any PR with the ID."""
    live = [n for n in prs if i in prs[n]["ids"] and (t0 is None or ts(prs[n]["mergedAt"]) >= t0)]
    return min(live, key=lambda n: (i not in prs[n]["own"], prs[n]["mergedAt"], n)) if live else None


def review_counts(text):
    """(severity Counter, lens Counter, round) over a report's fenced JSON blocks, or None when none parses:
    a clean review ("findings": []) is zeros, not missing."""
    sev = collections.Counter(); lens = collections.Counter(); rnd = 0; ok = False
    for block in re.findall(r"```json\s*(\{.*?\})\s*```", text, re.S):
        try: j = json.loads(block)
        except ValueError: continue
        ok = True
        if isinstance(j.get("round"), int): rnd = max(rnd, j["round"])
        for fd in j.get("findings", []):
            if fd.get("kept", True):
                sev[fd.get("severity", "").upper()] += 1; lens[fd.get("lens", "?")] += 1
    return (sev, lens, rnd) if ok else None


def self_test():
    assert ids("ABC-101/102 gate") == {101, 102}
    assert ids("ABC-103, 104 and 105 implementer") == {103, 104, 105}
    assert ids("P-ABC-20 project") == set() and ids("abc-12 fix") == {12}
    assert split([5, 7, 5]) == {5: 0.5, 7: 0.5} and split([9]) == {9: 1.0}
    p = {"input": 4.0, "cache_write_5m": 5.0, "cache_write_1h": 8.0, "cache_read": 0.2, "output": 20.0}
    u = {"input_tokens": 1_000_000, "cache_creation_input_tokens": 2_000_000,
         "cache_creation": {"ephemeral_1h_input_tokens": 1_000_000}, "cache_read_input_tokens": 10_000_000,
         "output_tokens": 100_000}
    assert abs(cost(u, p) - (4 + 5 + 8 + 2 + 2)) < 1e-9 and cost(u, None) == 0
    t = lambda h: dt.datetime(2026, 12, 1, h, tzinfo=dt.timezone.utc)
    assert union_hours([(t(1), t(3)), (t(2), t(4)), (t(6), t(7))]) == 4
    assert size_heuristic(["apps/web/components/x.tsx"]) == "S"
    assert size_heuristic(["supabase/migrations/1.sql", "apps/web/x.ts"]) == "M"
    assert size_heuristic(["supabase/migrations/1.sql", "supabase/migrations/2.sql"]) == "L"
    prs = {7: {"ids": {101}, "own": {101}, "mergedAt": "2026-12-02T10:00:00Z"}}
    assert owner(prs, 101, t(1)) == 7 and owner(prs, 101, t(1).replace(day=3)) is None and owner(prs, 101) == 7
    j = lambda body: "x\n```json\n" + body + "\n```\n"
    assert review_counts(j('{"round": 2, "findings": []}')) == (collections.Counter(), collections.Counter(), 2)
    sev, lens, rnd = review_counts(j('{"round": 1, "findings": [{"severity": "blocking", "lens": "security"}, '
                                     '{"severity": "LOW", "lens": "codex", "kept": false}]}'))
    assert sev == {"BLOCKING": 1} and lens == {"security": 1} and rnd == 1
    assert review_counts("no block") is None and review_counts(j("{not json}")) is None
    print("self-test ok")


def med(xs):
    xs = [float(x) for x in xs if x not in ("", None)]
    return f"{statistics.median(xs):.1f}" if xs else "-"


def trend():
    rows = list(csv.DictReader(open(LEDGER)))
    for r in rows:
        r["agent_min"] = sum(float(r[f"min_{k}"] or 0) for k in ROLES)
        r["fix_share"] = float(r["min_fix"] or 0) / r["agent_min"] * 100 if r["agent_min"] else 0
        r["mix"] = "+".join(sorted({m.split(":")[0].replace("claude-", "").rsplit("-", 2)[0] if m.startswith("claude-")
                                    else "codex" for m in r["models"].split() if m})) or "-"
    for key, label in ((("skill_version", "size"), "Skill | Size"), (("mix", "size"), "Model mix | Size")):
        print(f"\n| {label} | n | Agent-min | Fix % | Active h | Cost $ | Review rounds | Blocking+should-fix |")
        print("|---|---|---|---|---|---|---|---|---|")
        groups = collections.defaultdict(list)
        for r in rows: groups[tuple(r[k] or "-" for k in key)].append(r)
        for k in sorted(groups, key=lambda k: (tuple(int(x) if x.isdigit() else x for x in re.split(r"(\d+)", k[0])), k[1])):
            g = groups[k]; n = len(g)
            fnd = [int(r["findings_blocking"]) + int(r["findings_should_fix"]) for r in g if r["findings_blocking"] != ""]
            print(f"| {k[0]} | {k[1]} | {n}{' (too few)' if n < 5 else ''} | {med(r['agent_min'] for r in g)} | "
                  f"{med(r['fix_share'] for r in g)} | {med(r['active_h'] for r in g)} | {med(r['cost_usd'] for r in g)} | "
                  f"{med(r['review_rounds'] for r in g)} | {med(fnd)} |")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since"); ap.add_argument("--run", default=""); ap.add_argument("--skill-version")
    ap.add_argument("--reviews-dir"); ap.add_argument("--project-dirs")
    ap.add_argument("--trend", action="store_true"); ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test: return self_test()
    if a.trend: return trend()
    if not a.since: ap.error("--since is required to update the ledger")
    since = dt.datetime.fromisoformat(a.since).replace(tzinfo=dt.timezone.utc)
    prices = json.load(open(PRICES))["models"]
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True, check=True).stdout.strip()
    root = os.path.dirname(common)
    # transcripts of the main checkout and of every worktree session (their project dirs share the prefix)
    pdirs = a.project_dirs.split(",") if a.project_dirs else glob.glob(os.path.expanduser(
        "~/.claude/projects/-" + root.strip("/").replace("/", "-").replace(".", "-") + "*"))

    prs = {}
    out = subprocess.run(["gh", "pr", "list", "--state", "merged", "--base", "staging", "--limit", "300", "--json",
                          "number,title,body,headRefName,createdAt,mergedAt,mergeCommit"],
                         capture_output=True, text=True, check=True).stdout
    for p in json.loads(out):
        if ts(p["createdAt"]) < since: continue
        # only the "Linear:" line(s): bodies cite follow-up and earlier issues everywhere else
        linear = "\n".join(l for l in (p["body"] or "").splitlines() if re.match(r"\W*linear\W*:", l, re.I))
        p["own"] = ids(p["title"]) | ids(p["headRefName"].replace("abc-", "ABC-"))
        p["ids"] = p["own"] | ids(linear)
        if p["ids"]: prs[p["number"]] = p

    def read(path):
        """(t0, t1, per-type tokens, cost, models Counter, cwds) of one transcript, plus timed messages."""
        t0 = t1 = None; tok = collections.Counter(); usd = 0.0; models = collections.Counter(); cwds = set()
        msgs = []; seen = set()
        for line in open(path, errors="ignore"):
            try: d = json.loads(line)
            except ValueError: continue
            if d.get("cwd"): cwds.add(d["cwd"])
            if not d.get("timestamp"): continue
            t = ts(d["timestamp"]); t0 = t0 or t; t1 = t
            msg = d.get("message")
            if d.get("type") != "assistant" or not isinstance(msg, dict): continue
            rid = d.get("requestId") or msg.get("id")
            if rid in seen or not msg.get("usage"): continue
            seen.add(rid); u = msg["usage"]; model = msg.get("model", "")
            if model.startswith("<"): continue  # synthetic messages
            c = cost(u, prices.get(model)); usd += c; models[model] += 1
            n = {"input": u.get("input_tokens") or 0, "cache_write": u.get("cache_creation_input_tokens") or 0,
                 "cache_read": u.get("cache_read_input_tokens") or 0, "output": u.get("output_tokens") or 0}
            tok.update(n); msgs.append((t, sum(n.values()), c))
        return t0, t1, tok, usd, models, cwds, msgs

    rows = []
    for pdir in pdirs:
        for meta in glob.glob(os.path.join(pdir, "*", "subagents", "*.meta.json")):
            path = meta[:-len(".meta.json")] + ".jsonl"
            if not os.path.exists(path) or os.path.getmtime(path) < since.timestamp(): continue
            m = json.load(open(meta))
            t0, t1, tok, usd, models, cwds, _ = read(path)
            if not t0 or t0 < since: continue
            desc = m.get("description", ""); low = desc.lower()
            if m.get("agentType") in ("migration-reviewer", "security-reviewer") or re.search(r"review|audit|verif", low): role = "review"
            elif re.search(r"gate|device|maestro|playwright|smoke|screenshot", low): role = "device"
            elif re.search(r"fix|flake", low): role = "fix"
            elif re.search(r"implement|merge|build|renumber", low): role = "build"
            else: role = "other"
            if "audit" in low: role = "audit"
            ms = re.match(r"\s*([MG]\d+)\b", desc)
            eff = m.get("effort") or "default"
            rows.append(dict(sess=meta.split(os.sep)[-3], depth=m.get("spawnDepth"), desc=desc, role=role,
                             share=split(o for o in (owner(prs, i, t0) for i in ids(desc)) if o),
                             ms=ms.group(1) if ms else None, t0=t0, t1=t1, tok=tok, usd=usd, cwds=cwds,
                             models={f"{k}:{eff}" for k in models}, codex=0, codex_n=0,
                             mins=(t1 - t0).total_seconds() / 60))
    for x in rows:
        if x["depth"] and x["depth"] > 1 and not (x["share"] or x["ms"]):
            par = [y for y in rows if y["sess"] == x["sess"] and y["depth"] == 1 and y["t0"] <= x["t0"] <= y["t1"]
                   and (y["share"] or y["ms"])]
            if par:
                p = max(par, key=lambda y: y["t0"]); x["share"], x["ms"] = p["share"], p["ms"]
                if p["role"] in ("review", "audit", "device"): x["role"] = p["role"]

    # Codex rollouts: credited to the innermost Claude agent whose window and checkout contain the rollout's start
    for f in glob.glob(os.path.expanduser("~/.codex/sessions/*/*/*/rollout-*.jsonl")):
        if os.path.getmtime(f) < since.timestamp(): continue
        start = cwd = model = eff = None; total = 0
        for line in open(f, errors="ignore"):
            try: d = json.loads(line)
            except ValueError: continue
            p = d.get("payload") or {}
            if d.get("type") == "session_meta": start, cwd = ts(p["timestamp"]), p.get("cwd")
            elif d.get("type") == "turn_context": model, eff = p.get("model"), p.get("effort")
            elif p.get("type") == "token_count" and p.get("info"):
                total = (p["info"].get("total_token_usage") or {}).get("total_tokens", total)
        hosts = [x for x in rows if start and x["t0"] <= start <= x["t1"] and cwd in x["cwds"]]
        if hosts:
            h = max(hosts, key=lambda x: (x["depth"] or 0, x["t0"]))
            h["codex"] += total; h["codex_n"] += 1; h["models"].add(f"{model}:{eff}")

    # orchestrator: each main-session message counts toward the PRs whose window (first agent to merge) holds it
    span = {}
    for n, p in prs.items():
        rs = [x for x in rows if n in x["share"]]
        if rs: span[n] = (min(x["t0"] for x in rs), ts(p["mergedAt"]))
    orch_tok, orch_usd = collections.Counter(), collections.Counter()
    for pdir in pdirs:
        for sess in {x["sess"] for x in rows}:
            path = os.path.join(pdir, sess + ".jsonl")
            if not os.path.exists(path): continue
            for t, n_tok, c in read(path)[6]:
                live = [n for n, (s, e) in span.items() if s <= t <= e]
                for n in live: orch_tok[n] += n_tok / len(live); orch_usd[n] += c / len(live)

    findings = collections.defaultdict(lambda: {"sev": collections.Counter(), "lens": collections.Counter(), "round": 0})
    if a.reviews_dir:
        for f in glob.glob(os.path.join(a.reviews_dir, "**", "*.md"), recursive=True):
            text = open(f, errors="ignore").read()
            name = re.sub(r"(?i)abc-?(\d)", r"ABC-\1", os.path.basename(f))
            mt = dt.datetime.fromtimestamp(os.path.getmtime(f), dt.timezone.utc)
            # a copied or restored report has a new mtime, past its PR's merge: fall back to the ID alone
            pr = next((o for o in (owner(prs, i, mt) or owner(prs, i) for i in sorted(ids(name) or ids(text[:300]))) if o), None)
            c = review_counts(text)
            same = sorted(n for n in prs if pr and prs[n]['own'] & prs[pr]['own'] & (ids(name) or ids(text[:300])))
            if len(same) > 1: print(f"WARNING review counted for #{pr} by file time, but {same} all carry its ID: {f}")
            if not (pr and c) and not re.search(r"fix|hand-?back", name, re.I): print(f"WARNING review not counted ({'no PR for its ID' if not pr else 'no fenced JSON'}): {f}")
            if pr and c:
                findings[pr]["sev"] += c[0]; findings[pr]["lens"] += c[1]; findings[pr]["round"] = max(findings[pr]["round"], c[2])

    files = lambda n: [f["path"] for f in json.loads(subprocess.run(
        ["gh", "pr", "view", str(n), "--json", "files"], capture_output=True, text=True, check=True).stdout)["files"]]
    runlogs = {os.path.basename(f)[11:-3]: open(f).read() for f in glob.glob(os.path.join(root, "docs/orchestration/runs/*.md"))}
    runlogs.update({os.path.basename(f)[:-len(".run-log.md")]: open(f).read()
                    for f in glob.glob(os.path.join(root + "-save", "orchestration", "*.run-log.md"))})
    ledger = {int(r["pr"]): r for r in csv.DictReader(open(LEDGER))} if os.path.exists(LEDGER) else {}
    for n, p in sorted(prs.items()):
        rs = [(x, x["share"][n]) for x in rows if n in x["share"]]
        if not rs: continue
        body_size = re.search(r"(?im)^\W*size\W*:\W*([SML])\b", p["body"] or "")
        by = collections.Counter(); tok = collections.Counter(); usd = orch_usd[n]; codex = codex_n = 0; models = set()
        for x, w in rs:
            by[x["role"]] += x["mins"] * w; usd += x["usd"] * w; codex += x["codex"] * w; codex_n += x["codex_n"] * w
            for k, v in x["tok"].items(): tok[k] += v * w
            models |= x["models"]
        old = ledger.get(n, {})
        if not body_size and not old.get("size"): print(f"WARNING #{n} has no 'Size:' line in its body; size guessed from its files")
        f = findings.get(n)
        ledger[n] = {
            "pr": n, "merged_at": p["mergedAt"], "issues": " ".join(f"ABC-{i}" for i in sorted(p["ids"])),
            "run": a.run or old.get("run") or next((s for s, t in sorted(runlogs.items()) if re.search(rf"#{n}\b", t)), ""),
            "skill_version": a.skill_version or old.get("skill_version") or skill_version(p["mergedAt"][:10], (p.get("mergeCommit") or {}).get("oid")),
            "size": body_size.group(1).upper() if body_size else old.get("size") or size_heuristic(files(n)),
            "size_source": "body" if body_size else old.get("size_source") if old.get("size") else "heuristic",
            **{f"min_{r}": f"{by[r]:.0f}" for r in ROLES},
            "orchestrator_tokens": f"{orch_tok[n]:.0f}",
            **{f"tok_{k}": f"{tok[k]:.0f}" for k in ("input", "cache_write", "cache_read", "output")},
            "cost_usd": f"{usd:.2f}", "cost_note": COST_NOTE, "codex_tokens": f"{codex:.0f}", "codex_agents": f"{codex_n:g}",
            "models": " ".join(sorted(models)),
            "elapsed_h": f"{(ts(p['mergedAt']) - span[n][0]).total_seconds() / 3600:.1f}",
            "active_h": f"{union_hours([(x['t0'], x['t1']) for x, _ in rs]):.1f}",
            # the reports' own round number when there is one: a retried or verifying review agent isn't a round
            "review_rounds": f"{(f and f['round']) or sum(w for x, w in rs if x['role'] == 'review' and x['depth'] == 1):g}",
            "findings_blocking": f["sev"]["BLOCKING"] if f else old.get("findings_blocking", ""),
            "findings_should_fix": f["sev"]["SHOULD-FIX"] if f else old.get("findings_should_fix", ""),
            "findings_low": f["sev"]["LOW"] if f else old.get("findings_low", ""),
            "findings_by_lens": " ".join(f"{k}:{v}" for k, v in sorted(f["lens"].items())) if f else old.get("findings_by_lens", ""),
            "gate_runs": f"{sum(w for x, w in rs if x['role'] == 'device' and x['depth'] == 1 and 'gate' in x['desc'].lower()):g}",
            "escaped_bugs": old.get("escaped_bugs", ""),  # filled at the retro from Linear
        }
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "w", newline="") as fh:
        w = csv.DictWriter(fh, COLS); w.writeheader()
        for n in sorted(ledger): w.writerow({k: ledger[n].get(k, "") for k in COLS})
    lost = [x for x in rows if not (x["share"] or x["ms"])]
    msr = [x for x in rows if x["ms"] and not x["share"]]
    print(f"Ledger: {len(ledger)} PRs in {os.path.relpath(LEDGER)}")
    print(f"Milestone work (M<n>/G<n>, not in the ledger): {len(msr)} agents, {sum(x['mins'] for x in msr):.0f} agent-min, "
          f"${sum(x['usd'] for x in msr):.0f}")
    print(f"Not attributed: {len(lost)} agents, {sum(x['mins'] for x in lost):.0f} agent-min, ${sum(x['usd'] for x in lost):.0f}"
          + (" (descriptions without a Linear ID or M<n>/G<n> prefix)" if lost else ""))


if __name__ == "__main__":
    main()
