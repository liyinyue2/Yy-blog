"""S3 增量6：智能体角色（persona）纯逻辑层。

persona = 可复用的角色设定：系统提示词 + 工具子集。
- 安全边界不变：工具暴露仍由 env AGENT_TOOL_ALLOWLIST 兜底（guard 只认 registry.enabled()）；
  persona 子集只在其与暴露集**相交**范围内生效，是 UX/提示层，不是权限层。
- 空 allowlist = 全部暴露工具可用。
"""
from app.core.database import db
from app.core.audit import audit_log
from app.modules.ai.tools.registry import registry


def list_personas() -> list[dict]:
    rows = db.conn().execute(
        "SELECT * FROM ai_personas ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def get_persona(pid: int) -> dict:
    row = db.conn().execute("SELECT * FROM ai_personas WHERE id = ?", (pid,)).fetchone()
    if not row:
        raise KeyError(pid)
    return dict(row)


def _norm_allowlist(raw: str) -> str:
    """CSV → 去空去重保序 CSV；未知工具名报 ValueError（router 转 422）。"""
    names = registry.names()
    seen: list[str] = []
    for part in (raw or "").split(","):
        n = part.strip()
        if not n:
            continue
        if n not in names:
            raise ValueError(f"未知工具：{n}")
        if n not in seen:
            seen.append(n)
    return ",".join(seen)


def create_persona(name: str, system_prompt: str = "", tool_allowlist: str = "",
                   user: str = "-", ip: str = "-") -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("角色名不能为空")
    conn = db.conn()
    if conn.execute("SELECT 1 FROM ai_personas WHERE name = ?", (name,)).fetchone():
        raise ValueError(f"角色名已存在：{name}")
    allow = _norm_allowlist(tool_allowlist)
    conn.execute("INSERT INTO ai_personas (name, system_prompt, tool_allowlist) VALUES (?, ?, ?)",
                 (name, (system_prompt or "").strip(), allow))
    conn.commit()
    audit_log("ai-persona-create", name, ip, user)
    return get_persona(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def update_persona(pid: int, name: str | None = None, system_prompt: str | None = None,
                   tool_allowlist: str | None = None,
                   user: str = "-", ip: str = "-") -> dict:
    cur = get_persona(pid)
    new_name = (name if name is not None else cur["name"]).strip()
    if not new_name:
        raise ValueError("角色名不能为空")
    if new_name != cur["name"] and db.conn().execute(
            "SELECT 1 FROM ai_personas WHERE name = ?", (new_name,)).fetchone():
        raise ValueError(f"角色名已存在：{new_name}")
    new_prompt = cur["system_prompt"] if system_prompt is None else (system_prompt or "").strip()
    new_allow = cur["tool_allowlist"] if tool_allowlist is None else _norm_allowlist(tool_allowlist)
    conn = db.conn()
    conn.execute("UPDATE ai_personas SET name = ?, system_prompt = ?, tool_allowlist = ?,"
                 " updated_at = datetime('now','localtime') WHERE id = ?",
                 (new_name, new_prompt, new_allow, pid))
    conn.commit()
    audit_log("ai-persona-update", new_name, ip, user)
    return get_persona(pid)


def delete_persona(pid: int, user: str = "-", ip: str = "-") -> None:
    get_persona(pid)
    conn = db.conn()
    conn.execute("DELETE FROM ai_personas WHERE id = ?", (pid,))
    conn.execute("UPDATE ai_conversations SET persona_id = 0 WHERE persona_id = ?", (pid,))
    conn.commit()
    audit_log("ai-persona-delete", str(pid), ip, user)


def assign_persona(conversation_id: int, persona_id: int) -> None:
    conn = db.conn()
    if not conn.execute("SELECT 1 FROM ai_conversations WHERE id = ?", (conversation_id,)).fetchone():
        raise KeyError(conversation_id)
    if persona_id:
        get_persona(int(persona_id))
    conn.execute("UPDATE ai_conversations SET persona_id = ? WHERE id = ?",
                 (int(persona_id or 0), conversation_id))
    conn.commit()


def effective_tools(persona: dict) -> list[str]:
    """persona 工具子集 ∩ 当前暴露集；空 allowlist = 全部暴露工具。"""
    exposed = registry.names()
    allow = [n for n in (persona.get("tool_allowlist") or "").split(",") if n.strip()]
    if not allow:
        return list(exposed)
    return [n for n in exposed if n in set(allow)]
