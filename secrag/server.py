"""Local web UI: search + cited answers. Standard library only.

    python -m secrag.server                                # http://127.0.0.1:8765
    python -m secrag.server --host 0.0.0.0 --port 7860     # in the Space container

Answers call a paid LLM API, so they are rate limited per client and in total.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import llm
from .answer import DEFAULT_MODE, answer, source_label
from .index import DATA, MODES, Hit, Searcher, model_slug

# Hugging Face shows a Space inside an iframe on huggingface.co; everywhere else, no framing
FRAME_ANCESTORS = os.environ.get("SECRAG_FRAME_ANCESTORS", "'none'")
STATIC = Path(__file__).resolve().parent / "static"
MAX_Q = 500
SEARCHER: Searcher | None = None
EVAL: dict = {}
# a slim host (Vercel: numpy only, no BM25 or Thai tokenizer) serves only the vector modes
SERVED_MODES = [m for m in os.environ.get("SECRAG_MODES", ",".join(MODES)).split(",") if m in MODES]


def init() -> None:
    """Load the searcher once per process: at startup locally, at cold start when serverless."""
    global SEARCHER, EVAL
    if SEARCHER is None:
        SEARCHER = Searcher()
        EVAL = eval_summary(DEFAULT_MODE)

# LLM-backed requests (answers, hybrid-llm search): per client per minute / per day, and in total per day
LIMITS = {"client_minute": 5, "client_day": 40, "total_day": 300}


class RateLimiter:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.hits: dict[str, deque] = defaultdict(deque)

    def allow(self, client: str) -> str | None:
        """Return None if allowed, else the reason it is not."""
        now = time.time()
        with self.lock:
            for key in (client, "*"):
                q = self.hits[key]
                while q and now - q[0] > 86400:
                    q.popleft()
            mine, total = self.hits[client], self.hits["*"]
            if sum(1 for t in mine if now - t < 60) >= LIMITS["client_minute"]:
                return "too many requests, try again in a minute"
            if len(mine) >= LIMITS["client_day"]:
                return "daily limit for this client reached"
            if len(total) >= LIMITS["total_day"]:
                return "the demo's daily answer budget is used up; search still works"
            mine.append(now)
            total.append(now)
        return None


LIMITER = RateLimiter()


def clean_snippet(text: str, limit: int = 320) -> str:
    """Plain-text preview of a chunk: drop markdown syntax that reads as noise in a card."""
    text = re.sub(r"^\s*```.*$", "", text, flags=re.M)              # code fence lines
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)          # heading markers
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)        # [text](url), images
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)                # bold
    text = re.sub(r"^\s*[-*]\s+", "• ", text, flags=re.M)          # bullets
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + " …"
    return text


def hit_json(h: Hit, rank: int) -> dict:
    c = h.chunk
    return {"rank": rank, "id": h.id, "source": c["source"], "file": c["file"],
            "label": " > ".join(c["heading_path"]), "meta": c.get("meta", {}),
            "snippet": clean_snippet(c["body"])}


def eval_summary(mode: str) -> dict:
    """Held-out / dev retrieval numbers for the intro line. A deploy bundle ships them as
    data/eval_summary.json; locally they are read from eval/results."""
    shipped = DATA / "eval_summary.json"
    if shipped.exists():
        return json.loads(shipped.read_text(encoding="utf-8"))
    out = {}
    results = Path(__file__).resolve().parent.parent / "eval" / "results"
    for split in ("heldout", "dev"):
        f = results / f"{split}__{mode}__{model_slug(SEARCHER.model_name)}.json"
        if f.exists():
            pq = json.loads(f.read_text(encoding="utf-8"))["per_question"]
            out[split] = {"n": len(pq), "hit10": round(sum(1 for r in pq if r["rank"] and r["rank"] <= 10) / len(pq), 2)}
    return out


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors " + FRAME_ANCESTORS)
        self.end_headers()
        self.wfile.write(body)

    def _client(self) -> str:
        # behind the Space proxy the peer address is the proxy; the first forwarded hop is the client
        fwd = self.headers.get("X-Forwarded-For", "")
        return fwd.split(",")[0].strip() or self.client_address[0]

    def _json(self, obj: dict, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    # Routes are separate methods so a serverless host (vercel/api/*.py) can call one directly.
    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if url.path == "/app.js":
            return self._send(200, (STATIC / "app.js").read_bytes(), "text/javascript; charset=utf-8")
        if url.path == "/api/config":
            return self.api_config()
        if url.path == "/api/search":
            return self.api_search(url.query)
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/answer":
            return self._json({"error": "not found"}, 404)
        self.api_answer()

    def api_config(self) -> None:
        counts: dict[str, int] = {}
        for c in SEARCHER.chunks:
            counts[c["source"]] = counts.get(c["source"], 0) + 1
        self._json({"modes": SERVED_MODES, "default_mode": DEFAULT_MODE, "llm": llm.available(),
                    "model": model_slug(SEARCHER.model_name), "chunks": len(SEARCHER.chunks),
                    "sources": counts, "eval": EVAL})

    def api_search(self, query: str) -> None:
        qs = parse_qs(query)
        q = qs.get("q", [""])[0].strip()[:MAX_Q]
        mode = qs.get("mode", [DEFAULT_MODE])[0]
        if not q or mode not in SERVED_MODES:
            return self._json({"error": "bad query or mode"}, 400)
        if mode in ("hybrid-llm", "vector-llm"):
            if not llm.available():
                return self._json({"error": f"{mode} needs LLM_API_KEY on the server"}, 503)
            if (why := LIMITER.allow(self._client())):
                return self._json({"error": why}, 429)
        k = min(max(int(qs.get("k", ["8"])[0] or 8), 1), 20)
        try:
            hits = SEARCHER.search(q, mode, k)
        except RuntimeError as e:                      # embedding API down / out of quota
            return self._json({"error": str(e)}, 502)
        self._json({"q": q, "mode": mode, "hits": [hit_json(h, i) for i, h in enumerate(hits, 1)]})

    def api_answer(self) -> None:
        if not llm.available():
            return self._json({"error": "no LLM_API_KEY configured on the server"}, 503)
        try:
            n = min(int(self.headers.get("Content-Length", 0)), 10_000)
            q = str(json.loads(self.rfile.read(n) or b"{}").get("q", "")).strip()[:MAX_Q]
        except (ValueError, json.JSONDecodeError):
            return self._json({"error": "bad request"}, 400)
        if not q:
            return self._json({"error": "empty question"}, 400)
        if (why := LIMITER.allow(self._client())):
            return self._json({"error": why}, 429)
        try:
            a = answer(q, SEARCHER)
        except RuntimeError as e:
            print(f"answer failed: {e}")                  # details stay in the server log
            busy = "429" in str(e)
            return self._json({"error": "The answer service is busy. Please try again in a few minutes."
                               if busy else "The answer service is not available right now."}, 502)
        return self._json({"q": q, "answer": a.text, "cited": a.cited, "invalid": a.invalid,
                           "sources": [hit_json(h, i) for i, h in enumerate(a.sources, 1)]})

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.command} {self.path.split('?')[0]} {args[1] if len(args) > 1 else ''}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    init()
    SEARCHER.search("warm up", DEFAULT_MODE, 1)          # load the model before serving
    print(f"sec-rag on http://{args.host}:{args.port}  (LLM answers: {'on' if llm.available() else 'off'})")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
