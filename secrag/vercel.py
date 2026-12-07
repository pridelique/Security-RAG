"""Build a folder that Vercel can deploy for free (static page + Python functions).

    python -m secrag.vercel                  # -> deploy/vercel/
    cd deploy/vercel && vercel --prod

Vercel functions cannot hold the 2 GB bge-m3 model, so the question is embedded by the
same model on Cloudflare Workers AI (free daily allowance) and compared with the passage
vectors built locally. Only the vector modes are served: numpy is the one dependency.

Environment variables to set in the Vercel project:
    CF_ACCOUNT_ID, CF_API_TOKEN     Cloudflare Workers AI (query embeddings)
    LLM_API_KEY                     answers (Groq by default)
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .bundle import bundle
from .index import DEFAULT_MODEL, DEFAULT_MODE

ROOT = Path(__file__).resolve().parent.parent

API = '''import os
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SECRAG_DATA", str(ROOT / "data"))
os.environ.setdefault("SECRAG_MODEL", "BAAI/bge-m3")
os.environ.setdefault("SECRAG_MODE", "vector-routed")
os.environ.setdefault("SECRAG_MODES", "vector-routed,vector")
os.environ.setdefault("SECRAG_EMBED", "cloudflare")
os.environ.setdefault("LLM_BUDGET", "45")          # answer or fail before Vercel's 60 s limit

from secrag import server  # noqa: E402

server.init()


class handler(server.Handler):
{body}
'''

ROUTES = {
    "config": "    def do_GET(self):\n        self.api_config()",
    "search": "    def do_GET(self):\n        self.api_search(urlparse(self.path).query)",
    "answer": "    def do_POST(self):\n        self.api_answer()",
}

SECURITY_HEADERS = [
    {"key": "Content-Security-Policy",
     "value": "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"},
    {"key": "X-Content-Type-Options", "value": "nosniff"},
    {"key": "Referrer-Policy", "value": "no-referrer"},
]


def build(out: Path, model: str) -> None:
    link = out / ".vercel"                                          # keep `vercel link` across rebuilds
    saved = out.parent / ".vercel-link"
    if link.is_dir():
        shutil.rmtree(saved, ignore_errors=True)
        shutil.move(str(link), str(saved))
    bundle(out, model, "BAAI/bge-m3", "vector-routed")
    if saved.is_dir():
        shutil.move(str(saved), str(link))
    for name in ("Dockerfile", "README.md", "requirements.txt"):     # Hugging Face Space files
        (out / name).unlink(missing_ok=True)
    static = out / "secrag" / "static"
    public = out / "public"             # the only folder Vercel serves as files; data/ and secrag/ stay private
    public.mkdir()
    for name in ("index.html", "app.js"):
        shutil.move(str(static / name), str(public / name))
    static.rmdir()

    (out / "api").mkdir()
    for route, body in ROUTES.items():
        (out / "api" / f"{route}.py").write_text(API.replace("{body}", body), encoding="utf-8")
    (out / "requirements.txt").write_text("numpy\n", encoding="utf-8")
    (out / "vercel.json").write_text(json.dumps({
        "framework": None,      # "Other": static files + api/*.py functions, not one Python app
        "outputDirectory": "public",
        "functions": {"api/*.py": {"maxDuration": 60, "includeFiles": "{data,secrag}/**"}},
        "headers": [{"source": "/(.*)", "headers": SECURITY_HEADERS}],
    }, indent=2), encoding="utf-8")
    (out / ".vercelignore").write_text("__pycache__\n*.pyc\n.env*\n", encoding="utf-8")
    print(f"Vercel folder ready: {out}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "deploy" / "vercel")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="local model whose passage vectors to ship")
    args = ap.parse_args()
    build(args.out, args.model)


if __name__ == "__main__":
    main()
