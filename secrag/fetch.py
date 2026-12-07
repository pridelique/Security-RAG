"""Download the open corpus into data/raw/.

    python -m secrag.fetch

- OWASP Cheat Sheet Series (CC BY-SA 4.0) - https://github.com/OWASP/CheatSheetSeries
- MITRE CWE catalog (CWE Terms of Use)      - https://cwe.mitre.org
"""

from __future__ import annotations

import io
import json
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
UA = {"User-Agent": "sec-rag-fetch"}

OWASP_LIST = "https://api.github.com/repos/OWASP/CheatSheetSeries/contents/cheatsheets"
CWE_ZIP = "https://cwe.mitre.org/data/xml/cwec_latest.xml.zip"


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def fetch_owasp() -> None:
    out = RAW / "owasp"
    out.mkdir(parents=True, exist_ok=True)
    items = [x for x in json.loads(get(OWASP_LIST)) if x["name"].endswith(".md")]
    for i, x in enumerate(items, 1):
        dest = out / x["name"]
        if not dest.exists():
            dest.write_bytes(get(x["download_url"]))
        print(f"\r  owasp {i}/{len(items)}", end="")
    print()


def fetch_cwe() -> None:
    out = RAW / "cwe"
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(get(CWE_ZIP))) as z:
        name = next(n for n in z.namelist() if n.endswith(".xml"))
        (out / "cwec.xml").write_bytes(z.read(name))
    print(f"  cwe   {name}")


if __name__ == "__main__":
    fetch_owasp()
    fetch_cwe()
