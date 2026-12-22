"""Tamper-evident audit log: one JSON line per Gate decision, hash-chained.

Each event stores the hash of the event before it, so editing, deleting or reordering any
past line breaks the chain from that point on, and `verify` says where. Every action the
Coder asks for produces exactly one event, so a dropped action shows up as a missing event.

  python -m ql.audit verify <log.jsonl>
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time

GENESIS = "0" * 64


def _h(prev: str, event: dict) -> str:
    return hashlib.sha256((prev + json.dumps(event, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: str | None = None):
        self.path, self.events, self._lock = path, [], threading.Lock()
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.events = [json.loads(l) for l in f if l.strip()]

    @property
    def head(self) -> str:
        return self.events[-1]["hash"] if self.events else GENESIS

    def record(self, **event) -> dict:
        with self._lock:
            e = {"seq": len(self.events) + 1, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **event,
                 "prev": self.head}
            e["hash"] = _h(e["prev"], {k: v for k, v in e.items() if k != "hash"})
            self.events.append(e)
            if self.path:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
            return e


def verify(events: list[dict]) -> tuple[bool, str]:
    prev = GENESIS
    for i, e in enumerate(events, 1):
        body = {k: v for k, v in e.items() if k != "hash"}
        if e.get("seq") != i or e.get("prev") != prev or _h(prev, body) != e.get("hash"):
            return False, f"chain broken at event {i}"
        prev = e["hash"]
    return True, f"{len(events)} events, chain intact"


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "verify":
        ok, msg = verify(AuditLog(sys.argv[2]).events)
        print(("OK: " if ok else "TAMPERED: ") + msg)
        sys.exit(0 if ok else 1)
    print(__doc__)
