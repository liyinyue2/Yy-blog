"""自定义页面服务：存在 settings 表（key=custom_pages，JSON 数组）。

同一套零迁移思路（v4.6 正在改 migrate_v2.py）。
slug 唯一、正文入库前过 sanitize_html，visible=false 的页面仅后台可见。
"""
import json
import re

from app.core.audit import audit_log
from app.core.database import db
from app.core.sanitize import sanitize_html

KEY = "custom_pages"
SLUG_RE = re.compile(r"^[\w][\w-]{0,63}$", re.UNICODE)
MAX_PAGES = 40


def _clean_one(raw: dict) -> dict | None:
    slug = str(raw.get("slug") or "").strip()[:64]
    title = str(raw.get("title") or "").strip()[:120]
    if not SLUG_RE.fullmatch(slug) or not title:
        return None
    return {
        "slug": slug,
        "title": title,
        "summary": str(raw.get("summary") or "").strip()[:300],
        "body": sanitize_html(str(raw.get("body") or ""))[:50000],
        "visible": bool(raw.get("visible", True)),
    }


def get_pages(include_hidden: bool = False) -> list[dict]:
    row = db.conn().execute("SELECT value FROM settings WHERE key = ?", (KEY,)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        data = json.loads(row["value"])
    except (TypeError, ValueError):
        return []
    pages: list[dict] = []
    for raw in (data if isinstance(data, list) else [])[:MAX_PAGES]:
        if isinstance(raw, dict):
            item = _clean_one(raw)
            if item:
                pages.append(item)
    if not include_hidden:
        pages = [p for p in pages if p["visible"]]
    return pages


def get_page(slug: str) -> dict | None:
    for page in get_pages(include_hidden=False):
        if page["slug"] == slug:
            return page
    return None


def save_pages(items: list, user_name: str, ip: str = "-") -> list[dict]:
    clean: list[dict] = []
    seen: set[str] = set()
    for raw in (items or [])[:MAX_PAGES]:
        if not isinstance(raw, dict):
            continue
        item = _clean_one(raw)
        if item and item["slug"] not in seen:
            seen.add(item["slug"])
            clean.append(item)
    conn = db.conn()
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (KEY, json.dumps(clean, ensure_ascii=False)))
    conn.commit()
    audit_log("pages-update", f"{len(clean)} 个页面", ip, user=user_name)
    return clean
