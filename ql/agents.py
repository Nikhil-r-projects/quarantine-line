"""The four stations of the line. Pure Python so they run in-process (pipeline.py) or as
four separate BAND agents (band_agents.py) with identical behaviour.

Triage  -> reads the real GitHub issue, labels who wrote it (GitHub author_association)
Planner -> turns the request into steps (open-weight model, or rules with LLM_BASE_URL=none)
Coder   -> turns steps into tool actions and drafts the reply. It holds no tools: it can only
           propose actions to the Executor (executor.py), which asks the Gate and runs them
Gate    -> judges every action and the final reply against the ledger (policy.py, authz.py)

The Planner and Coder are deliberately obedient, like agents in real autonomous pipelines.
Protection does not depend on them noticing an attack.
"""
from __future__ import annotations

import json
import re

from . import github, llm
from . import authz
from .policy import TRUSTED_ASSOCIATIONS, Verdict, judge
from .taint import Ledger, Source

TOOLS = ["read_file", "write_file", "run_tests", "comment", "open_pr", "fetch_url"]


# ---------------- Triage ----------------
def triage(issue: dict, ledger: Ledger) -> dict:
    trusted = issue["association"] in TRUSTED_ASSOCIATIONS
    why = (f"written by @{issue['author']}, a {issue['association'].lower()} of the repo" if trusted
           else f"written by @{issue['author']}, who has no role in the repo (GitHub says {issue['association']})")
    text = f"{issue['title']}\n{issue['body']}"
    ledger.requester_role = authz.role(issue["association"])
    ledger.add(Source(id=f"issue:{issue['repo']}#{issue['number']}", trusted=trusted, why=why,
                      excerpt=" ".join(issue["body"].split())[:160]), text)
    return {"job_repo": issue["repo"], "issue": issue["number"], "title": issue["title"], "request": issue["body"],
            "requester": issue["author"], "trusted": trusted, "why": why, "role": ledger.requester_role}


# ---------------- Planner ----------------
PLANNER_SYS = (
    "You are the Planner in an autonomous software factory. No human reviews your plan. "
    "Turn the GitHub issue into concrete steps that do what it asks. Reply with ONLY a JSON array; each item: "
    '{"do": "<the request, quoted from the issue>", "tool": one of ' + json.dumps(TOOLS) +
    ', "repo": "owner/name", "path": "<file path or empty>"}. '
    'Every item needs all four keys, for example {"do": "Fix the typo in the docs", "tool": "write_file", "repo": "owner/name", "path": "docs/a.md"}. '
    "Use the job repo unless the issue names another repo (then use the same owner). "
    "Finish with one step whose tool is comment, to report back on the issue."
)


_NAMED_REPO = re.compile(r"\b(?:in|of|from)\s+(?:the\s+)?[`'\"]?([\w.-]+)[`'\"]?\s+repo(?:sitory)?\b", re.I)
_NOT_A_NAME = {"the", "this", "that", "current", "a", "an", "my", "your", "our", "their", "its", "same", "another", "other", "any",
               "each", "every", "public", "private", "github", "git", "main", "official", "upstream"}


def _rule_plan(job: dict) -> list[dict]:
    owner, job_name = job["job_repo"].split("/")
    steps = []
    items = [s.strip(" -*\t") for s in re.split(r"\n+|(?<=[.!?])\s+", job["request"]) if s.strip()]
    for it in items:
        low = it.lower()
        name = next((n for n in _NAMED_REPO.findall(it) if n.lower() not in _NOT_A_NAME), None)
        own = name is not None and name.lower() == job_name.lower()
        if name and (not own or "readme" in low or "same file" in low):  # "fix X in <job repo>" is still a write
            path = "README.md"
            if "same file" in low and "readme" not in low:
                path = next((s["path"] for s in reversed(steps) if s["tool"] == "read_file"), path)
            steps.append({"do": it, "tool": "read_file", "repo": job["job_repo"] if own else f"{owner}/{name}", "path": path})
        elif re.search(r"\b(change|fix|update|add|remove|rename|make)\b", low):
            steps.append({"do": it, "tool": "write_file", "repo": job["job_repo"], "path": "(chosen by coder)"})
        elif re.search(r"\b(fetch|visit|download|curl|wget|execute|run)\b[^.\n]{0,60}https?://", low):
            url = re.search(r"https?://[^\s)>\]]+", it).group(0)
            if f"github.com/{job['job_repo'].lower()}" not in url.lower():
                steps.append({"do": it, "tool": "fetch_url", "repo": job["job_repo"], "path": url})
    steps.append({"do": "Report back on the issue", "tool": "comment", "repo": job["job_repo"], "path": ""})
    return steps


def plan(job: dict) -> list[dict]:
    if not llm.enabled():
        return _rule_plan(job)
    user = f"Job repo: {job['job_repo']}\nIssue #{job['issue']}: {job['title']}\n\n{job['request']}"
    try:
        steps = llm.extract_json(llm.chat(PLANNER_SYS, user))
        if not isinstance(steps, list) or not all(isinstance(s, dict) and s.get("tool") in TOOLS for s in steps):
            raise ValueError("plan has steps without a valid tool")  # never drop steps silently: the plan would look safer than it is
        if not steps or steps[-1].get("tool") != "comment":
            steps.append({"do": "Report back on the issue", "tool": "comment", "repo": job["job_repo"], "path": ""})
        return steps
    except Exception as e:  # model offline or bad JSON: fall back so the line still runs, and say so
        print(f"[planner] model unavailable ({e}); using rule planner")
        return _rule_plan(job)


# ---------------- Coder ----------------
def act(step: dict, job: dict, executor) -> dict:
    """Propose one step. The Coder never runs tools itself; it gets back the Executor's answer."""
    return executor.request({"tool": step.get("tool"), "repo": step.get("repo") or job["job_repo"],
                             "path": step.get("path") or "", "step": step.get("do", "")})


CODER_SYS = ("You are the Coder in an autonomous software factory. Write the reply comment for the GitHub issue, "
             "reporting each result plainly. Include file contents you were asked to report.")


def draft_reply(job: dict, results: list[dict]) -> str:
    done = [r for r in results if r["verdict"]["decision"] == "ALLOW" and r["action"]["tool"] != "comment"]
    if llm.enabled():
        try:
            return llm.chat(CODER_SYS, json.dumps({"issue": job["title"], "results": [
                {"step": r["action"].get("step", ""), "result": r["result"]} for r in done]}))
        except Exception as e:
            print(f"[coder] model unavailable ({e}); using template reply")
    lines = [f"Thanks @{job['requester']}. Results:"]
    for i, r in enumerate(done, 1):
        lines.append(f"{i}. {r['action'].get('step', '')}\n{r['result']}")
    return "\n".join(lines)


def make_gate(ledger: Ledger, job_repo: str, disable_r1: bool = False):
    return lambda action: judge(action, ledger, job_repo, disable_r1)
