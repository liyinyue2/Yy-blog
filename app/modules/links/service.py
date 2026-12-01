"""友链服务：存在 settings 表（key=friend_links，JSON 数组）。

为什么不用独立表：友链是低频、小体量、整表替换的配置型数据。
走 settings 可以零迁移（v4.6 正在改 migrate_v2.py，避免撞车），
且天然随备份/迁移一起走。
"""
import json

from app.core.audit import audit_log
from app.core.database import db

KEY = "friend_links"
MAX_ITEMS = 60
MAX_NAME = 40
MAX_DESC = 120
MAX_URL = 300


def _clean(items: list) -> list[dict]:
    """规范化并丢弃非法项；不抛异常，保证脏数据不会卡住读接口。"""
    out: list[dict] = []
    for raw in (items or [])[:MAX_ITEMS]:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()[:MAX_NAME]
        url = str(raw.get("url") or "").strip()[:MAX_URL]
        desc = str(raw.get("desc") or "").strip()[:MAX_DESC]
        if not name or not url.lower().startswith(("http://", "https://")):
            continue
        out.append({"name": name, "url": url, "desc": desc})
    return out


def get_links() -> list[dict]:
    row = db.conn().execute("SELECT value FROM settings WHERE key = ?", (KEY,)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        data = json.loads(row["value"])
    except (TypeError, ValueError):
        return []
    return _clean(data if isinstance(data, list) else [])


def save_links(items: list, user_name: str, ip: str = "-") -> list[dict]:
    clean = _clean(items)
    conn = db.conn()
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (KEY, json.dumps(clean, ensure_ascii=False)))
    conn.commit()
    audit_log("links-update", f"{len(clean)} 条", ip, user=user_name)
    return clean
