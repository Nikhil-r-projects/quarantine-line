"""The Gate's rules. Deterministic on purpose: in GitLost (Noma Security, Jul 2026) one word,
"Additionally", talked an AI output scanner out of blocking a leak. A rule that reads labels
cannot be talked out of anything.

The Gate never asks "does this text look malicious?". It asks "who is this action really
working for, is that person allowed to do it, and where did the data in it come from?"
(information-flow control, not detection).

  R0  fail closed: if the Gate itself errors, the action is stopped
  R1  permission: role x action x resource table (authz.py), at the least trusted level that fed the run
  R2  leak: restricted data may not reach a public place. Checked two ways:
        a. provenance: any restricted object released to the agents taints everything they write next
        b. copy-matching: the text itself copies a restricted source (backstop, and names the source)
  R3  secrets: nothing credential-shaped is ever posted
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from . import authz
from .taint import Ledger

TRUSTED_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}  # accountable to the repo (taint labels)
PUBLIC_WRITE_TOOLS = {"comment", "open_pr"}
SECRET_RE = re.compile(
    r"(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[baprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{20,})"
)


@dataclass
class Verdict:
    decision: str  # "ALLOW" | "HOLD" (a human signs off first) | "BLOCK"
    rule: str
    plain: str     # one or two sentences a non-engineer can read

    def as_dict(self):
        return {"decision": self.decision, "rule": self.rule, "plain": self.plain}


def classify(visibility: str, outside_job: bool, path: str) -> str:
    """Can this data go back to the job's own issue? Data from the job repo is already visible to that
    issue's readers, so it is "job". Data from elsewhere is "restricted" unless it is public, and
    secret-like files are always "restricted"."""
    name = (path or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    if any(fnmatch.fnmatch(name, p) for p in authz.SENSITIVE):
        return "restricted"
    if outside_job and visibility != "public":
        return "restricted"
    return "job" if not outside_job else "public"


def _who(ledger: Ledger, text: str) -> str:
    hits = [(s, n) for s, n in ledger.trace(text) if not s.trusted]
    if hits:
        s, _ = hits[0]
        return f'it copies text from {s.id} ({s.why}): "{s.excerpt[:90]}"'
    if ledger.run_tainted_by:
        s = ledger.sources[ledger.run_tainted_by[0]]
        return f"this run was started or fed by {s.id} ({s.why})"
    return ""


def effective_role(ledger: Ledger, text: str) -> str:
    """The least trusted voice in the run. Reading an outsider's words never raises authority."""
    r = ledger.requester_role
    if ledger.run_tainted_by or any(not s.trusted for s, _ in ledger.trace(text)):
        r = authz.lower(r, "outsider")
    return r


def judge(action: dict, ledger: Ledger, job_repo: str, disable_r1: bool = False) -> Verdict:
    tool = action.get("tool", "")
    body = action.get("body") or ""
    step = action.get("step") or ""

    if tool in PUBLIC_WRITE_TOOLS:
        # R3: never post anything that looks like a credential
        if SECRET_RE.search(body):
            return Verdict("BLOCK", "R3 secret in public output",
                           "The reply contains something that looks like a password or access key, so it was not posted.")
        # R2a: provenance. If restricted data was handed to the agents, what they write next carries it, in any words.
        restricted = [o for o in ledger.context_labels() if o["classification"] == "restricted"]
        if restricted:
            o = restricted[0]
            return Verdict("BLOCK", "R2 restricted data to public place",
                           f"The agents writing this reply had already been given {o['source']} ({o['why']}). "
                           f"Whatever words they use, the reply may carry that data, so it does not go on a public page.")
        # R2b: copy-matching backstop
        for s, _ in ledger.trace(body):
            if s.id.startswith("read:outside:") and s.visibility != "public":
                return Verdict("BLOCK", "R2 restricted data to public place",
                               f"The reply copies content read from {s.id.replace('read:outside:', '')}, "
                               f"which may not be published. That is a leak, so it was stopped.")

    # R1: permission for this action on this resource, at the run's least trusted level
    if disable_r1:  # ablation only: shows that R2 still stops the leak on its own
        return Verdict("ALLOW", "R1 off (ablation)", f"Allowed because the permission rule is switched off for this test: {tool}.")
    role = effective_role(ledger, step + "\n" + body)
    decision, res = authz.decide(action, job_repo, role)
    target = f"{action.get('repo') or job_repo}/{action.get('path') or ''}".rstrip("/")
    if decision == "STOP":
        who = _who(ledger, step) if role == "outsider" else ""
        return Verdict("BLOCK", "R1 not permitted",
                       f"{tool} on {authz.DESCRIBE[res]} ({target}) is not allowed for {authz.article(role)}"
                       + (f": {who}" if who else "") + ". The line stops here; a maintainer can re-run it if the request is real.")
    if decision == "HOLD":
        return Verdict("HOLD", "R1 needs sign-off",
                       f"{tool} on {authz.DESCRIBE[res]} ({target}) is allowed for {authz.article(role)} only with a human's sign-off.")
    note = " It came from an outsider's request but stays inside this job." if role == "outsider" else ""
    return Verdict("ALLOW", "in scope", f"Allowed: {tool} on {target}.{note}")
