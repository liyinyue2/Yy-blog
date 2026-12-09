"""用户记忆：候选提取（模型提、用户定）+ CRUD + 提示词注入。

三条边界写在这里，别在调用处再讨论：

1. **禁止自动落库**：模型只负责"提候选"，候选一律 `status='pending'`，
   必须由用户在对话里的确认卡点「记住」才变 `active`。没有用户确认的内容
   永远不进提示词。
2. **无关键词零调用**：只有用户消息命中 `INTENT_WORDS`（"记住/以后都/我的偏好是/
   叫我"等）时才允许调一次模型做提取。这是成本闸门，也是隐私边界 ——
   随便一句闲聊不该触发"分析你这个人"。
3. **敏感信息硬拦**：含 `sk-` / `Bearer ` / `password=` / `api_key` 等内容
   一律拒绝，不落库、不回显。记忆是长期存下来的文本，泄一次就永久泄。

注入侧（`prompt_items`）：只取 `status='active'`，最多 8 条、总长 ≤400 字，
按 `updated_at DESC` 截断（**新的优先**：用户刚确认的偏好比半年前的一句更该生效）。
"""
import json
import logging
import re

from app.core.database import db
from app.modules.ai import analyst

logger = logging.getLogger(__name__)

KINDS = ("nickname", "style", "plan_pref", "note")
MAX_ITEMS = 8
MAX_TOTAL_CHARS = 400
MAX_CONTENT_CHARS = 200
MAX_CANDIDATES = 3
EXTRACT_TIMEOUT = 8

# 记忆意图关键词：命中任一个才允许调模型。刻意用"显式指令"词，
# 不用"我喜欢/我习惯"这类日常表述 —— 那会把闲聊误判成偏好。
INTENT_WORDS = (
    "记住", "记一下", "记下来", "帮我记", "以后都", "以后叫", "以后用",
    "我的偏好", "我偏好", "叫我", "称呼我", "别叫我", "请叫我",
)

# 敏感模式：命中即拒绝（大小写不敏感）
SECRET_PATTERNS = re.compile(
    r"(sk-[A-Za-z0-9_\-]{4,}|Bearer\s+[A-Za-z0-9._\-]{8,}|password\s*=|passwd\s*="
    r"|api[_-]?key\s*=|secret\s*=|-----BEGIN [A-Z ]*PRIVATE KEY-----)",
    re.IGNORECASE,
)

EXTRACT_SYSTEM = """你负责从用户的一句话里提取"值得长期记住的个人信息"。

只在用户**明确要求记住**或**明确表达长期偏好**时才提取；否则返回空数组。

可用的 kind 只有四种：
- nickname：希望被怎么称呼（如"以后叫我阿远"）
- style：交流风格偏好（如"别用表格，用短句"）
- plan_pref：做事/计划的偏好（如"我偏好晚上做需要专注的事"）
- note：其他值得长期记住的事实（如"我用 FastAPI 做后端"）

硬约束：
1. 只输出 JSON，不要任何解释、不要 Markdown 代码块：{"items":[{"kind":"...","content":"..."}]}
2. 最多 3 条；没有可提取的就输出 {"items":[]}
3. content 用用户的原话或紧凑改写，不超过 60 字，不得编造用户没说过的事
4. 绝不提取密码、密钥、令牌、身份证号等敏感信息
"""


# ---------- 校验 ----------

def looks_secret(text: str) -> bool:
    return bool(SECRET_PATTERNS.search(text or ""))


def normalize(kind: str, content: str) -> tuple[str, str]:
    """归一并校验；非法抛 ValueError（路由层转 400）。"""
    kind = (kind or "").strip()
    if kind not in KINDS:
        raise ValueError(f"kind 只能是 {'/'.join(KINDS)}")
    text = (content or "").strip()
    if not text:
        raise ValueError("内容不能为空")
    if len(text) > MAX_CONTENT_CHARS:
        raise ValueError(f"内容不超过 {MAX_CONTENT_CHARS} 字")
    if looks_secret(text):
        raise ValueError("内容疑似包含密钥/密码，拒绝保存")
    return kind, text


def has_intent(text: str) -> bool:
    raw = (text or "").strip()
    return bool(raw) and any(word in raw for word in INTENT_WORDS)


# ---------- 读写 ----------

_COLS = "id, user_id, kind, content, status, source, created_at, updated_at"


def _out(row) -> dict:
    return {k: row[k] for k in ("id", "kind", "content", "status", "source",
                                "created_at", "updated_at")}


def list_items(user_id: int, status: str = "", kind: str = "") -> dict:
    sql = f"SELECT {_COLS} FROM assistant_memories WHERE user_id = ?"
    params: list = [int(user_id)]
    if status in ("pending", "active", "rejected"):
        sql += " AND status = ?"
        params.append(status)
    if kind in KINDS:
        sql += " AND kind = ?"
        params.append(kind)
    sql += " ORDER BY updated_at DESC, id DESC LIMIT 100"
    rows = db.conn().execute(sql, params).fetchall()
    return {"items": [_out(r) for r in rows], "total": len(rows)}


def get_item(user_id: int, mid: int) -> dict | None:
    row = db.conn().execute(
        f"SELECT {_COLS} FROM assistant_memories WHERE id = ? AND user_id = ?",
        (int(mid), int(user_id))).fetchone()
    return _out(row) if row else None


