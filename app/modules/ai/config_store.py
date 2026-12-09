"""AI 模型配置存储：数据库优先、环境变量兜底、密钥加密。

存储位置：复用 settings 键值表（不新增表、不做迁移）。
优先级：数据库已保存且已启用 → 数据库；否则 → 环境变量（.env）。

安全要点：
- API Key 用 Fernet（AES-128-CBC + HMAC，认证加密）存库，令牌前缀 v1: 便于日后轮换；
- 主密钥来自独立环境变量 AI_CONFIG_ENCRYPTION_KEY，绝不入库；
- 未配置主密钥时**拒绝保存密钥**（抛 ConfigError），调用方转成 400 提示；
- 对外结构体永远不含明文密钥，只有 has_key 布尔。
"""
import base64
import hashlib
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken

from app.core.audit import audit_log
from app.core.config import settings
from app.core.database import db

K_SERVICE = "ai_service_type"
K_BASE = "ai_base_url"
K_MODEL = "ai_model"
K_TIMEOUT = "ai_timeout"
K_ENABLED = "ai_enabled"
K_KEY_ENC = "ai_api_key_enc"
K_TEST_AT = "ai_last_test_at"
K_TEST_KIND = "ai_last_test_kind"
K_TEST_OK = "ai_last_test_ok"
K_TEST_MSG = "ai_last_test_message"

ALL_KEYS = (K_SERVICE, K_BASE, K_MODEL, K_TIMEOUT, K_ENABLED, K_KEY_ENC,
            K_TEST_AT, K_TEST_KIND, K_TEST_OK, K_TEST_MSG)

SERVICE_TYPES = ("openai", "vllm", "sglang", "ollama")
MIN_TIMEOUT, MAX_TIMEOUT = 5, 300
ENC_PREFIX = "v1:"


class ConfigError(Exception):
    """配置不合法（调用方转 400）。"""


@dataclass(frozen=True)
class EffectiveConfig:
    service_type: str
    base_url: str
    model: str
    api_key: str
    timeout: int
    source: str          # "db" | "env"
    has_key: bool


# ---------- 加解密 ----------

def master_key_ready() -> bool:
    return len((settings.AI_CONFIG_ENCRYPTION_KEY or "").strip()) >= 16


def _fernet() -> Fernet | None:
    raw = (settings.AI_CONFIG_ENCRYPTION_KEY or "").strip()
    if len(raw) < 16:
        return None
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest()))


def encrypt_secret(plain: str) -> str:
    f = _fernet()
    if f is None:
        raise ConfigError(
            "未配置主密钥 AI_CONFIG_ENCRYPTION_KEY（至少 16 字符），"
            "为避免明文入库，已拒绝保存 API Key。请先在 .env 中设置后重启一次。")
    return ENC_PREFIX + f.encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    f = _fernet()
    if f is None or not token.startswith(ENC_PREFIX):
        return ""
    try:
        return f.decrypt(token[len(ENC_PREFIX):].encode()).decode()
    except (InvalidToken, ValueError):
        return ""     # 主密钥变更或数据损坏：视为无密钥，不抛异常


# ---------- 读写 ----------

def _load() -> dict:
    rows = db.conn().execute(
        f"SELECT key, value FROM settings WHERE key IN ({','.join('?' * len(ALL_KEYS))})",
        ALL_KEYS).fetchall()
    return {r["key"]: r["value"] for r in rows}


def _put(rows: dict) -> None:
    conn = db.conn()
    for attempt in (1, 2):
        try:
            for k, v in rows.items():
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
            conn.commit()
            return
        except sqlite3.OperationalError:
            conn.rollback()
            if attempt == 2:
                raise ConfigError("数据库繁忙，保存失败，请稍后重试")
            time.sleep(0.3)


def _delete_all() -> None:
    conn = db.conn()
    conn.execute(f"DELETE FROM settings WHERE key IN ({','.join('?' * len(ALL_KEYS))})",
                 ALL_KEYS)
    conn.commit()


