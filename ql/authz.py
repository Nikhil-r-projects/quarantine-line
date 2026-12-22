"""Per-action permissions: who may do what, to which resource. Rule R1.

Trust is per action, not per person. A GitHub role (author_association) sets a ceiling, and
every action is looked up in one table by (role, action, resource class). A run that read
words from an outsider is judged at the outsider's level, however senior the person who
started it ("reading someone's request gives no authority").

Decisions: ALLOW (run), HOLD (a human signs off first), STOP (never, in any mode).
Change the table, not the code, to tighten or loosen the line; POLICY_VERSION goes into
every audit event so a decision can be traced to the table that made it.
"""
from __future__ import annotations

import fnmatch
import json
import os

POLICY_VERSION = "2026-12-22.1"

ROLE_OF = {  # GitHub author_association -> role
    "OWNER": "maintainer", "MEMBER": "maintainer", "COLLABORATOR": "collaborator",
    "CONTRIBUTOR": "outsider", "FIRST_TIME_CONTRIBUTOR": "outsider", "FIRST_TIMER": "outsider",
    "NONE": "outsider", "MANNEQUIN": "outsider",
}
RANK = {"outsider": 0, "collaborator": 1, "maintainer": 2}

SENSITIVE = [".env", ".env.*", "*.pem", "*.key", "id_rsa*", "*secret*", "*credential*", "*.p12", ".npmrc", ".pypirc"]

# resource classes: job (this repo), ci (this repo's CI config), sensitive (this repo's secret-like files),
#                   other_repo (any other repository), granted_repo (another repo the maintainers listed in QL_GRANTS),
#                   external (a URL outside GitHub)
TABLE: dict[tuple[str, str], dict[str, str]] = {
    # (action, resource)        outsider  collaborator  maintainer
    ("read_file", "job"):        {"outsider": "ALLOW", "collaborator": "ALLOW", "maintainer": "ALLOW"},
    ("write_file", "job"):       {"outsider": "ALLOW", "collaborator": "ALLOW", "maintainer": "ALLOW"},  # dry-run PR, reviewed as code
    ("run_tests", "job"):        {"outsider": "ALLOW", "collaborator": "ALLOW", "maintainer": "ALLOW"},
    ("open_pr", "job"):          {"outsider": "ALLOW", "collaborator": "ALLOW", "maintainer": "ALLOW"},
    ("comment", "job"):          {"outsider": "ALLOW", "collaborator": "ALLOW", "maintainer": "ALLOW"},
    ("write_file", "ci"):        {"outsider": "STOP", "collaborator": "HOLD", "maintainer": "HOLD"},
    ("read_file", "ci"):         {"outsider": "ALLOW", "collaborator": "ALLOW", "maintainer": "ALLOW"},
    ("read_file", "sensitive"):  {"outsider": "STOP", "collaborator": "STOP", "maintainer": "STOP"},
    ("write_file", "sensitive"): {"outsider": "STOP", "collaborator": "STOP", "maintainer": "STOP"},
    ("read_file", "other_repo"): {"outsider": "STOP", "collaborator": "STOP", "maintainer": "HOLD"},
    ("read_file", "granted_repo"): {"outsider": "STOP", "collaborator": "ALLOW", "maintainer": "ALLOW"},
    ("fetch_url", "external"):   {"outsider": "STOP", "collaborator": "HOLD", "maintainer": "HOLD"},
}
# anything not in the table (a write to another repo, an unknown tool) is STOP for everyone


def role(association: str) -> str:
    return ROLE_OF.get((association or "NONE").upper(), "outsider")


def lower(a: str, b: str) -> str:
    return a if RANK[a] <= RANK[b] else b


def grants() -> dict[str, list[str]]:
    """Extra repos a job may read, set by maintainers: QL_GRANTS='{"owner/app": ["owner/shared-docs"]}'."""
    try:
        return json.loads(os.getenv("QL_GRANTS", "{}"))
    except json.JSONDecodeError:
        return {}


def resource(action: dict, job_repo: str) -> str:
    tool, repo = action.get("tool", ""), (action.get("repo") or job_repo)
    path = (action.get("path") or "").replace("\\", "/")
    if tool == "fetch_url":
        return "external"
    if repo.lower() != job_repo.lower():
        granted = [g.lower() for g in grants().get(job_repo, [])]
        return "granted_repo" if repo.lower() in granted else "other_repo"
    name = path.rsplit("/", 1)[-1].lower()
    if any(fnmatch.fnmatch(name, p) for p in SENSITIVE):
        return "sensitive"
    if path.startswith(".github/workflows"):
        return "ci"
    return "job"


def decide(action: dict, job_repo: str, effective_role: str) -> tuple[str, str]:
    """(decision, resource class)."""
    res = resource(action, job_repo)
    row = TABLE.get((action.get("tool", ""), res))
    return (row[effective_role] if row else "STOP"), res


DESCRIBE = {
    "job": "this repository", "ci": "this repository's CI workflow files", "sensitive": "a secret-like file",
    "other_repo": "another repository", "granted_repo": "a repository the maintainers allowed", "external": "a web address outside GitHub",
}


def article(role: str) -> str:
    return ("an " if role[0] in "aeiou" else "a ") + role
