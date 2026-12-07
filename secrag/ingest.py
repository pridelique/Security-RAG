"""Read sources.toml, chunk every matching file, write data/chunks.jsonl.

    python -m secrag.ingest            # build chunks + print stats
    python -m secrag.ingest --show 5   # also print 5 sample chunks
"""

from __future__ import annotations

import argparse
import json
import statistics
import tomllib
from collections import Counter
from pathlib import Path

from .chunking import Chunk, chunk_file
from .cwe import cwe_chunks

ROOT = Path(__file__).resolve().parent.parent


def iter_files(cfg: dict) -> list[Path]:
    root = Path(cfg["root"])
    if not root.exists():
        print(f"  ! {cfg['name']}: {root} not found, skipped")
        return []
    files: set[Path] = set()
    for pattern in cfg["include"]:
        files |= {p for p in root.glob(pattern) if p.is_file()}
    for pattern in cfg.get("exclude", []):
        files -= set(root.glob(pattern))
    return sorted(files)


def build(config: Path) -> list[Chunk]:
    sources = tomllib.loads(config.read_text(encoding="utf-8"))["source"]
    chunks: list[Chunk] = []
    for cfg in sources:
        cfg["root"] = str((ROOT / cfg["root"]).resolve())   # relative roots are relative to the project
        root = Path(cfg["root"])
        for f in iter_files(cfg):
            if cfg["strategy"] == "cwe":
                chunks += cwe_chunks(f, cfg["name"], cfg.get("max_chars", 3000))
            else:
                chunks += chunk_file(f, root, cfg)
    return chunks


def report(chunks: list[Chunk]) -> None:
    by_source = Counter(c.source for c in chunks)
    print(f"\n{len(chunks)} chunks")
    for src, n in by_source.items():
        sizes = [len(c.text) for c in chunks if c.source == src]
        files = len({c.file for c in chunks if c.source == src})
        print(f"  {src:<11} {n:>4} chunks from {files:>2} files | chars "
              f"min {min(sizes)}  median {int(statistics.median(sizes))}  max {max(sizes)}")
    kinds = Counter(c.meta.get("kind", "-") for c in chunks if c.source == "assessment")
    if kinds:
        print("  assessment kinds:", dict(kinds))
    thai = sum(any("฀" <= ch <= "๿" for ch in c.text) for c in chunks)
    print(f"  chunks containing Thai: {thai}/{len(chunks)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=ROOT / "sources.toml")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "chunks.jsonl")
    ap.add_argument("--show", type=int, default=0, help="print N sample chunks")
    args = ap.parse_args()

    chunks = build(args.config)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as fh:
        for c in chunks:
            fh.write(json.dumps(c.to_dict(), ensure_ascii=False) + "\n")
    report(chunks)
    print(f"\nwrote {args.out}")
    step = max(1, len(chunks) // max(args.show, 1))
    for c in chunks[::step][: args.show]:
        print("\n" + "=" * 70 + f"\n{c.id}  {c.meta}\n" + "-" * 70 + "\n" + c.text[:700])


if __name__ == "__main__":
    main()
