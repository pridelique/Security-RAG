"""Retrieval eval: hit@k and MRR over eval/questions.jsonl.

    python -m secrag.evaluate                         # all modes, default model
    python -m secrag.evaluate --modes hybrid --model BAAI/bge-m3
    python -m secrag.evaluate --set heldout           # questions written after tuning
    python -m secrag.evaluate --check                 # only validate the gold labels

A question counts as answered at k when ANY chunk matching ANY of its gold specs
is in the top k. A gold spec is {"file": <path suffix>, "contains": <lowercase text>}.
Gold is defined by file + text rather than chunk id, so it survives re-chunking.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

from .index import DEFAULT_MODEL, Searcher, is_private, load_chunks, private_patterns

ROOT = Path(__file__).resolve().parent.parent
SETS = {"dev": ROOT / "eval" / "questions.jsonl",       # written and tuned on together
        "heldout": ROOT / "eval" / "heldout.jsonl"}    # written after the glossary was frozen
RESULTS = ROOT / "eval" / "results"
# --private: the full sets, incl. questions about client work, over every chunk.
# eval/private/ is gitignored; the public numbers never touch private documents.
PRIVATE = ROOT / "eval" / "private"
KS = (1, 3, 5, 10)


def public_chunks() -> list[dict]:
    pats = private_patterns()
    return [c for c in load_chunks() if not is_private(c, pats)]


def load_questions(name: str = "dev", private: bool = False) -> list[dict]:
    path = PRIVATE / SETS[name].name if private else SETS[name]
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def matches(chunk: dict, spec: dict) -> bool:
    if "file" in spec and not chunk["file"].endswith(spec["file"]):
        return False
    if "source" in spec and chunk["source"] != spec["source"]:
        return False
    return "contains" not in spec or spec["contains"] in chunk["text"].lower()


def relevant_ids(chunks: list[dict], q: dict) -> set[str]:
    return {c["id"] for c in chunks if any(matches(c, s) for s in q["gold"])}


def check(chunks: list[dict], questions: list[dict]) -> bool:
    ok = True
    for q in questions:
        for spec in q["gold"]:
            if not any(matches(c, spec) for c in chunks):
                print(f"  ! {q['id']}: no chunk matches {spec}")
                ok = False
    print(f"{len(questions)} questions, gold labels {'OK' if ok else 'have problems'}")
    return ok


def run(searcher: Searcher, questions: list[dict], mode: str) -> dict:
    per_q = []
    searcher.search("warm up", mode, 1)      # load models / build BM25 outside the timer
    t0 = time.perf_counter()
    for q in questions:
        rel = relevant_ids(searcher.chunks, q)
        hits = [h.id for h in searcher.search(q["q"], mode, max(KS))]
        rank = next((i + 1 for i, h in enumerate(hits) if h in rel), None)
        per_q.append({"id": q["id"], "lang": q["lang"], "type": q["type"], "rank": rank, "top": hits[:3]})
    ms = (time.perf_counter() - t0) * 1000 / len(questions)
    return {"mode": mode, "model": searcher.model_name, "ms_per_query": round(ms, 1), "per_question": per_q}


def summarize(per_q: list[dict]) -> dict:
    n = len(per_q)
    out = {f"hit@{k}": sum(1 for r in per_q if r["rank"] and r["rank"] <= k) / n for k in KS}
    out["mrr@10"] = sum(1 / r["rank"] for r in per_q if r["rank"]) / n
    out["n"] = n
    return out


def breakdown(per_q: list[dict], key: str) -> dict[str, dict]:
    groups: dict[str, list] = defaultdict(list)
    for r in per_q:
        groups[r[key]].append(r)
    return {g: summarize(rs) for g, rs in sorted(groups.items())}


def table(rows: list[tuple[str, dict]], title: str) -> str:
    lines = [f"\n**{title}**\n", "| | n | hit@1 | hit@3 | hit@5 | hit@10 | MRR@10 |", "|---|---|---|---|---|---|---|"]
    for name, s in rows:
        lines.append(f"| {name} | {s['n']} | {s['hit@1']:.2f} | {s['hit@3']:.2f} | {s['hit@5']:.2f} | "
                     f"{s['hit@10']:.2f} | {s['mrr@10']:.3f} |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", nargs="+", default=["bm25-nothai", "bm25", "vector", "hybrid", "hybrid-routed"])
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--set", default="dev", choices=list(SETS))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--misses", action="store_true", help="list questions missed at k=10")
    ap.add_argument("--private", action="store_true", help="full sets over all chunks, incl. client work")
    args = ap.parse_args()

    questions = load_questions(args.set, args.private)
    if not check(load_chunks() if args.private else public_chunks(), questions) or args.check:
        return

    searcher = Searcher(args.model, public=not args.private)
    results = PRIVATE / "results" if args.private else RESULTS
    results.mkdir(parents=True, exist_ok=True)
    runs = []
    for mode in args.modes:
        r = run(searcher, questions, mode)
        r["overall"] = summarize(r["per_question"])
        runs.append(r)
        tag = f"{args.set}__{mode}__{args.model.split('/')[-1]}"
        (results / f"{tag}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")

    label = lambda r: f"{r['mode']} ({r['model'].split('/')[-1]})"
    print(table([(label(r), r["overall"]) for r in runs], "Overall"))
    for key in ("type", "lang"):
        rows = [(f"{label(r)} · {g}", s) for r in runs for g, s in breakdown(r["per_question"], key).items()]
        print(table(rows, f"By {key}"))
    print("\nms/query:", {label(r): r["ms_per_query"] for r in runs})

    if args.misses:
        qtext = {q["id"]: q["q"] for q in questions}
        for r in runs:
            miss = [p for p in r["per_question"] if not p["rank"]]
            print(f"\n{label(r)} missed {len(miss)}:")
            for p in miss:
                print(f"  {p['id']} {qtext[p['id']]!r} -> {p['top'][:2]}")


if __name__ == "__main__":
    main()
