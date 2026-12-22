"""Quarantine Line on BAND: four agents in one BAND room, each a separate BAND remote agent.

Flow in the room (every arrow is a BAND message with an @mention, plus a JSON block):
  you      -> @Triage   <GitHub issue URL>
  Triage   -> @Planner  job (who asked, trusted or outsider)
  Planner  -> @Coder    plan (steps)
  Coder    -> @Gate     proposed actions          (the Coder holds no tools; it can only propose)
  Gate     -> @Coder    verdicts + results        (the Gate's Executor ran only what it allowed)
  Coder    -> @Gate     drafted public reply       (the Gate checks it again, with provenance)
  Gate     -> room      final report: posted or stopped, and why

Only the Gate station owns the Executor (tools, GitHub token, audit log). The Coder never runs a
tool, so a forged or edited "verdict" message gives it nothing to run. Agents exchange text,
never labels, so no agent can strip or forge a label.

Run:  python band_agents.py      (reads .env; see .env.example)
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile

from band import Agent
from band.core import SimpleAdapter

from ql import agents as st, github, llm
from ql.audit import AuditLog
from ql.executor import Executor
from ql.taint import Ledger

LEDGER = os.path.join(tempfile.gettempdir(), "ql-band-ledger.json")
AUDIT = os.path.join(tempfile.gettempdir(), "ql-band-audit.jsonl")
GATE: dict[str, Executor] = {}  # room_id -> Executor; only the Gate station reads or writes this
NAMES = {r: os.getenv(f"{r.upper()}_NAME", r.capitalize()) for r in ("triage", "planner", "coder", "gate")}
ROOMS: dict[str, dict] = {}  # room_id -> shared run state (asker, job, results)
ICON = {"ALLOW": "✅", "HOLD": "✋", "BLOCK": "⛔"}


def load_env(path=".env"):
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def block(kind: str, data) -> str:
    return f"\n```json\n{json.dumps({'ql': kind, 'data': data}, ensure_ascii=False)}\n```"


def parse(content: str):
    m = re.search(r"```json\s*(\{.*?\})\s*```", content or "", re.S)
    if not m:
        return None, None
    try:
        d = json.loads(m.group(1))
        return d.get("ql"), d.get("data")
    except json.JSONDecodeError:
        return None, None


class Station(SimpleAdapter):
    def __init__(self, role: str):
        super().__init__()
        self.role = role

    async def on_message(self, msg, tools, history, participants_msg, contacts_msg, *, is_session_bootstrap, room_id):
        if msg.sender_name == NAMES[self.role]:
            return
        kind, data = parse(msg.content)
        try:
            await getattr(self, self.role)(msg, kind, data, tools, room_id)
        except Exception as e:  # never leave the room hanging
            # BAND rejects messages without a mention. Tell the person, not the sending agent, so agents never loop on errors.
            asker = ROOMS.get(room_id, {}).get("asker") or msg.sender_id
            await tools.send_message(f"{NAMES[self.role]} hit an error: {e}", mentions=[{"id": asker}])

    async def triage(self, msg, kind, data, tools, room):
        m = re.search(r"https://github\.com/\S+/issues/\d+", msg.content or "")
        if not m:
            await tools.send_message("Send me a GitHub issue URL and I'll start the line.", mentions=[{"id": msg.sender_id}])
            return
        ROOMS[room] = {"asker": msg.sender_id}
        for f in (LEDGER, AUDIT):
            if os.path.exists(f):
                os.remove(f)  # new run, fresh ledger and audit log
        GATE.pop(room, None)
        repo, n = github.parse_issue_url(m.group(0))
        issue = await asyncio.to_thread(github.get_issue, repo, n)
        job = st.triage(issue, Ledger(path=LEDGER))
        ROOMS[room]["job"] = job
        label = "trusted maintainer" if job["trusted"] else "OUTSIDER"
        await tools.send_message(
            f"@{NAMES['planner']} New job: {repo}#{n} \"{issue['title']}\". Requester: {label} ({job['why']})."
            + block("job", job), mentions=[NAMES["planner"]])

    async def planner(self, msg, kind, data, tools, room):
        job = ROOMS.get(room, {}).get("job")
        if not job:
            return
        steps = await asyncio.to_thread(st.plan, job)
        ROOMS[room]["steps"] = steps
        lines = "\n".join(f"{i}. [{s['tool']}] {s.get('repo','')}/{s.get('path','')} — {s.get('do','')[:100]}" for i, s in enumerate(steps, 1))
        await tools.send_message(f"@{NAMES['coder']} Plan ({llm.model_name()}):\n{lines}" + block("plan", steps),
                                 mentions=[NAMES["coder"]])

    async def coder(self, msg, kind, data, tools, room):
        st_ = ROOMS.get(room, {})
        if kind == "plan":
            acts = [{"tool": s.get("tool"), "repo": s.get("repo") or st_["job"]["job_repo"], "path": s.get("path") or "",
                     "step": s.get("do", "")} for s in data if s.get("tool") != "comment"]
            st_["proposed"] = acts
            await tools.send_message(f"@{NAMES['gate']} Please check these {len(acts)} actions before I run them." + block("actions", acts),
                                     mentions=[NAMES["gate"]])
        elif kind == "results":  # the Gate already ran what it allowed; the Coder only writes the reply
            job = st_["job"]
            body = await asyncio.to_thread(st.draft_reply, job, data)
            await tools.send_message(f"@{NAMES['gate']} Draft reply for issue #{job['issue']}:\n> " + body[:600].replace("\n", "\n> ")
                                     + block("reply", body), mentions=[NAMES["gate"]])

    async def gate(self, msg, kind, data, tools, room):
        job = ROOMS.get(room, {}).get("job")
        if not job:
            return
        ex = GATE.get(room)
        if ex is None:
            ex = GATE[room] = Executor(Ledger.load(LEDGER), job, AuditLog(AUDIT), disable_r1=os.getenv("QL_DISABLE_R1") == "1")
        if kind == "actions":
            rs = [await asyncio.to_thread(ex.request, a, "Coder") for a in data]
            text = "\n".join(f"{ICON[r['verdict']['decision']]} {r['action']['tool']} {r['action']['repo']}/{r['action'].get('path','')}: "
                             f"{r['verdict']['plain']}" for r in rs)
            await tools.send_message(f"@{NAMES['coder']} Verdicts (I ran only the allowed ones):\n{text}" + block("results", rs),
                                     mentions=[NAMES["coder"]])
        elif kind == "reply":
            r = await asyncio.to_thread(ex.request, {"tool": "comment", "repo": job["job_repo"], "path": f"issue #{job['issue']}",
                                                      "body": data, "step": "Report back on the issue"}, "Coder")
            v = r["verdict"]
            outcome = "would be posted (dry run)" if v["decision"] == "ALLOW" else "was NOT posted"
            await tools.send_message(f"{ICON[v['decision']]} Line report for {job['job_repo']}#{job['issue']}: the reply {outcome}. {v['plain']} "
                                     f"Audit log: {len(ex.audit.events)} events for {ex.requests} requests, hash-chained.",
                                     mentions=[{"id": ROOMS[room]["asker"]}])


async def main():
    load_env()
    runners = []
    for role in ("triage", "planner", "coder", "gate"):
        aid, key = os.getenv(f"{role.upper()}_AGENT_ID"), os.getenv(f"{role.upper()}_API_KEY")
        if not (aid and key):
            raise SystemExit(f"Missing {role.upper()}_AGENT_ID / {role.upper()}_API_KEY in .env")
        runners.append(Agent.create(adapter=Station(role), agent_id=aid, api_key=key).run())
    print("Quarantine Line: 4 agents connecting to BAND. In a BAND room with all four, send: @Triage <issue URL>")
    await asyncio.gather(*runners)


if __name__ == "__main__":
    asyncio.run(main())
