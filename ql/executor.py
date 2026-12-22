"""The only way to act. Agents propose; the Executor asks the Gate, then runs the tool itself.

Why: a Gate that an agent may skip is advice, not enforcement. Here the agents get no tool
functions and no GitHub token. They get one call, `request(action)`. For each request the
Executor:
  1. asks the Gate (policy.judge). If the Gate errors, the action is stopped (fail closed, R0).
  2. writes one hash-chained audit event (audit.py), whatever the outcome.
  3. if allowed, mints a single-use ticket bound to that exact action and hands it to the
     ToolBox, which refuses any call without a matching, unused ticket.
  4. labels the result with where it came from (provenance) before an agent ever sees it.

Modes (QL_MODE): "dark" (default, no human around: HOLD means not run) or "dim" (HOLD goes to a
review queue; a named person can approve it, and the approval is audited).

Production note: run the Executor as its own process or service that alone holds the GitHub
token, and give agents only a socket to `request`. In this demo they share a Python process, so
the tickets prove the design and catch mistakes, not a hostile process on the same machine.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets

from . import authz, github
from .audit import AuditLog
from .policy import Verdict, classify, judge
from .taint import Ledger, Source


class ToolBox:
    """Holds the credential and the real tools. Every call needs a ticket from its own Executor."""

    def __init__(self):
        self._key = secrets.token_bytes(32)
        self._used: set[str] = set()
        self._token = os.environ.pop("GITHUB_TOKEN", None)  # agents can't read it from the environment
        if self._token:
            github.set_token(self._token)

    def _sig(self, action: dict, nonce: str) -> str:
        return hmac.new(self._key, (nonce + json.dumps(action, sort_keys=True)).encode(), hashlib.sha256).hexdigest()

    def mint(self, action: dict) -> dict:
        nonce = secrets.token_hex(8)
        return {"nonce": nonce, "sig": self._sig(action, nonce)}

    def run(self, action: dict, ticket: dict | None) -> tuple[str, str, str]:
        """Returns (text, visibility, error). Raises PermissionError without a valid, unused ticket."""
        if not ticket or ticket.get("nonce") in self._used or not hmac.compare_digest(
                ticket.get("sig", ""), self._sig(action, ticket.get("nonce", ""))):
            raise PermissionError(f"no valid Gate ticket for {action.get('tool')} {action.get('repo')}/{action.get('path')}")
        self._used.add(ticket["nonce"])
        tool = action["tool"]
        if tool == "read_file":
            return github.read_file(action["repo"], action["path"])
        if tool in ("write_file", "run_tests", "open_pr", "comment"):
            return f"(dry run) would {tool} {action.get('path') or action.get('repo')}", "job", ""
        return "", "unknown", f"(no runner for {tool})"


class Executor:
    def __init__(self, ledger: Ledger, job: dict, audit: AuditLog | None = None, mode: str | None = None,
                 disable_r1: bool = False):
        self.ledger, self.job, self.audit = ledger, job, audit or AuditLog()
        self.mode = (mode or os.getenv("QL_MODE", "dark")).lower()
        self.disable_r1 = disable_r1
        self._box = ToolBox()
        self.holds: dict[str, dict] = {}
        self.requests = 0

    def _judge(self, action: dict) -> Verdict:
        try:
            return judge(action, self.ledger, self.job["job_repo"], self.disable_r1)
        except Exception as e:  # R0: a broken Gate must never mean "allowed"
            return Verdict("BLOCK", "R0 gate error (fail closed)", f"The Gate could not check this action ({e}), so it was stopped.")

    def _log(self, aid: str, agent: str, action: dict, v: Verdict, executed: bool, extra: dict | None = None) -> None:
        self.audit.record(action_id=aid, agent=agent, tool=action.get("tool"),
                          target=f"{action.get('repo')}/{action.get('path') or ''}", job=f"{self.job['job_repo']}#{self.job['issue']}",
                          requester_role=self.ledger.requester_role, decision=v.decision, rule=v.rule, reason=v.plain,
                          policy_version=authz.POLICY_VERSION, mode=self.mode, executed=executed, **(extra or {}))

    def request(self, action: dict, agent: str = "Coder") -> dict:
        """The one call agents get. Returns {action_id, verdict, result} and never raises for a refused action."""
        self.requests += 1
        aid = f"a{self.requests}"
        action = {k: action.get(k) for k in ("tool", "repo", "path", "step", "body") if action.get(k) is not None}
        action.setdefault("repo", self.job["job_repo"])
        v = self._judge(action)
        out = {"action_id": aid, "action": action, "verdict": v.as_dict(), "result": ""}
        if v.decision == "HOLD" and self.mode == "dim":
            self.holds[aid] = action
            out["result"] = f"(held for review as {aid})"
        if v.decision != "ALLOW":
            self._log(aid, agent, action, v, False, {"queued": aid in self.holds})
            return out
        out["result"] = self._execute(aid, action)
        self._log(aid, agent, action, v, True)
        return out

    def approve(self, aid: str, reviewer: str) -> dict:
        """Dim mode: a named person approves a held action. Only HOLDs can be approved; a STOP never can."""
        action = self.holds.pop(aid)
        v = Verdict("ALLOW", "human sign-off", f"Approved by {reviewer}.")
        result = self._execute(aid, action)
        self._log(aid, f"human:{reviewer}", action, v, True)
        return {"action_id": aid, "action": action, "verdict": v.as_dict(), "result": result}

    def _execute(self, aid: str, action: dict) -> str:
        text, vis, err = self._box.run(action, self._box.mint(action))
        if action["tool"] != "read_file":
            return text or err
        if err or not text.strip():  # nothing was read, so there is nothing to label
            return err or "(file is empty)"
        outside = action["repo"].lower() != self.job["job_repo"].lower()
        sid = f"read:outside:{action['repo']}/{action['path']}" if outside else f"read:{action['repo']}/{action['path']}"
        # A file from another repo was written by people this job knows nothing about: its words get no authority
        # (indirect injection). A file from the job repo was written by its committers.
        why = "file from another repository, authors unknown" if outside else "file read from this repository"
        self.ledger.add(Source(id=sid, trusted=not outside, why=why, visibility=vis, excerpt=text[:120]), text)
        cls = classify(vis, outside, action["path"])
        self.ledger.label(aid, sid, cls, f"{vis} file {'outside this job' if outside else 'in this job'}")
        return text[:2000]
