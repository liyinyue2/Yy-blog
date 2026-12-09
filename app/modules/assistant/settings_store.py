"""每用户主动交流偏好（10 项）的读写。

为什么不复用 `settings` 键值表：那张表是**站点级**配置（首页文案、config_store 用它
精确读 `WHERE key IN (...)`）。把每用户偏好塞成 `assistant:{uid}:xxx` 会让账号隔离
依赖字符串拼接，也无法原子部分更新。**隔离必须是结构性的** → 独立表，user_id 主键。

无行时返回默认值且**不落库**（`INSERT` 只发生在第一次 PUT），这样"从没进过设置页"
的用户不会在数据库里凭空多出一行，也让默认值只有一处事实源（`DEFAULTS`）。
"""
from app.core.database import db

# 10 项偏好 + 默认值。顺序与前端设置面板一致。
DEFAULTS: dict = {
    "proactive_enabled": 1,
    "greeting_enabled": 1,
    "task_reminders": 1,
    "project_risk_reminders": 1,
    "completion_feedback": 1,
    "frequency": "normal",          # quiet | normal | chatty
    "dnd_start": "23:00",
    "dnd_end": "07:00",
    "show_bubble": 1,
    "reply_style": "concise",       # concise | friendly | playful
}

ENUMS = {
    "frequency": ("quiet", "normal", "chatty"),
    "reply_style": ("concise", "friendly", "playful"),
}

INT_FIELDS = ("proactive_enabled", "greeting_enabled", "task_reminders",
              "project_risk_reminders", "completion_feedback", "show_bubble")

STR_FIELDS = ("frequency", "dnd_start", "dnd_end", "reply_style")

_COLUMNS = tuple(DEFAULTS)


def _hm_ok(value: str) -> str:
    """校验 HH:MM 并归一；非法抛 ValueError（调用方转 400，绝不静默存脏值）。"""
    text = (value or "").strip()
    parts = text.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise ValueError("时间需为 HH:MM 格式")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("时间超出范围（00:00–23:59）")
    return f"{hour:02d}:{minute:02d}"


def defaults() -> dict:
    return dict(DEFAULTS)


def get(user_id: int) -> dict:
    """读该用户偏好；没有行就返回默认值（不写库）。"""
    row = db.conn().execute(
        "SELECT " + ", ".join(_COLUMNS) + " FROM assistant_settings WHERE user_id = ?",
        (int(user_id),)).fetchone()
    if row is None:
        return defaults()
    out = defaults()
    for key in _COLUMNS:
        if row[key] is not None:
            out[key] = row[key]
    return out


def normalize(patch: dict) -> dict:
    """把外部传入的 PUT body 归一成合法值；只接受白名单字段。

    未知字段**忽略**而不是报错：前端多传一个装饰性字段不该让保存失败。
    """
    if not isinstance(patch, dict):
        raise ValueError("设置必须是对象")
    out: dict = {}
    for key in INT_FIELDS:
        if key in patch and patch[key] is not None:
            out[key] = 1 if bool(int(patch[key])) else 0
    for key in ("frequency", "reply_style"):
        if key in patch and patch[key] is not None:
            value = str(patch[key]).strip()
            if value not in ENUMS[key]:
                raise ValueError(f"{key} 只能是 {'/'.join(ENUMS[key])}")
            out[key] = value
    for key in ("dnd_start", "dnd_end"):
        if key in patch and patch[key] is not None:
            out[key] = _hm_ok(str(patch[key]))
    return out


def save(user_id: int, patch: dict) -> dict:
    """部分更新（UPSERT）。首次写入才 INSERT，之后只改传了的列。"""
    values = normalize(patch)
    current = get(user_id)
    current.update(values)
    merged = {key: current[key] for key in _COLUMNS}
    placeholders = ", ".join("?" for _ in _COLUMNS)
    updates = ", ".join(f"{key} = excluded.{key}" for key in _COLUMNS)
    db.conn().execute(
        "INSERT INTO assistant_settings (user_id, " + ", ".join(_COLUMNS) + ")"
        " VALUES (?, " + placeholders + ")"
        " ON CONFLICT(user_id) DO UPDATE SET " + updates
        + ", updated_at = datetime('now','localtime')",
        [int(user_id)] + [merged[key] for key in _COLUMNS])
    db.conn().commit()
    return get(user_id)


def hint_style(user_id: int) -> str:
    """回复风格（供 compose 拼 prompt 用）；读取失败一律返回默认值。"""
    try:
        return str(get(user_id).get("reply_style") or "concise")
    except Exception:                                  # noqa: BLE001
        return "concise"
