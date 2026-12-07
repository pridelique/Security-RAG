"""Turn one markdown file into retrieval chunks, with a strategy per source."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .markdown import Section, clean, parse_sections, split_paragraphs


@dataclass
class Chunk:
    id: str
    source: str
    file: str                 # path relative to the source root
    title: str                # document title (H1)
    heading_path: list[str]
    body: str                 # chunk content only
    meta: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        """What gets embedded / indexed: breadcrumb + body, so short chunks keep context."""
        crumb = " > ".join(self.heading_path) or self.title
        return f"{crumb}\n\n{self.body}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["text"] = self.text
        d["n_chars"] = len(self.text)
        return d


# ---------------------------------------------------------------- sections

def _common_prefix(a: list[str], b: list[str]) -> list[str]:
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return a[:n]


def _merge_small(sections: list[Section], min_chars: int, max_chars: int) -> list[Section]:
    """Fold a tiny section into its neighbour (same document) while the result stays
    under max_chars. The merged chunk's path becomes the shared heading prefix, and
    each folded-in section keeps its own heading as a line in the body."""
    out: list[Section] = []
    for s in sections:
        prev = out[-1] if out else None
        small = len(s.body) < min_chars or (prev is not None and len(prev.body) < min_chars)
        if prev is not None and small and len(prev.body) + len(s.body) < max_chars:
            common = _common_prefix(prev.path, s.path) or prev.path[:1]
            if len(common) < len(prev.path):          # prev loses part of its breadcrumb
                lost = prev.path[len(common):]
                prev.lines = ["#" * prev.level + " " + " > ".join(lost), *prev.lines]
                prev.path = common
            sub = s.path[len(common):]
            if sub:
                prev.lines += ["", "#" * s.level + " " + " > ".join(sub)]
            prev.lines += s.lines
        else:
            out.append(Section(path=list(s.path), level=s.level, lines=list(s.lines)))
    return out


def chunk_sections(md: str, *, split_level: int, min_chars: int, max_chars: int) -> tuple[str, list[tuple[list[str], str]]]:
    title, sections = parse_sections(md, split_level)
    sections = _merge_small(sections, min_chars, max_chars)
    pieces: list[tuple[list[str], str]] = []
    for s in sections:
        body = clean(s.body)
        if not body:
            continue
        path = s.path or ([title] if title else [])
        parts = split_paragraphs(body, max_chars) if len(body) > max_chars else [body]
        for i, p in enumerate(parts):
            hp = path if len(parts) == 1 else [*path[:-1], f"{path[-1]} (part {i + 1}/{len(parts)})"] if path else path
            pieces.append((hp, p))
    return title, pieces


# ---------------------------------------------------------------- assessment

SEVERITIES = r"HIGH|MEDIUM|LOW-MEDIUM|LOW / INFO|LOW|INFO|CRITICAL"
NOTES_FINDING_RE = re.compile(rf"^\[({SEVERITIES})\]\s*(.+)$", re.I)
REPORT_FINDING_RE = re.compile(r"^F(\d+)\s*[—-]\s*(.+?)\s*\(([^)]+)\)\s*$")
STATUS_RE = re.compile(r"\*\*Status:?\*\*:?\s*(.+)", re.I)


def finding_meta(heading_path: list[str], body: str) -> dict:
    last = heading_path[-1] if heading_path else ""
    last = re.sub(r"\s*\(part \d+/\d+\)$", "", last)
    meta: dict = {}
    if m := NOTES_FINDING_RE.match(last):
        name, _, where = m.group(2).partition(" — ")
        meta |= {"kind": "finding", "severity": m.group(1).lower(), "finding": name.strip()}
        if where:
            meta["location"] = where.strip()
    elif m := REPORT_FINDING_RE.match(last):
        meta |= {"kind": "finding", "finding_id": f"F{m.group(1)}",
                 "finding": m.group(2).strip(), "severity": m.group(3).lower()}
    elif any(p.lower().lstrip("0123456789. ").startswith("verified secure") for p in heading_path):
        meta["kind"] = "verified-secure"
    else:
        meta["kind"] = "context"
    if s := STATUS_RE.search(body):
        meta["status"] = s.group(1).strip().rstrip(".")
    return meta


# ---------------------------------------------------------------- ctf

CTF_TITLE_RE = re.compile(r"^(.*?)\s*[—-]\s*(.*?)\s*\(([^,]+),\s*([^)]+)\)\s*$")
FLAG_RE = re.compile(r"\b(\w+)\{(?!\.\.\.\})[^}\n]*\}")


def redact_flags(md: str) -> str:
    """Hide real flag values in the '## Flag' section, keep the format (academy{...})."""
    out, in_flag = [], False
    for line in md.splitlines():
        if line.startswith("## "):
            in_flag = line[3:].strip().lower().startswith("flag")
        out.append(FLAG_RE.sub(r"\1{...}", line) if in_flag else line)
    return "\n".join(out)


def ctf_meta(title: str, rel: Path) -> dict:
    meta: dict = {"kind": "writeup"}
    parts = rel.parts
    if len(parts) >= 3:
        meta |= {"platform": parts[-3], "category": parts[-2]}
    if m := CTF_TITLE_RE.match(title):
        meta |= {"challenge": m.group(1).strip(), "category": m.group(3).strip().lower(),
                 "difficulty": m.group(4).strip().lower()}
    return meta


# ---------------------------------------------------------------- entry point

def chunk_file(path: Path, root: Path, cfg: dict) -> list[Chunk]:
    md = path.read_text(encoding="utf-8")
    rel = path.relative_to(root)
    source, strategy = cfg["name"], cfg["strategy"]
    chunks: list[Chunk] = []
    seen: set[str] = set()

    def add(title: str, hp: list[str], body: str, meta: dict) -> None:
        digest = hashlib.sha1(re.sub(r"\s+", " ", body).encode()).hexdigest()
        if digest in seen:      # same text twice in one file (e.g. a pasted-twice section)
            return
        seen.add(digest)
        cid = f"{source}:{rel.as_posix()}#{len(chunks)}"
        chunks.append(Chunk(cid, source, rel.as_posix(), title, hp, body, meta))

    if strategy == "whole":
        md = redact_flags(md)
        title, _ = parse_sections(md, 1)
        body = clean(re.sub(r"^#\s+.*\n", "", md, count=1))
        add(title, [title], body, ctf_meta(title, rel))
        return chunks

    title, pieces = chunk_sections(md, split_level=cfg.get("split_level", 3),
                                   min_chars=cfg.get("min_chars", 250),
                                   max_chars=cfg.get("max_chars", 1800))
    for hp, body in pieces:
        meta: dict = {}
        if strategy == "assessment":
            meta["app"] = rel.parts[0] if len(rel.parts) > 1 else None
            meta["doc_type"] = {"report.md": "report", "audit-findings.md": "working-notes"}.get(
                rel.name, rel.stem.lower())
            meta |= finding_meta(hp, body)
        else:
            meta["topic"] = title
            meta["doc_type"] = cfg.get("doc_type") or (rel.parts[0] if len(rel.parts) > 1 else "note")
        add(title, hp, body, meta)
    return chunks
