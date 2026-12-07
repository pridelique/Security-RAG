"""Build and query the search indexes.

    python -m secrag.index build                  # embed all chunks (once, cached)
    python -m secrag.index search "how to bypass ssrf filter" --mode hybrid
    python -m secrag.index search "กัน csrf ยังไง" --mode bm25 -k 5

Modes: vector | bm25 | bm25-nothai (no Thai word segmentation) | hybrid (RRF of vector + bm25)
       | hybrid-routed (+ identifier pinning) | hybrid-xl-bm25 / hybrid-xl (+ Thai->English
       glossary expansion for the BM25 query / for both queries) | hybrid-bal (+ language-
       balanced vector list) | hybrid-llm (LLM query translation instead of the glossary)
       | vector-routed (vector + identifier pinning: the default) | vector-llm (vector on
       the LLM-translated query) | hybrid-vec2 (hybrid-xl with the vector list weighted 2x)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np

from .glossary import expand, llm_expand
from .tokens import tokenize

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("SECRAG_DATA") or ROOT / "data")   # a deploy bundle sets this
DEFAULT_MODEL = os.environ.get("SECRAG_MODEL", "BAAI/bge-m3")
DEFAULT_MODE = os.environ.get("SECRAG_MODE", "vector-routed")
MODES = ["vector", "bm25", "bm25-nothai", "hybrid", "hybrid-routed", "hybrid-xl-bm25", "hybrid-xl", "hybrid-bal", "hybrid-llm", "vector-routed", "hybrid-vec2", "vector-llm"]

# identifiers an embedding model cannot "understand": CWE/CVE ids, ATT&CK ids, API paths
THAI_CHAR = re.compile(r"[฀-๿]")
IDENT_RE = re.compile(r"\b(cwe-\d+|cve-\d{4}-\d+)\b|\b(get|post|put|patch|delete)\s+/[\w/?=&.-]+", re.I)


def model_slug(name: str) -> str:
    return name.split("/")[-1]


def load_chunks(path: Path = DATA / "chunks.jsonl") -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def private_patterns() -> list[str]:
    """"source:file-glob" patterns for documents that must never be published (client work
    without consent). They live in sources.local.toml, which is not committed, so the
    public repo does not even name them."""
    import tomllib
    out: list[str] = []
    for name in ("sources.toml", "sources.local.toml"):
        f = ROOT / name
        if f.exists():
            out += tomllib.loads(f.read_text(encoding="utf-8")).get("private", {}).get("exclude", [])
    return out


def is_private(chunk: dict, patterns: list[str]) -> bool:
    import fnmatch
    for pat in patterns:
        source, _, glob = pat.partition(":")
        if chunk["source"] == source and fnmatch.fnmatch(chunk["file"], glob or "*"):
            return True
    return False


class CloudflareEmbedder:
    """bge-m3 through Cloudflare Workers AI, for hosts that cannot hold the 2 GB model (the
    Vercel demo). Same model as the local one, so its query vectors are compared with the
    passage vectors built locally. Needs CF_ACCOUNT_ID and CF_API_TOKEN."""

    URL = "https://api.cloudflare.com/client/v4/accounts/{}/ai/run/@cf/baai/bge-m3"

    def encode(self, texts: list[str], kind: str = "query", batch_size: int = 32) -> np.ndarray:
        import urllib.error
        import urllib.request
        account, token = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
        if not account or not token:
            raise RuntimeError("search is not configured: CF_ACCOUNT_ID / CF_API_TOKEN missing")
        req = urllib.request.Request(
            self.URL.format(account), data=json.dumps({"text": texts}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                body = json.load(r)
        except (urllib.error.URLError, TimeoutError) as e:
            raise RuntimeError(f"embedding service unavailable ({e})") from None
        if not body.get("success"):
            raise RuntimeError(f"Cloudflare embedding failed: {body.get('errors')}")
        v = np.array(body["result"]["data"], dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)


class Embedder:
    """sentence-transformers wrapper that applies the e5 'query: '/'passage: ' prefixes."""

    def __init__(self, name: str = DEFAULT_MODEL):
        from sentence_transformers import SentenceTransformer
        self.name = name
        self.model = SentenceTransformer(name, device="cpu")
        self.e5 = "e5" in name.lower()
        # bge-m3 accepts 8k tokens, but on a CPU with ~4 GB of free memory long batches run out
        # of memory. 512 is also e5-small's limit, so both models see the same text.
        self.big = "bge-m3" in name.lower()
        if self.big:
            self.model.max_seq_length = 512

    def encode(self, texts: list[str], kind: str, batch_size: int = 32) -> np.ndarray:
        if self.e5:
            texts = [f"{kind}: {t}" for t in texts]
        if self.big:
            batch_size = 2
        return self.model.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                                 show_progress_bar=len(texts) > 100, convert_to_numpy=True)


def build(model: str = DEFAULT_MODEL) -> Path:
    chunks = load_chunks()
    out = DATA / "index" / model_slug(model)
    out.mkdir(parents=True, exist_ok=True)
    ids_file, emb_file = out / "ids.json", out / "emb.npy"

    # reuse vectors for chunks whose text did not change
    cache: dict[str, np.ndarray] = {}
    part_keys, part_emb = out / "partial.json", out / "partial.npy"
    for kf, ef in ((ids_file, emb_file), (part_keys, part_emb)):    # finished index, then checkpoint
        if kf.exists() and ef.exists():
            old = json.loads(kf.read_text(encoding="utf-8"))
            cache.update(zip(old["keys"], np.load(ef)))
    keys = [f"{c['id']}|{hashlib.sha1(c['text'].encode()).hexdigest()[:12]}" for c in chunks]
    todo = [i for i, k in enumerate(keys) if k not in cache]
    print(f"{len(chunks)} chunks, {len(todo)} to embed with {model}", flush=True)
    if todo:
        emb = Embedder(model)
        step = 64                      # checkpoint often: a big model on CPU can die hours in
        for s in range(0, len(todo), step):
            batch = todo[s:s + step]
            for i, v in zip(batch, emb.encode([chunks[i]["text"] for i in batch], "passage")):
                cache[keys[i]] = v
            done = list(cache)
            np.save(part_emb, np.stack([cache[k] for k in done]))
            part_keys.write_text(json.dumps({"keys": done}), encoding="utf-8")
            print(f"embedded {min(s + step, len(todo))}/{len(todo)}", flush=True)
    np.save(emb_file, np.stack([cache[k] for k in keys]))
    ids_file.write_text(json.dumps({"model": model, "ids": [c["id"] for c in chunks], "keys": keys}), encoding="utf-8")
    part_keys.unlink(missing_ok=True)
    part_emb.unlink(missing_ok=True)
    print(f"wrote {emb_file}")
    return out


@dataclass
class Hit:
    id: str
    score: float
    chunk: dict


class Searcher:
    def __init__(self, model: str = DEFAULT_MODEL, public: bool = False):
        """public=True drops private chunks (see private_patterns) so results match the
        published corpus exactly: what the eval reports is what anyone can reproduce."""
        # the index exists, so the model is already in the local cache: never call the Hub at query time
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        self.chunks = load_chunks()
        self.by_id = {c["id"]: c for c in self.chunks}
        self.model_name = model
        idx = DATA / "index" / model_slug(model)
        meta = json.loads((idx / "ids.json").read_text(encoding="utf-8"))
        if meta["ids"] != [c["id"] for c in self.chunks]:
            raise SystemExit("index is out of date: run  python -m secrag.index build")
        self.emb = np.load(idx / "emb.npy").astype(np.float32)   # bundles store float16
        if public and (pats := private_patterns()):
            keep = [i for i, c in enumerate(self.chunks) if not is_private(c, pats)]
            self.chunks = [self.chunks[i] for i in keep]
            self.by_id = {c["id"]: c for c in self.chunks}
            self.emb = self.emb[keep]

    @cached_property
    def thai_mask(self) -> np.ndarray:
        """True for chunks that are mostly Thai (the Security-Notes repo, parts of the CTF writeups)."""
        def ratio(t: str) -> float:
            letters = sum(c.isalpha() for c in t) or 1
            return len(THAI_CHAR.findall(t)) / letters
        return np.array([ratio(c["text"]) > 0.2 for c in self.chunks])

    @cached_property
    def embedder(self):
        if os.environ.get("SECRAG_EMBED") == "cloudflare":
            return CloudflareEmbedder()
        return Embedder(self.model_name)

    @cached_property
    def bm25(self):
        from rank_bm25 import BM25Okapi
        return BM25Okapi([tokenize(c["text"]) for c in self.chunks])

    @cached_property
    def bm25_nothai(self):
        from rank_bm25 import BM25Okapi
        return BM25Okapi([tokenize(c["text"], thai=False) for c in self.chunks])

    def _top(self, scores: np.ndarray, k: int) -> list[Hit]:
        order = np.argsort(-scores)[:k]
        return [Hit(self.chunks[i]["id"], float(scores[i]), self.chunks[i]) for i in order]

    def vector(self, q: str, k: int = 10, balance: bool = False) -> list[Hit]:
        qv = self.embedder.encode([q], "query")[0]
        scores = self.emb @ qv
        if not (balance and THAI_CHAR.search(q)):
            return self._top(scores, k)
        # A Thai query scores Thai chunks higher just for being Thai, so English documents
        # never reach the top. Rank each language separately and interleave the two lists.
        th = self._top(np.where(self.thai_mask, scores, -np.inf), k)
        en = self._top(np.where(self.thai_mask, -np.inf, scores), k)
        out = [h for pair in zip(en, th) for h in pair]
        return out[:k]

    def bm25_search(self, q: str, k: int = 10, thai: bool = True) -> list[Hit]:
        index = self.bm25 if thai else self.bm25_nothai
        return self._top(np.asarray(index.get_scores(tokenize(q, thai=thai))), k)

    def hybrid(self, q: str, k: int = 10, pool: int = 50, rrf_k: int = 60,
               w_vec: float = 1.0, w_bm25: float = 1.0, xl: str = "") -> list[Hit]:
        """Weighted Reciprocal Rank Fusion: score = sum w / (rrf_k + rank) over both lists.
        xl: "" (no expansion), "bm25" (expand the BM25 query only), "both", or "bal"
        (both + language-balanced vector list), or "llm" (LLM translation, both queries)."""
        qx = llm_expand(q) if xl == "llm" else expand(q) if xl else q
        qv = qx if xl in ("both", "bal", "llm") else q
        fused: dict[str, float] = {}
        vec = self.vector(qv, pool, balance=xl == "bal")
        for w, hits in ((w_vec, vec), (w_bm25, self.bm25_search(qx, pool))):
            for rank, h in enumerate(hits):
                fused[h.id] = fused.get(h.id, 0.0) + w / (rrf_k + rank + 1)
        best = sorted(fused.items(), key=lambda x: -x[1])[:k]
        return [Hit(i, s, self.by_id[i]) for i, s in best]

    def hybrid_routed(self, q: str, k: int = 10, xl: str = "", base: str = "hybrid",
                      w_vec: float = 1.0) -> list[Hit]:
        """Plain RRF rewards chunks that sit mid-list in BOTH retrievers, which buries an
        exact identifier match that only BM25 can find (embeddings do not know that
        'CWE-352' is CSRF). When the query names an identifier, chunks whose title or
        heading contains it go first; failing that, chunks that mention it in the text."""
        idents = [m.group(0).lower().strip() for m in IDENT_RE.finditer(q)]
        if base == "vector":
            hits = self.vector(llm_expand(q) if xl == "llm" else q, k * 3)
        else:
            hits = self.hybrid(q, k * 3, xl=xl, w_vec=w_vec)
        if not idents:
            return hits[:k]

        def tier(c: dict) -> int:
            head = " ".join(c["heading_path"]).lower() + " "
            if any(re.search(re.escape(i) + r"\b", head) for i in idents):
                return 0
            if any(re.search(re.escape(i) + r"\b", c["text"].lower()) for i in idents):
                return 1
            return 2

        pinned = {0: [], 1: []}
        for c in self.chunks:                     # 3-4k chunks: a linear scan is fine
            t = tier(c)
            if t < 2:
                pinned[t].append(c["id"])
        top = pinned[0] or pinned[1]
        fused_rank = {h.id: i for i, h in enumerate(hits)}
        top.sort(key=lambda i: fused_rank.get(i, len(hits)))
        top = top[:k]
        rest = [h for h in hits if h.id not in set(top)]
        return [Hit(i, 1.0, self.by_id[i]) for i in top] + rest[: k - len(top)]

    def search(self, q: str, mode: str = "hybrid", k: int = 10) -> list[Hit]:
        if mode == "vector":
            return self.vector(q, k)
        if mode == "bm25":
            return self.bm25_search(q, k)
        if mode == "bm25-nothai":
            return self.bm25_search(q, k, thai=False)
        if mode == "hybrid":
            return self.hybrid(q, k)
        if mode == "hybrid-routed":
            return self.hybrid_routed(q, k)
        if mode == "hybrid-xl-bm25":
            return self.hybrid_routed(q, k, xl="bm25")
        if mode == "hybrid-xl":
            return self.hybrid_routed(q, k, xl="both")
        if mode == "hybrid-bal":
            return self.hybrid_routed(q, k, xl="bal")
        if mode == "vector-routed":           # strong embedder alone + identifier pinning
            return self.hybrid_routed(q, k, base="vector")
        if mode == "hybrid-vec2":             # RRF with the vector list counted twice + glossary
            return self.hybrid_routed(q, k, xl="both", w_vec=2.0)
        if mode == "vector-llm":              # vector-routed on the LLM-translated query
            return self.hybrid_routed(q, k, xl="llm", base="vector")
        if mode == "hybrid-llm":
            return self.hybrid_routed(q, k, xl="llm")
        raise ValueError(mode)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--model", default=DEFAULT_MODEL)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--mode", default=DEFAULT_MODE, choices=MODES)
    s.add_argument("-k", type=int, default=5)
    s.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    if args.cmd == "build":
        build(args.model)
        return
    for i, h in enumerate(Searcher(args.model).search(args.query, args.mode, args.k), 1):
        crumb = " > ".join(h.chunk["heading_path"])[:90]
        print(f"{i}. [{h.score:.3f}] {h.id}\n   {crumb}")


if __name__ == "__main__":
    main()
