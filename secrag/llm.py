"""Minimal client for any OpenAI-compatible chat API (Groq, OpenAI, OpenRouter, a local
Ollama server, ...). Standard library only.

Configured by environment variables or a .env file in the project root:

    LLM_API_KEY=...                                   # required
    LLM_BASE_URL=https://api.groq.com/openai/v1       # default
    LLM_MODEL=openai/gpt-oss-120b                     # default, for answers
    LLM_FAST_MODEL=openai/gpt-oss-20b                 # default, for query translation / judging
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {"LLM_BASE_URL": "https://api.groq.com/openai/v1",
            "LLM_MODEL": "openai/gpt-oss-120b",
            "LLM_FAST_MODEL": "openai/gpt-oss-20b"}
KEYS = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_FAST_MODEL")


@lru_cache(maxsize=1)
def config() -> dict[str, str]:
    cfg = dict(DEFAULTS)
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    for k in KEYS:
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    return cfg


def available() -> bool:
    return bool(config().get("LLM_API_KEY"))


def chat(messages: list[dict], temperature: float = 0.0, max_tokens: int = 1024,
         fast: bool = False, retries: int = 4) -> str:
    cfg = config()
    if not cfg.get("LLM_API_KEY"):
        raise RuntimeError("no LLM_API_KEY: put one in sec-rag/.env (see secrag/llm.py)")
    model = cfg["LLM_FAST_MODEL" if fast else "LLM_MODEL"]
    payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if "gpt-oss" in model:
        # reasoning models spend output tokens thinking; retrieval QA needs little of it
        payload["reasoning_effort"] = "low"
        payload["max_tokens"] = max_tokens + 1024
    req = urllib.request.Request(
        cfg["LLM_BASE_URL"].rstrip("/") + "/chat/completions", data=json.dumps(payload).encode(), method="POST",
        headers={"Authorization": f"Bearer {cfg['LLM_API_KEY']}", "Content-Type": "application/json",
                 "User-Agent": "sec-rag"})
    # A serverless host stops the request after a fixed time, so it sets a total budget here.
    budget = float(os.environ.get("LLM_BUDGET", 0)) or None
    start = time.monotonic()
    for attempt in range(retries + 1):
        left = budget - (time.monotonic() - start) if budget else 90
        try:
            with urllib.request.urlopen(req, timeout=max(left, 1)) as resp:
                data = json.load(resp)
            break
        except urllib.error.HTTPError as e:
            body = e.read()[:300]
            if e.code == 429 and b"per day" in body and not fast and cfg["LLM_FAST_MODEL"] != model:
                # daily quota of the big model is used up: the small model has its own quota
                return chat(messages, temperature, max_tokens, fast=True, retries=retries)
            wait = float(e.headers.get("retry-after") or 0) or 2 ** (attempt + 2)
            if e.code in (429, 500, 502, 503) and attempt < retries and (not budget or left - wait > 5):
                time.sleep(min(wait, 60))          # free tiers have tight per-minute token limits
                continue
            raise RuntimeError(f"LLM API error {e.code}: {body!r}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise RuntimeError(f"LLM service unavailable ({e})") from None
    content = data["choices"][0]["message"].get("content") or ""
    if not content.strip():
        raise RuntimeError(f"LLM returned no text (finish_reason={data['choices'][0].get('finish_reason')})")
    return content.strip()