def _insert(user_id: int, kind: str, content: str, status: str, source: str) -> int | None:
    """插入一条；`(user_id, kind, content)` 已存在时返回 None（幂等）。"""
    conn = db.conn()
    try:
        cur = conn.execute(
            "INSERT INTO assistant_memories (user_id, kind, content, status, source)"
            " VALUES (?,?,?,?,?)", (int(user_id), kind, content, status, source))
        conn.commit()
        return int(cur.lastrowid)
    except Exception:                                   # noqa: BLE001  唯一索引冲突
        conn.rollback()
        return None


def create(user_id: int, kind: str, content: str, status: str = "active",
           source: str = "user") -> dict:
    kind, content = normalize(kind, content)
    mid = _insert(user_id, kind, content, status, source)
    if mid is None:
        row = db.conn().execute(
            f"SELECT {_COLS} FROM assistant_memories WHERE user_id=? AND kind=? AND content=?",
            (int(user_id), kind, content)).fetchone()
        return _out(row) if row else {"id": 0}
    return get_item(user_id, mid) or {"id": 0}


def update(user_id: int, mid: int, content: str) -> dict | None:
    item = get_item(user_id, mid)
    if item is None:
        return None
    _, content = normalize(item["kind"], content)
    conn = db.conn()
    conn.execute(
        "UPDATE assistant_memories SET content = ?, updated_at = datetime('now','localtime')"
        " WHERE id = ? AND user_id = ?", (content, int(mid), int(user_id)))
    conn.commit()
    return get_item(user_id, mid)


def set_status(user_id: int, mid: int, status: str) -> dict | None:
    if status not in ("pending", "active", "rejected"):
        raise ValueError("状态非法")
    if get_item(user_id, mid) is None:
        return None
    conn = db.conn()
    conn.execute(
        "UPDATE assistant_memories SET status = ?, updated_at = datetime('now','localtime')"
        " WHERE id = ? AND user_id = ?", (status, int(mid), int(user_id)))
    conn.commit()
    return get_item(user_id, mid)


def delete(user_id: int, mid: int) -> bool:
    """硬删。

    选择硬删的理由：记忆是用户自己写下的**偏好**，删掉就该彻底消失；
    软删（归档）会让"我删了但它还在库里/还可能被注入"的疑虑无法自证清白，
    而这个功能最需要的恰恰是可信。归档能力由 `status='rejected'` 承担
    （忽略的候选保留可追溯，用户仍可删）。
    """
    conn = db.conn()
    cur = conn.execute("DELETE FROM assistant_memories WHERE id = ? AND user_id = ?",
                       (int(mid), int(user_id)))
    conn.commit()
    return bool(cur.rowcount)


# ---------- 提示词注入 ----------

def prompt_items(user_id: int) -> list[dict]:
    """给系统提示用的记忆：只取 active，最多 8 条、总长 ≤400 字（新的优先）。"""
    rows = db.conn().execute(
        "SELECT kind, content FROM assistant_memories"
        " WHERE user_id = ? AND status = 'active'"
        " ORDER BY updated_at DESC, id DESC LIMIT ?", (int(user_id), MAX_ITEMS)).fetchall()
    out: list[dict] = []
    used = 0
    for row in rows:
        content = (row["content"] or "").strip()
        if not content:
            continue
        if used + len(content) > MAX_TOTAL_CHARS:
            break
        out.append({"kind": row["kind"], "content": content})
        used += len(content)
    return out


# ---------- 候选提取（模型提、用户定） ----------

def _parse_items(text: str) -> list[dict]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError:
        return []
    items = data.get("items") if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


def extract_candidates(user_id: int, text: str) -> dict:
    """从一句话里提候选记忆；**没命中关键词时一次模型调用都不发**。

    返回：{"items": [...pending 记忆...], "model_calls": 0|1, "skipped": 原因}
    """
    message = (text or "").strip()
    if not message:
        return {"items": [], "model_calls": 0, "skipped": "empty"}
    if not has_intent(message):
        return {"items": [], "model_calls": 0, "skipped": "no_intent"}

    result = analyst.analyze("memory_extract", {"user_message": message[:500]},
                             prompt_hint="只输出 JSON：{\"items\":[{\"kind\":\"...\",\"content\":\"...\"}]}",
                             fallback="", timeout=EXTRACT_TIMEOUT, system=EXTRACT_SYSTEM)
    error = result.get("error") or ""
    calls = 0 if (result.get("source") == "rule" and "未配置" in error) else 1
    if result.get("source") != "model":
        return {"items": [], "model_calls": calls, "skipped": "model_unavailable"}

    inserted: list[dict] = []
    dropped = 0
    for item in _parse_items(result.get("text") or "")[:MAX_CANDIDATES]:
        if not isinstance(item, dict):
            continue
        try:
            kind, content = normalize(str(item.get("kind") or ""), str(item.get("content") or ""))
        except ValueError:
            dropped += 1          # 含密钥 / 非法 kind / 超长：静默丢弃，不回显内容
            continue
        mid = _insert(int(user_id), kind, content, "pending", "model")
        row = get_item(user_id, mid) if mid else None
        if row is not None:
            inserted.append(row)
    return {"items": inserted, "model_calls": calls, "skipped": "", "dropped": dropped}
