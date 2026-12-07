"""MITRE CWE catalog (XML) -> one chunk per weakness."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .chunking import Chunk

NS = {"c": "http://cwe.mitre.org/cwe-8"}


def _text(el: ET.Element | None) -> str:
    if el is None:
        return ""
    return re.sub(r"\s+", " ", " ".join(el.itertext())).strip()


def _bullets(parent: ET.Element | None, child: str, fmt, limit: int) -> list[str]:
    if parent is None:
        return []
    out = []
    for el in parent.findall(f"c:{child}", NS)[:limit]:
        line = fmt(el)
        if line:
            out.append(f"- {line}")
    return out


def _consequence(el: ET.Element) -> str:
    scopes = ", ".join(_text(s) for s in el.findall("c:Scope", NS))
    impacts = ", ".join(_text(i) for i in el.findall("c:Impact", NS))
    return f"{scopes}: {impacts}" if scopes or impacts else ""


def _mitigation(el: ET.Element) -> str:
    phase = ", ".join(_text(p) for p in el.findall("c:Phase", NS))
    desc = _text(el.find("c:Description", NS))
    if len(desc) > 400:
        desc = desc[:400].rsplit(" ", 1)[0] + " …"
    return f"[{phase}] {desc}" if phase else desc


def _example(el: ET.Element) -> str:
    ref = _text(el.find("c:Reference", NS))
    desc = _text(el.find("c:Description", NS))
    return f"{ref}: {desc}" if ref else ""


def cwe_chunks(path: Path, source: str = "cwe", max_chars: int = 3000) -> list[Chunk]:
    root = ET.parse(path).getroot()
    chunks: list[Chunk] = []
    for w in root.iterfind("c:Weaknesses/c:Weakness", NS):
        if w.get("Status") in ("Deprecated", "Obsolete"):
            continue
        cid, name = w.get("ID"), w.get("Name")
        title = f"CWE-{cid}: {name}"
        parts = [_text(w.find("c:Description", NS))]
        if ext := _text(w.find("c:Extended_Description", NS)):
            parts.append(ext[:800] + (" …" if len(ext) > 800 else ""))
        sections = [
            ("Common consequences", _bullets(w.find("c:Common_Consequences", NS), "Consequence", _consequence, 5)),
            ("Potential mitigations", _bullets(w.find("c:Potential_Mitigations", NS), "Mitigation", _mitigation, 4)),
            ("Observed examples", _bullets(w.find("c:Observed_Examples", NS), "Observed_Example", _example, 5)),
        ]
        for head, lines in sections:
            if lines:
                parts.append(f"{head}:\n" + "\n".join(lines))
        body = "\n\n".join(p for p in parts if p)
        if len(body) > max_chars:
            body = body[:max_chars].rsplit("\n", 1)[0]
        tech = sorted({t.get("Class") or t.get("Name") for t in w.iterfind("c:Applicable_Platforms/c:Technology", NS)} - {None})
        meta = {"kind": "weakness", "cwe_id": f"CWE-{cid}", "abstraction": w.get("Abstraction"),
                "status": w.get("Status"), "technology": tech}
        chunks.append(Chunk(f"{source}:CWE-{cid}", source, path.name, title, [title], body, meta))
    return chunks
