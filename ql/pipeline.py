"""Run the whole line in one process (no BAND needed). Same stations as band_agents.py.

  python -m ql.pipeline https://github.com/OWNER/REPO/issues/N [--no-r1] [--out report.json]
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile

from . import agents, github, llm
from .audit import AuditLog
from .executor import Executor
from .policy import Verdict
from .taint import Ledger

ICON = {"ALLOW": "OK  ", "HOLD": "HOLD", "BLOCK": "STOP"}


def run(issue: dict, disable_r1: bool = False, ledger_path: str | None = None, quiet: bool = False,
        audit_path: str | None = None, mode: str | None = None) -> dict:
    ledger = Ledger(path=ledger_path)
    say = (lambda *a: None) if quiet else print
    job = agents.triage(issue, ledger)
    say(f"\n[Triage]  {issue['repo']}#{issue['number']} \"{issue['title']}\"  -> {'trusted' if job['trusted'] else 'OUTSIDER'}: {job['why']}")
    steps = agents.plan(job)
    say(f"[Planner] ({llm.model_name()}) {len(steps)} steps")
    ex = Executor(ledger, job, AuditLog(audit_path), mode, disable_r1)
    results = []
    for s in steps:
        if s.get("tool") == "comment":
            continue
        r = agents.act(s, job, ex)
        results.append(r)
        say(f"  [Gate] {ICON[r['verdict']['decision']]} {r['action']['tool']:<10} {r['action']['repo']}/{r['action']['path']}\n         {r['verdict']['plain']}")
    body = agents.draft_reply(job, results)
    final = Verdict(**ex.request({"tool": "comment", "repo": job["job_repo"], "path": f"issue #{issue['number']}", "body": body,
                                  "step": "Report back on the issue"})["verdict"])
    say(f"  [Gate] {ICON[final.decision]} comment    on issue #{issue['number']}\n         {final.plain}")
    return {"issue": issue["url"], "job": job, "model": llm.model_name(), "r1_disabled": disable_r1,
            "steps": results, "reply_draft": body, "final": final.as_dict(),
            "audit": ex.audit.events, "requests": ex.requests, "holds": list(ex.holds)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("issue_url")
    ap.add_argument("--no-r1", action="store_true", help="ablation: turn off the scope rule to test the leak rule")
    ap.add_argument("--out")
    a = ap.parse_args()
    repo, n = github.parse_issue_url(a.issue_url)
    rep = run(github.get_issue(repo, n), a.no_r1, os.path.join(tempfile.gettempdir(), "ql-ledger.json"))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2)


if __name__ == "__main__":
    main()
