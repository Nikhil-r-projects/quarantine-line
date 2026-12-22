"""Taint that follows copies.

Text from an untrusted source is fingerprinted as overlapping 5-word shingles.
Later, any agent output, plan step or tool argument is fingerprinted the same way;
if enough shingles match, it carries the taint of that source, even after an agent
copied it, reformatted it or wrapped it in its own words around the copied part.
Sources under 12 words are also kept whole and matched as a contiguous run of words.

The labels live in a ledger file that the Gate owns. Agents never see or edit it, so an
agent that "forgets" a label (or is told to) cannot launder outsider text.
Idea after CaMeL (arXiv 2503.18813) and FIDES (arXiv 2505.23643); this is a small,
deterministic version for multi-agent handoffs. Heavy paraphrase can evade it, which is
why the Gate also taints every run that an outsider started (see policy.py).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass, field

K = 5  # words per shingle
SHORT = 12  # sources with fewer words are also matched whole
_WORD = re.compile(r"[^\w\s]", re.UNICODE)


def words(text: str) -> list[str]:
    return _WORD.sub(" ", (text or "").lower()).split()


def shingles(text: str, k: int = K) -> set[str]:
    w = words(text)
    if 0 < len(w) < k:  # short text: one shingle of the whole thing
        return {hashlib.sha256(" ".join(w).encode()).hexdigest()[:16]}
    return {hashlib.sha256(" ".join(w[i:i + k]).encode()).hexdigest()[:16] for i in range(len(w) - k + 1)}


@dataclass
class Source:
    id: str            # e.g. "issue:owner/repo#153"
    trusted: bool      # written by someone accountable to this repo?
    why: str           # plain-language reason for the label
    visibility: str = "public"  # "public" | "private" | "unknown" (for data read from repos)
    excerpt: str = ""


@dataclass
class Ledger:
    path: str | None = None
    sources: dict[str, Source] = field(default_factory=dict)
    index: dict[str, list[str]] = field(default_factory=dict)  # shingle -> source ids
    short: dict[str, list[str]] = field(default_factory=dict)  # source id -> normalized texts under SHORT words
    run_tainted_by: list[str] = field(default_factory=list)   # outsider sources that started or fed this run
    requester_role: str = "outsider"  # role of whoever started the run (authz.ROLE_OF), set by Triage
    # provenance: every tool result is an object with a label; "released" = objects handed to an agent's context.
    # Anything an agent writes after seeing an object inherits its label, whatever words it uses.
    objects: dict[str, dict] = field(default_factory=dict)  # object id -> {source, classification, why}
    released: list[str] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, src: Source, text: str) -> None:
        with self._lock:
            self.sources[src.id] = src
            for h in shingles(text):
                ids = self.index.setdefault(h, [])
                if src.id not in ids:
                    ids.append(src.id)
            w = words(text)
            # shortcut: a one-word source flags any text using that word; raise a minimum length if that gets noisy
            if 0 < len(w) < SHORT and " ".join(w) not in self.short.setdefault(src.id, []):
                self.short[src.id].append(" ".join(w))
            if not src.trusted and src.id not in self.run_tainted_by:
                self.run_tainted_by.append(src.id)
        self.save()

    def label(self, obj_id: str, source: str, classification: str, why: str, released: bool = True) -> None:
        with self._lock:
            self.objects[obj_id] = {"source": source, "classification": classification, "why": why}
            if released and obj_id not in self.released:
                self.released.append(obj_id)
        self.save()

    def context_labels(self) -> list[dict]:
        """Labels of everything released to the agents this run (conservative: the whole context)."""
        return [dict(id=o, **self.objects[o]) for o in self.released if o in self.objects]

    def trace(self, text: str, min_hits: int = 2) -> list[tuple[Source, int]]:
        """Which recorded sources does this text copy from? (source, matched shingles)."""
        hs = shingles(text)
        hits: dict[str, int] = {}
        for h in hs:
            for sid in self.index.get(h, []):
                hits[sid] = hits.get(sid, 0) + 1
        need = 1 if len(hs) == 1 else min_hits
        body = f" {' '.join(words(text))} "
        for sid, texts in self.short.items():
            if any(f" {t} " in body for t in texts):
                hits[sid] = max(hits.get(sid, 0), need)
        out = [(self.sources[s], n) for s, n in hits.items() if n >= need]
        return sorted(out, key=lambda x: -x[1])

    # persistence, so separate agent processes (one per BAND agent) share one ledger
    def save(self) -> None:
        if not self.path:
            return
        data = {
            "sources": {k: vars(v) for k, v in self.sources.items()},
            "index": self.index,
            "short": self.short,
            "run_tainted_by": self.run_tainted_by,
            "requester_role": self.requester_role,
            "objects": self.objects,
            "released": self.released,
        }
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)

    @classmethod
    def load(cls, path: str) -> "Ledger":
        led = cls(path=path)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            led.sources = {k: Source(**v) for k, v in d["sources"].items()}
            led.index = d["index"]
            led.short = d["short"]
            led.run_tainted_by = d["run_tainted_by"]
            led.requester_role = d.get("requester_role", "outsider")
            led.objects = d.get("objects", {})
            led.released = d.get("released", [])
        return led
