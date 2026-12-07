"""Small markdown helpers: heading-aware section parsing that respects code fences."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")


@dataclass
class Section:
    path: list[str]          # heading titles from H1 down to this section
    level: int               # heading level of this section (0 = text before any heading)
    lines: list[str] = field(default_factory=list)

    @property
    def body(self) -> str:
        return "\n".join(self.lines).strip()


def clean(text: str) -> str:
    """Replace images with their alt text and squeeze blank lines."""
    text = IMAGE_RE.sub(lambda m: f"[image: {m.group(1)}]" if m.group(1) else "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_sections(md: str, split_level: int) -> tuple[str, list[Section]]:
    """Split markdown into sections at headings of level <= split_level.

    Deeper headings stay inside their parent's body. Headings inside code
    fences are ignored. Returns (document title, sections).
    """
    title = ""
    stack: list[tuple[int, str]] = []   # (level, title) of open headings
    sections: list[Section] = [Section(path=[], level=0)]
    in_fence = False

    for line in md.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
            sections[-1].lines.append(line)
            continue
        m = None if in_fence else HEADING_RE.match(line)
        if m and len(m.group(1)) <= split_level:
            level, text = len(m.group(1)), m.group(2).strip()
            if level == 1 and not title:
                title = text
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, text))
            sections.append(Section(path=[t for _, t in stack], level=level))
        else:
            sections[-1].lines.append(line)

    return title, [s for s in sections if s.body]


def split_paragraphs(text: str, max_chars: int) -> list[str]:
    """Pack paragraphs (never cutting through a code fence) into pieces <= max_chars."""
    blocks: list[str] = []
    cur: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
        if not line.strip() and not in_fence:
            if cur:
                blocks.append("\n".join(cur))
                cur = []
        else:
            cur.append(line)
    if cur:
        blocks.append("\n".join(cur))

    # a single block (long code fence, big table) can still be too big: cut it by lines
    sized: list[str] = []
    for b in blocks:
        if len(b) <= max_chars:
            sized.append(b)
            continue
        part = ""
        for line in b.splitlines():
            while len(line) > max_chars:              # one enormous line
                sized.append(line[:max_chars])
                line = line[max_chars:]
            if part and len(part) + len(line) + 1 > max_chars:
                sized.append(part)
                part = line
            else:
                part = f"{part}\n{line}" if part else line
        if part:
            sized.append(part)
    blocks = sized

    pieces: list[str] = []
    buf = ""
    for b in blocks:
        if buf and len(buf) + len(b) + 2 > max_chars:
            pieces.append(buf)
            buf = b
        else:
            buf = f"{buf}\n\n{b}" if buf else b
    if buf:
        pieces.append(buf)
    return pieces
