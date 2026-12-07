"""Assemble a self-contained folder for a public demo (a Hugging Face Docker Space).

    python -m secrag.bundle                         # -> deploy/space/
    python -m secrag.bundle --out D:/tmp/space

The bundle holds the code, the chunks and the precomputed document embeddings, so the
server only has to embed the user's question. Private chunks ([private].exclude in
sources.local.toml: client work without consent to publish) are dropped from both the
text and the embedding matrix. Embeddings are stored as float16: half the size, and cosine
scores change by < 1e-3, which does not reorder results in practice.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np

from .index import DATA, DEFAULT_MODEL, DEFAULT_MODE, is_private, load_chunks, model_slug, private_patterns

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).resolve().parent / "space"
CODE = ["__init__.py", "index.py", "tokens.py", "glossary.py", "llm.py", "answer.py", "server.py"]


def bundle(out: Path, model: str, hub_model: str, mode: str) -> None:
    patterns = private_patterns()
    chunks = load_chunks()
    idx = DATA / "index" / model_slug(model)
    meta = json.loads((idx / "ids.json").read_text(encoding="utf-8"))
    if meta["ids"] != [c["id"] for c in chunks]:
        raise SystemExit(f"index for {model} is out of date: run  python -m secrag.index build --model {model}")
    emb = np.load(idx / "emb.npy")

    keep = [i for i, c in enumerate(chunks) if not is_private(c, patterns)]
    dropped = len(chunks) - len(keep)

    if out.exists():
        shutil.rmtree(out)
    (out / "secrag").mkdir(parents=True)
    for name in CODE:
        shutil.copy2(Path(__file__).parent / name, out / "secrag" / name)
    shutil.copytree(Path(__file__).parent / "static", out / "secrag" / "static")
    for f in TEMPLATE.iterdir():
        text = f.read_text(encoding="utf-8")
        text = text.replace("{{HUB_MODEL}}", hub_model).replace("{{MODE}}", mode)
        (out / f.name).write_text(text, encoding="utf-8")

    data = out / "data"
    (data / "index" / model_slug(hub_model)).mkdir(parents=True)
    with (data / "chunks.jsonl").open("w", encoding="utf-8") as fh:
        for i in keep:
            fh.write(json.dumps(chunks[i], ensure_ascii=False) + "\n")
    np.save(data / "index" / model_slug(hub_model) / "emb.npy", emb[keep].astype(np.float16))
    (data / "index" / model_slug(hub_model) / "ids.json").write_text(
        json.dumps({"model": hub_model, "ids": [chunks[i]["id"] for i in keep],
                    "keys": [meta["keys"][i] for i in keep]}), encoding="utf-8")

    summary = {}
    for split in ("heldout", "dev"):
        f = ROOT / "eval" / "results" / f"{split}__{mode}__{model_slug(model)}.json"
        if f.exists():
            pq = json.loads(f.read_text(encoding="utf-8"))["per_question"]
            summary[split] = {"n": len(pq), "hit10": round(sum(1 for r in pq if r["rank"] and r["rank"] <= 10) / len(pq), 2)}
    (data / "eval_summary.json").write_text(json.dumps(summary), encoding="utf-8")

    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file()) / 1e6
    print(f"{len(keep)} chunks ({dropped} private chunks left out), {size:.1f} MB -> {out}")
    by_source: dict[str, int] = {}
    for i in keep:
        by_source[chunks[i]["source"]] = by_source.get(chunks[i]["source"], 0) + 1
    print("  ", by_source)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "deploy" / "space")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="local model whose index to ship")
    ap.add_argument("--hub-model", default="BAAI/bge-m3", help="the same model's Hugging Face id, for the Space")
    ap.add_argument("--mode", default=DEFAULT_MODE)
    args = ap.parse_args()
    bundle(args.out, args.model, args.hub_model, args.mode)


if __name__ == "__main__":
    main()