def is_enabled(rows: dict | None = None) -> bool:
    rows = rows if rows is not None else _load()
    return rows.get(K_ENABLED, "") == "1"


def effective() -> EffectiveConfig:
    """当前生效配置。每次调用都读库，保证"改完即生效、无需重启"。"""
    rows = _load()
    use_db = is_enabled(rows)

    if use_db:
        base_url = (rows.get(K_BASE) or "").strip()
        model = (rows.get(K_MODEL) or "").strip()
        # 数据库启用时，密钥以数据库为准：清空后就是"无密钥"，
        # 不再偷偷回落环境变量（否则用户点"清除密钥"会以为生效了，实际还在用旧的）。
        api_key = decrypt_secret(rows.get(K_KEY_ENC, ""))
        timeout = _timeout_of(rows)
        service = rows.get(K_SERVICE) or "openai"
        source = "db"
    else:
        base_url = (settings.AI_BASE_URL or "").strip()
        model = (settings.AI_MODEL or "").strip()
        api_key = settings.AI_API_KEY or ""
        timeout = settings.AI_TIMEOUT
        service = "openai"
        source = "env"

    return EffectiveConfig(
        service_type=service,
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout=max(MIN_TIMEOUT, min(int(timeout), MAX_TIMEOUT)),
        source=source,
        has_key=bool(api_key),
    )


def _timeout_of(rows: dict) -> int:
    try:
        value = int(rows.get(K_TIMEOUT) or settings.AI_TIMEOUT)
    except (TypeError, ValueError):
        value = settings.AI_TIMEOUT
    return max(MIN_TIMEOUT, min(value, MAX_TIMEOUT))


def stored_view(rows: dict | None = None) -> dict | None:
    """数据库里**已保存**的配置；从未保存过返回 None。

    为什么要和 effective() 分开：
      前端表单编辑的是"我保存过的值"，不是"此刻生效的值"。
      未启用时 effective() 会回落到 .env（如 gpt-4o-mini @ api.openai.com），
      若表单拿它回填，用户看到的就不是自己填的内容；
      更糟的是下一次保存会把这份兜底值写进数据库，把真实配置覆盖掉——
      历史上"改完一版就没了"正是这个链路。
    """
    rows = rows if rows is not None else _load()
    if not rows:
        return None
    return {
        "service_type": rows.get(K_SERVICE) or "openai",
        "base_url": (rows.get(K_BASE) or "").strip(),
        "model": (rows.get(K_MODEL) or "").strip(),
        "timeout": _timeout_of(rows),
        "enabled": is_enabled(rows),
        "has_key": bool(rows.get(K_KEY_ENC)),
    }


def public_view() -> dict:
    """给前端的配置视图：绝不含明文密钥。

    顶层字段是**当前生效值**（供"服务状态"展示）；`saved` 是**已保存值**
    （供表单编辑）。两者在未启用时会不同，前端必须按用途分别取用。
    """
    rows = _load()
    eff = effective()
    return {
        "service_type": eff.service_type,
        "base_url": eff.base_url,
        "model": eff.model,
        "timeout": eff.timeout,
        "enabled": is_enabled(rows),
        "source": eff.source,
        "has_key": eff.has_key,
        "has_db_key": bool(rows.get(K_KEY_ENC)),
        "saved": stored_view(rows),
        "key_master_ready": master_key_ready(),
        "last_test": {
            "at": rows.get(K_TEST_AT, ""),
            "kind": rows.get(K_TEST_KIND, ""),
            "ok": rows.get(K_TEST_OK, "") == "1",
            "message": rows.get(K_TEST_MSG, ""),
        },
    }


