"""Thai -> English query expansion with a small security / web-app glossary.

Most of the corpus (OWASP, CWE, the assessment reports) is English, while many
questions are Thai. A multilingual embedding model only partly bridges that gap,
and BM25 cannot bridge it at all. Appending the English terms for the Thai words
in a query lets BM25 match English documents and nudges the embedding too.

The glossary is general vocabulary for web security and web apps; it is not a
list of eval answers. Longer keys win, so "ฝั่ง client" is used before "client".
"""

from __future__ import annotations

import json
import re
from pathlib import Path

CACHE = Path(__file__).resolve().parent.parent / "data" / "translations.json"

GLOSSARY: dict[str, str] = {
    # people, roles, access
    "ผู้ใช้": "user",
    "ผู้ดูแลระบบ": "admin administrator",
    "ผู้ดูแล": "admin",
    "แอดมิน": "admin",
    "ผู้โจมตี": "attacker",
    "เจ้าของ": "owner",
    "บทบาท": "role",
    "สิทธิ์": "permission authorization access",
    "สิทธิ": "permission authorization",
    "ไม่ได้รับอนุญาต": "unauthorized",
    "อนุญาต": "allow permitted",
    "เข้าถึง": "access",
    "ยืนยันตัวตน": "authentication",
    "ยืนยัน": "confirm confirmation verify",
    "เข้าสู่ระบบ": "login sign in",
    "ล็อกอิน": "login",
    "ออกจากระบบ": "logout",
    "สมัครสมาชิก": "register sign up",
    "สมัคร": "register",
    "รหัสผ่าน": "password",
    "ลืมรหัสผ่าน": "forgot password reset",
    "เซสชัน": "session",
    "คุกกี้": "cookie",
    "โทเค็น": "token",
    # data and storage
    "ข้อมูล": "data",
    "ฐานข้อมูล": "database",
    "ตาราง": "table",
    "แถว": "row",
    "ไฟล์": "file",
    "อัปโหลด": "upload",
    "ดาวน์โหลด": "download",
    "รูปภาพ": "image",
    "รูป": "image",
    "สำรองข้อมูล": "backup",
    "สำรอง": "backup",
    "นำเข้า": "import",
    "ส่งออก": "export",
    "ลบ": "delete",
    "แก้ไข": "modify edit",
    "แก้": "modify tamper",
    "ปลอม": "forge fake spoof",
    "ซ่อน": "hidden hide",
    "ปิดผนึก": "sealed",
    "จดหมาย": "letter",
    "ข้อความ": "message text",
    "บันทึก": "log save note",
    "ประวัติ": "history",
    # secrets and crypto
    "ความลับ": "secret",
    "คีย์": "key",
    "กุญแจ": "key",
    "เข้ารหัส": "encrypt encryption",
    "ถอดรหัส": "decrypt decode",
    "แฮช": "hash",
    "รั่วไหล": "leak exposure",
    "รั่ว": "leak",
    "หลุด": "leak exposed",
    "เปิดเผย": "disclosure expose",
    "ตัวแปร": "variable",
    "สภาพแวดล้อม": "environment",
    # app structure
    "ฝั่ง client": "client-side client",
    "ฝั่งไคลเอนต์": "client-side client",
    "ฝั่ง server": "server-side server",
    "ฝั่งเซิร์ฟเวอร์": "server-side server",
    "เซิร์ฟเวอร์": "server",
    "เบราว์เซอร์": "browser",
    "หน้าเว็บ": "web page",
    "คำขอ": "request",
    "ตอบกลับ": "response",
    "ส่วนหัว": "header",
    "ลิงก์": "link url",
    "เปลี่ยนเส้นทาง": "redirect",
    "คำสั่ง": "command",
    "สคริปต์": "script",
    "ฟอร์ม": "form input",
    "ช่องกรอก": "input field",
    # commerce
    "ราคา": "price amount",
    "สินค้า": "product item",
    "ตะกร้า": "cart",
    "คำสั่งซื้อ": "order",
    "ชำระเงิน": "payment",
    "ส่วนลด": "discount coupon",
    "แต้ม": "points reward",
    "รางวัล": "reward",
    # checks and controls
    "ตรวจสอบ": "check validate validation",
    "ตรวจ": "check",
    "เช็ก": "check validate",
    "เช็ค": "check validate",
    "กฎ": "rule policy",
    "นโยบาย": "policy",
    "จำกัด": "limit restrict",
    "จำนวนครั้ง": "rate limit",
    "เดา": "guess brute force",
    "กรอง": "filter sanitize",
    "หลบเลี่ยง": "bypass evade",
    "เลี่ยง": "bypass",
    "ข้าม": "bypass skip",
    # vulnerabilities and testing
    "ช่องโหว่": "vulnerability",
    "โจมตี": "attack exploit",
    "ป้องกัน": "prevent prevention defense",
    "ความปลอดภัย": "security",
    "ปลอดภัย": "secure safe",
    "ข้อผิดพลาด": "error",
    "แจ้งเตือน": "alert warning",
    "ความเสี่ยง": "risk",
    "ความรุนแรง": "severity",
    "แก้ปัญหา": "fix remediation",
    "พื้นผิวการโจมตี": "attack surface",
    "ไลบรารี": "library dependency",
}

_KEYS = sorted(GLOSSARY, key=len, reverse=True)
_THAI = re.compile(r"[฀-๿]")


def expand(query: str) -> str:
    """Return the query with English terms appended for the Thai words it contains."""
    if not _THAI.search(query):
        return query
    rest, terms = query.lower(), []
    for key in _KEYS:
        if key in rest:
            terms.append(GLOSSARY[key])
            rest = rest.replace(key, " ")      # so "ลืมรหัสผ่าน" does not also count "รหัสผ่าน"
    return f"{query} {' '.join(terms)}" if terms else query


TRANSLATE_PROMPT = """Translate this web-security search query into English search keywords.
Keep identifiers, code and English terms as they are. Add the standard English security term
for the problem described (e.g. "price tampering", "mass assignment"). Reply with one line
of keywords only."""


def llm_expand(query: str) -> str:
    """Append an LLM translation of a Thai query. Cached on disk so evals are repeatable."""
    if not _THAI.search(query):
        return query
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    if query not in cache:
        from . import llm
        cache[query] = llm.chat([{"role": "system", "content": TRANSLATE_PROMPT},
                                 {"role": "user", "content": query}], max_tokens=80, fast=True)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return f"{query} {cache[query]}"
