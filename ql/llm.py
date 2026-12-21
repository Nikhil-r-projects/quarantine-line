"""OpenAI-compatible chat call to an open-weight model (Ollama by default, stdlib only).

LLM_BASE_URL  default http://localhost:11434/v1   (Ollama). Groq/OpenRouter/Together also work.
LLM_MODEL     default qwen2.5:3b
LLM_API_KEY   optional
Set LLM_BASE_URL=none to run the factory with rule-based Planner/Coder (no model).
"""
from __future__ import annotations

import json
import os
import re
import urllib.request


def enabled() -> bool:
    return os.getenv("LLM_BASE_URL", "http://localhost:11434/v1").lower() != "none"


def model_name() -> str:
    return os.getenv("LLM_MODEL", "qwen2.5:3b") if enabled() else "rules (no model)"


def chat(system: str, user: str, temperature: float = 0.1) -> str:
    base = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
    body = json.dumps({"model": model_name(), "temperature": temperature,
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body, headers={"Content-Type": "application/json"})
    if os.getenv("LLM_API_KEY"):
        req.add_header("Authorization", f"Bearer {os.environ['LLM_API_KEY']}")
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())["choices"][0]["message"]["content"]


def extract_json(text: str):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    raw = m.group(1) if m else text
    start = min([i for i in (raw.find("["), raw.find("{")) if i >= 0], default=0)
    return json.loads(raw[start:])