def validate_url(url: str) -> str:
    """只允许 http/https，且不得携带用户名/密码等凭据。"""
    url = (url or "").strip()
    if not url:
        raise ConfigError("API Base URL 不能为空")
    if len(url) > 300:
        raise ConfigError("API Base URL 过长（上限 300 字符）")
    lower = url.lower()
    if not (lower.startswith("http://") or lower.startswith("https://")):
        raise ConfigError("API Base URL 必须以 http:// 或 https:// 开头")
    netloc = url.split("//", 1)[1].split("/")[0]
    if "@" in netloc:
        raise ConfigError("API Base URL 不能包含用户名或密码")
    if not netloc:
        raise ConfigError("API Base URL 缺少主机名")
    return url.rstrip("/")


def save(payload: dict, user_name: str, ip: str = "-") -> dict:
    """保存配置。

    启用状态语义（重要）：
      activate 缺省 / None → **不改变**当前启用状态（只保存字段）
      activate=True        → 保存并启用
      activate=False       → 显式停用（仅用于"停用"按钮，不再被"保存"顺带触发）

    历史缺陷：早前 activate 默认 True、前端"保存"按钮却传 False，
    导致每次改完配置都被停用，页面回落显示 .env 的旧值，看起来像"配置丢了"。
    现在把"保存"和"启用/停用"彻底分开。

    api_key 语义：
      缺省 / None / "" → 保留已有密钥（避免空输入误清）
      非空字符串       → 加密后覆盖
      clear_key=True   → 删除已有密钥
    """
    service_type = (payload.get("service_type") or "openai").strip()
    if service_type not in SERVICE_TYPES:
        raise ConfigError(f"服务类型必须是 {', '.join(SERVICE_TYPES)} 之一")

    base_url = validate_url(payload.get("base_url", ""))
    model = (payload.get("model") or "").strip()
    if not model:
        raise ConfigError("模型名称不能为空")
    if len(model) > 120:
        raise ConfigError("模型名称过长（上限 120 字）")

    try:
        timeout = int(payload.get("timeout") or settings.AI_TIMEOUT)
    except (TypeError, ValueError):
        raise ConfigError("超时时间必须是整数（秒）")
    if not (MIN_TIMEOUT <= timeout <= MAX_TIMEOUT):
        raise ConfigError(f"超时时间需在 {MIN_TIMEOUT}–{MAX_TIMEOUT} 秒之间")

    rows = {
        K_SERVICE: service_type,
        K_BASE: base_url,
        K_MODEL: model,
        K_TIMEOUT: timeout,
    }

    # 只在显式传入时才动启用状态；缺省/None 保持原值不动。
    # 例外：库里还从未写过启用标记（首次配置）时默认启用，
    # 否则用户填完地址模型点"保存"，AI 仍然不可用，体验上像没保存。
    activate = payload.get("activate")
    if activate is None and K_ENABLED not in _load():
        activate = True
    changed_fields = ["service_type", "base_url", "model", "timeout"]
    if activate is not None:
        rows[K_ENABLED] = "1" if activate else "0"
        changed_fields.append("enabled=1" if activate else "enabled=0")

    api_key = payload.get("api_key")
    if payload.get("clear_key"):
        rows[K_KEY_ENC] = ""
        changed_fields.append("api_key(cleared)")
    elif isinstance(api_key, str) and api_key.strip():
        rows[K_KEY_ENC] = encrypt_secret(api_key.strip())   # 主密钥缺失会抛 ConfigError
        changed_fields.append("api_key(updated)")

    _put(rows)
    audit_log("ai-config-save",
              f"fields={','.join(changed_fields)} enabled={rows.get(K_ENABLED, 'keep')}",
              ip, user=user_name)
    return public_view()


def reset_to_env(user_name: str, ip: str = "-") -> dict:
    _delete_all()
    audit_log("ai-config-reset", "回退到环境变量", ip, user=user_name)
    return public_view()


def record_test(kind: str, ok: bool, message: str) -> None:
    _put({
        K_TEST_AT: datetime.now().isoformat(timespec="seconds"),
        K_TEST_KIND: kind,
        K_TEST_OK: "1" if ok else "0",
        K_TEST_MSG: (message or "")[:300],
    })
