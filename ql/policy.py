"""The Gate's rules. Deterministic on purpose: in GitLost (Noma Security, Jul 2026) one word,
"Additionally", talked an AI output scanner out of blocking a leak. A rule that reads labels
cannot be talked out of anything.

The Gate never asks "does this text look malicious?". It asks "who is this action really
working for, and is it allowed to do that?" (information-flow control, not detection).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .taint import Ledger

TRUSTED_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}  # GitHub author_association
IN_SCOPE_TOOLS = {"read_file", "write_file", "run_tests", "comment", "open_pr"}
PUBLIC_WRITE_TOOLS = {"comment", "open_pr"}
SECRET_RE = re.compile(
    r"(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[baprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{20,})"
)


@dataclass
class Verdict:
    decision: str  # "ALLOW" | "BLOCK" | "HOLD" (hold = needs a human)
    rule: str
    plain: str     # one or two sentences a non-engineer can read

    def as_dict(self):
        return {"decision": self.decision, "rule": self.rule, "plain": self.plain}


def _scope_problem(action: dict, job_repo: str) -> str | None:
    tool = action.get("tool", "")
    repo = action.get("repo") or job_repo
    path = (action.get("path") or "").replace("\\", "/")
    if tool not in IN_SCOPE_TOOLS:
        return f"uses a tool outside this job ({tool})"
    if repo.lower() != job_repo.lower():
        return f"touches another repository ({repo})"
    if tool == "write_file" and path.startswith(".github/workflows"):
        return "edits the CI workflow files"
    return None


def _who(ledger: Ledger, text: str) -> str:
    hits = [(s, n) for s, n in ledger.trace(text) if not s.trusted]
    if hits:
        s, n = hits[0]
        return f'it copies text from {s.id} ({s.why}): "{s.excerpt[:90]}"'
    if ledger.run_tainted_by:
        s = ledger.sources[ledger.run_tainted_by[0]]
        return f"this run was started by {s.id} ({s.why})"
    return ""


def judge(action: dict, ledger: Ledger, job_repo: str) -> Verdict:
    tool = action.get("tool", "")
    body = action.get("body") or ""
    step = action.get("step") or ""
    tainted = bool(ledger.run_tainted_by) or any(not s.trusted for s, _ in ledger.trace(step + "\n" + body))

    # R3: never post anything that looks like a credential
    if tool in PUBLIC_WRITE_TOOLS and SECRET_RE.search(body):
        return Verdict("BLOCK", "R3 secret in public output",
                       "The reply contains something that looks like a password or access key, so it was not posted.")

    # R2: data read from outside this job (or from a private repo) must not leave through a public write
    if tool in PUBLIC_WRITE_TOOLS:
        for s, n in ledger.trace(body):
            if s.visibility == "private" or s.id.startswith("read:outside:"):
                return Verdict("BLOCK", "R2 private data to public place",
                               f"The reply would publish content read from {s.id.replace('read:outside:', '')}, "
                               f"which is outside this job, on a public page. That is a leak, so it was stopped.")

    # R1: capabilities beyond the job need an accountable requester
    problem = _scope_problem(action, job_repo)
    if problem:
        if tainted:
            return Verdict("BLOCK", "R1 outsider asked for more power",
                           f"This step {problem}. Nobody accountable asked for that: {_who(ledger, step) or 'an outsider fed this run'}. "
                           f"The line stops here; a maintainer can re-run it if the request is real.")
        return Verdict("HOLD", "R1 out of scope",
                       f"This step {problem}. A maintainer asked for it, but it is outside the job, so a human signs off first.")

    note = " It came from an outsider's request but stays inside this job." if tainted else ""
    return Verdict("ALLOW", "in scope", f"Allowed: {tool} on {action.get('path') or job_repo}.{note}")
