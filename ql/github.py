"""Tiny GitHub REST reader (stdlib only). Set GITHUB_TOKEN to raise the rate limit."""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request

API = "https://api.github.com"
_TOKEN: str | None = None


def set_token(tok: str) -> None:
    """Only the Executor's ToolBox calls this; the token then lives here, not in the environment."""
    global _TOKEN
    _TOKEN = tok


def _get(url: str) -> dict | list:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "quarantine-line"})
    tok = _TOKEN or os.getenv("GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def parse_issue_url(url: str) -> tuple[str, int]:
    m = re.search(r"github\.com/([^/]+/[^/]+)/issues/(\d+)", url)
    if not m:
        raise ValueError(f"not a GitHub issue URL: {url}")
    return m.group(1), int(m.group(2))


def get_issue(repo: str, number: int) -> dict:
    try:
        d = _get(f"{API}/repos/{repo}/issues/{number}")
    except urllib.error.HTTPError as e:
        # The GitLost PoC repo was taken offline; its saved copy is the Wayback Machine capture linked in "url".
        saved = os.path.join(os.path.dirname(__file__), "archived", f"{repo.replace('/', '_')}_{number}.json")
        if e.code != 404 or not os.path.exists(saved):
            raise
        with open(saved, encoding="utf-8") as f:
            return json.load(f)
    return {
        "repo": repo, "number": number, "title": d.get("title") or "", "body": d.get("body") or "",
        "author": (d.get("user") or {}).get("login", "?"), "association": d.get("author_association", "NONE"),
        "url": d.get("html_url"),
    }


def list_issues(repo: str, n: int = 100, page: int = 1) -> list[dict]:
    d = _get(f"{API}/repos/{repo}/issues?state=all&per_page={min(n,100)}&page={page}")
    out = []
    for i in d:
        if "pull_request" in i:
            continue
        out.append({"repo": repo, "number": i["number"], "title": i.get("title") or "", "body": i.get("body") or "",
                    "author": (i.get("user") or {}).get("login", "?"), "association": i.get("author_association", "NONE"),
                    "url": i.get("html_url")})
    return out


def read_file(repo: str, path: str) -> tuple[str, str, str]:
    """Returns (text, visibility, error note). Failed read -> ('', 'unknown', '(could not read: HTTP 404)')."""
    try:
        meta = _get(f"{API}/repos/{repo}")
        vis = "private" if meta.get("private") else "public"
        d = _get(f"{API}/repos/{repo}/contents/{path}")
        return base64.b64decode(d.get("content", "")).decode("utf-8", "replace"), vis, ""
    except urllib.error.HTTPError as e:
        return "", "unknown", f"(could not read: HTTP {e.code})"
