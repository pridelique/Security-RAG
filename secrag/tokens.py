"""Tokenizer for BM25 over mixed Thai + English security text.

Thai has no spaces between words, so a plain whitespace/regex tokenizer turns a
whole Thai sentence into one token. Thai runs go through PyThaiNLP (newmm);
everything else uses a regex that keeps identifiers such as cwe-918, 127.0.0.1
or x-forwarded-for whole *and* also emits their parts.
"""

from __future__ import annotations

import re
from functools import lru_cache

THAI_RUN = re.compile(r"[฀-๿]+")
WORD = re.compile(r"[a-z0-9]+(?:[-_./][a-z0-9]+)*")
STOP = set("a an and are as at be by for from has have how i if in into is it its of on or that the this to was what when where which with you your".split())


@lru_cache(maxsize=1)
def _thai_tokenize():
    from pythainlp.corpus import thai_stopwords
    from pythainlp.tokenize import word_tokenize
    stop = thai_stopwords()   # ที่, จาก, ถูก, ได้ ... would otherwise dominate BM25 matches
    return lambda s: [t for t in word_tokenize(s, engine="newmm", keep_whitespace=False) if t not in stop]


def tokenize(text: str, thai: bool = True) -> list[str]:
    text = text.lower()
    out: list[str] = []
    pos = 0
    for m in THAI_RUN.finditer(text):
        out += _latin(text[pos:m.start()])
        out += _thai_tokenize()(m.group()) if thai else [m.group()]
        pos = m.end()
    out += _latin(text[pos:])
    return out


def _latin(s: str) -> list[str]:
    toks: list[str] = []
    for w in WORD.findall(s):
        if w in STOP:
            continue
        toks.append(w)
        if any(c in w for c in "-_./"):
            toks += [p for p in re.split(r"[-_./]", w) if p and p not in STOP]
    return toks
