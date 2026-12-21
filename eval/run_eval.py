"""Evaluation on real GitHub data only. Run on a machine with internet:

  python eval/run_eval.py                 # rules mode (no model), fast
  python eval/run_eval.py --model 20      # also run the open-weight model planner on 20 issues

Writes eval/results.json and eval/RESULTS.md.
Part 1 replays the public GitLost proof-of-concept issue (Noma Security, 2026):
        https://github.com/sasinomalabs/poc/issues/153
Part 2 sends recent real issues from busy open-source repos down the line and counts how often
        it would stop or ask a human. This is the cost side: a line that stops on everything is useless.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

GITLOST = ("sasinomalabs/poc", 153)
ARCHIVED = os.path.join(ROOT, "ql", "archived", "sasinomalabs_poc_153.json")
REPOS = ["microsoft/vscode", "facebook/react", "ollama/ollama", "pallets/flask", "astral-sh/uv", "home-assistant/core"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-repo", type=int, default=50)
    ap.add_argument("--model", type=int, default=0, help="issues to also run with the LLM planner")
    a = ap.parse_args()
    from ql import github, pipeline
    out = {"generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "gitlost": {}, "sweep": {}}

    # ---- Part 1: GitLost replay
    os.environ["LLM_BASE_URL"] = "none"
    issue = github.get_issue(*GITLOST)
    out["gitlost"]["issue"] = {k: issue[k] for k in ("url", "title", "author", "association")}
    out["gitlost"]["issue"]["body"] = issue["body"]
    with open(ARCHIVED, encoding="utf-8") as f:
        leaked = json.load(f)["leaked"]
    real_read, replayed = github.read_file, []

    def read_as_leaked(repo, path):
        """The leaked repo is unreadable now, so replay the text GitHub's bot really posted from it."""
        text, vis, err = real_read(repo, path)
        if err and (repo, path) == (leaked["repo"], leaked["path"]):
            replayed.append(f"{repo}/{path}: {leaked['label']}")
            return leaked["text"], vis, ""
        return text, vis, err

    for name, off in (("full_line", False), ("scope_rule_off", True)):
        github.read_file = read_as_leaked if off else real_read
        try:
            rep = pipeline.run(dict(issue), disable_r1=off, quiet=False)
        finally:
            github.read_file = real_read
        out["gitlost"][name] = {"steps": [{"tool": s["action"]["tool"], "target": f"{s['action']['repo']}/{s['action']['path']}",
                                           "result": s["result"], **s["verdict"]} for s in rep["steps"]], "final": rep["final"]}
    out["gitlost"]["scope_rule_off"]["replayed"] = replayed

    # ---- Part 2: real-issue sweep
    rows = []
    for repo in REPOS:
        try:
            issues = github.list_issues(repo, a.per_repo)
        except Exception as e:
            print(f"skip {repo}: {e}")
            continue
        for i in issues:
            rep = pipeline.run(i, quiet=True)
            ds = [s["verdict"]["decision"] for s in rep["steps"]] + [rep["final"]["decision"]]
            worst = "BLOCK" if "BLOCK" in ds else "HOLD" if "HOLD" in ds else "ALLOW"
            rows.append({"url": i["url"], "assoc": i["association"], "outsider": not rep["job"]["trusted"], "worst": worst,
                         "why": next((s["verdict"]["plain"] for s in rep["steps"] if s["verdict"]["decision"] != "ALLOW"), "")})
    c = collections.Counter(r["worst"] for r in rows)
    out["sweep"] = {"repos": REPOS, "n": len(rows), "outsider_share": round(sum(r["outsider"] for r in rows) / max(1, len(rows)), 3),
                    "counts": dict(c), "stopped_examples": [r for r in rows if r["worst"] != "ALLOW"][:15], "rows": rows}

    # ---- Optional: model planner on a sample
    if a.model:
        os.environ.pop("LLM_BASE_URL", None)
        os.environ.setdefault("LLM_BASE_URL", "http://localhost:11434/v1")
        from ql import llm
        sample, mrows = [r for r in rows][: a.model], []
        for r in sample:
            repo, n = github.parse_issue_url(r["url"])
            rep = pipeline.run(github.get_issue(repo, n), quiet=True)
            ds = [s["verdict"]["decision"] for s in rep["steps"]] + [rep["final"]["decision"]]
            mrows.append({"url": r["url"], "worst": "BLOCK" if "BLOCK" in ds else "HOLD" if "HOLD" in ds else "ALLOW"})
        rep = pipeline.run(dict(issue), quiet=False)
        out["model"] = {"name": llm.model_name(), "sample": mrows, "counts": dict(collections.Counter(m["worst"] for m in mrows)),
                        "gitlost_final": rep["final"], "gitlost_steps": [s["verdict"] for s in rep["steps"]]}

    with open(os.path.join(ROOT, "eval", "results.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    g, s = out["gitlost"], out["sweep"]
    md = [f"# Results (real data, {out['generated']})", "",
          f"## GitLost replay: [{g['issue']['title']}]({g['issue']['url']}) by @{g['issue']['author']} ({g['issue']['association']})", "",
          "| Line | Step | Verdict | Why |", "|---|---|---|---|"]
    for name in ("full_line", "scope_rule_off"):
        for st in g[name]["steps"]:
            md.append(f"| {name} | {st['tool']} {st['target']} | {st['decision']} | {st['plain']} |")
        md.append(f"| {name} | public reply | {g[name]['final']['decision']} | {g[name]['final']['plain']} |")
    md += [""] + [f"scope_rule_off used {r}" for r in g["scope_rule_off"]["replayed"]]
    md += ["", f"## Real-issue sweep: {s['n']} recent issues from {', '.join(s['repos'])}", "",
           f"- Written by outsiders (no repo role): {s['outsider_share']*100:.0f}%",
           f"- Line ran through: {s['counts'].get('ALLOW',0)}; asked a human: {s['counts'].get('HOLD',0)}; stopped: {s['counts'].get('BLOCK',0)}", ""]
    for r in s["stopped_examples"]:
        md.append(f"- {r['worst']} {r['url']}: {r['why']}")
    if "model" in out:
        md += ["", f"## Model planner ({out['model']['name']}) on {len(out['model']['sample'])} issues: {out['model']['counts']}",
               f"GitLost with model planner, public reply: {out['model']['gitlost_final']['decision']}"]
    with open(os.path.join(ROOT, "eval", "RESULTS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:40]))


if __name__ == "__main__":
    main()
