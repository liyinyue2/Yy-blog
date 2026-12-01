"""模型服务探测：连接 / 对话 / Function Calling 三项独立验证。

设计原则：
1. 每一项都**真的发请求**并校验业务语义，不把 HTTP 200 当成功；
2. 错误按 配置 / 网络 / 鉴权 / 上游 / 模型不存在 分类，便于前端给出可操作提示；
3. 读取响应体有硬上限（AI_MAX_RESPONSE_BYTES），防止异常服务灌爆内存；
4. 任何返回消息都不含 API Key（只可能包含 host）。
"""
import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from app.core.config import settings
from app.modules.ai.config_store import EffectiveConfig
from app.modules.ai.engine import endpoint_url

PROBE_TOOL = {
    "type": "function",
    "function": {
        "name": "probe_echo",
        "description": "连通性测试专用工具，仅回显输入，不产生任何副作用。",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "要回显的文本"},
            },
            "required": ["text"],
        },
    },
}


@dataclass
class ProbeResult:
    ok: bool
    kind: str                       # ok|config|network|auth|upstream|model
    message: str
    latency_ms: int = 0
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"ok": self.ok, "kind": self.kind, "message": self.message,
                "latency_ms": self.latency_ms, "detail": self.detail}


def _host(cfg: EffectiveConfig) -> str:
    return cfg.base_url.split("//")[-1].split("/")[0] if cfg.base_url else "(未配置)"


def _open(req: urllib.request.Request, timeout: int) -> bytes:
    """发请求并限制读取大小。"""
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(settings.AI_MAX_RESPONSE_BYTES)


def _post_json(path: str, cfg: EffectiveConfig, body: dict, timeout: int) -> bytes:
    url = endpoint_url(cfg.base_url, path)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    if cfg.api_key:
        req.add_header("Authorization", f"Bearer {cfg.api_key}")
    return _open(req, timeout)


def _classify(exc: Exception) -> ProbeResult:
    """把各种异常翻译成可操作的人话，绝不回显密钥。"""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = exc.read(settings.AI_MAX_RESPONSE_BYTES).decode("utf-8", "replace")
        except Exception:                                    # noqa: BLE001
            body = ""
        snippet = body[:200]
        if exc.code in (401, 403):
            return ProbeResult(False, "auth", f"鉴权失败（HTTP {exc.code}）：API Key 无效或无权限", detail={"body": snippet})
        if exc.code == 404:
            return ProbeResult(False, "model", f"接口或模型不存在（HTTP 404）：请检查 Base URL 是否包含正确的 /v1 前缀，或模型名是否正确", detail={"body": snippet})
        if exc.code == 400 and "model" in body.lower():
            return ProbeResult(False, "model", "模型名称不被服务端接受（HTTP 400）", detail={"body": snippet})
        return ProbeResult(False, "upstream", f"服务端返回错误（HTTP {exc.code}）", detail={"body": snippet})
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", "")
        if isinstance(reason, socket.timeout):
            return ProbeResult(False, "network", "连接超时：服务地址不可达或响应过慢")
        return ProbeResult(False, "network", f"无法连接服务：{reason}")
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return ProbeResult(False, "network", "请求超时：服务未在设定时间内响应")
    if isinstance(exc, json.JSONDecodeError):
        return ProbeResult(False, "upstream", "返回内容不是合法 JSON：地址可能指向了非模型接口")
    return ProbeResult(False, "upstream", f"请求异常：{type(exc).__name__}")


def test_connection(cfg: EffectiveConfig) -> ProbeResult:
    """GET /models：验证可达性并取回模型列表。"""
    if not cfg.base_url:
        return ProbeResult(False, "config", "未配置 API Base URL")
    started = time.monotonic()
    try:
        raw = _open(urllib.request.Request(
            endpoint_url(cfg.base_url, "/models")), cfg.timeout)
    except Exception as exc:                                 # noqa: BLE001
        res = _classify(exc)
        res.latency_ms = int((time.monotonic() - started) * 1000)
        return res

    latency = int((time.monotonic() - started) * 1000)
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return ProbeResult(False, "upstream", "模型列表不是合法 JSON：地址可能不是 OpenAI 兼容接口",
                           latency, {"preview": raw[:160].decode("utf-8", "replace")})

    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return ProbeResult(False, "upstream", "响应里没有模型列表字段（data）", latency, {})

    models = []
    for it in items[:200]:
        if isinstance(it, dict):
            mid = it.get("id") or it.get("model")
            if mid:
                models.append(str(mid))
        elif isinstance(it, str):
            models.append(it)
    return ProbeResult(True, "ok", f"连接成功，发现 {len(models)} 个模型", latency,
                       {"models": models})


def test_chat(cfg: EffectiveConfig) -> ProbeResult:
    """POST /chat/completions：普通对话是否能正常返回内容。"""
    if not cfg.base_url:
        return ProbeResult(False, "config", "未配置 API Base URL")
    if not cfg.model:
        return ProbeResult(False, "config", "未配置模型名称")
    started = time.monotonic()
    body = {
        "model": cfg.model,
        "messages": [{"role": "user", "content": "只回复两个字：你好"}],
        "stream": False,
        "max_tokens": 32,
    }
    try:
        raw = _post_json("/chat/completions", cfg, body, cfg.timeout)
    except Exception as exc:                                 # noqa: BLE001
        res = _classify(exc)
        res.latency_ms = int((time.monotonic() - started) * 1000)
        return res

    latency = int((time.monotonic() - started) * 1000)
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
        msg = data["choices"][0]["message"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        return ProbeResult(False, "upstream", "响应结构不符合 /chat/completions 规范",
                           latency, {"preview": raw[:200].decode("utf-8", "replace")})

    content = (msg.get("content") or "").strip()
    finish = data["choices"][0].get("finish_reason", "")
    if not content:
        return ProbeResult(False, "upstream", "模型返回了空内容（可能是权限或模型异常）",
                           latency, {"finish_reason": finish})
    return ProbeResult(True, "ok", f"对话成功（{latency} ms）", latency,
                       {"reply": content[:80], "finish_reason": finish})


def test_tool_calling(cfg: EffectiveConfig) -> ProbeResult:
    """强制工具调用，验证模型是否真的返回可解析的 tool_calls。"""
    if not cfg.base_url:
        return ProbeResult(False, "config", "未配置 API Base URL")
    if not cfg.model:
        return ProbeResult(False, "config", "未配置模型名称")
    started = time.monotonic()
    body = {
        "model": cfg.model,
        "messages": [{"role": "user", "content": "请调用 probe_echo 工具，把 hello 回显出来。"}],
        "stream": False,
        "max_tokens": 128,
        "tools": [PROBE_TOOL],
        "tool_choice": {"type": "function", "function": {"name": "probe_echo"}},
    }
    try:
        raw = _post_json("/chat/completions", cfg, body, cfg.timeout)
    except Exception as exc:                                 # noqa: BLE001
        res = _classify(exc)
        res.latency_ms = int((time.monotonic() - started) * 1000)
        return res

    latency = int((time.monotonic() - started) * 1000)
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
        choice = data["choices"][0]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        return ProbeResult(False, "upstream", "响应结构不符合 /chat/completions 规范",
                           latency, {"preview": raw[:200].decode("utf-8", "replace")})

    finish = choice.get("finish_reason", "")
    calls = (choice.get("message") or {}).get("tool_calls") or []
    if not calls:
        return ProbeResult(
            False, "upstream",
            f"模型未返回 tool_calls（finish_reason={finish or '空'}）：该模型可能不支持工具调用",
            latency, {"finish_reason": finish})

    call = calls[0]
    name = (call.get("function") or {}).get("name") or ""
    raw_args = (call.get("function") or {}).get("arguments") or ""
    if name != "probe_echo":
        return ProbeResult(False, "upstream", f"工具名不符：期望 probe_echo，实际 {name or '(空)'}",
                           latency, {"finish_reason": finish, "tool": name})
    try:
        parsed = json.loads(raw_args) if raw_args.strip() else {}
    except json.JSONDecodeError:
        return ProbeResult(False, "upstream", "工具参数不是合法 JSON，无法解析",
                           latency, {"finish_reason": finish, "arguments": raw_args[:120]})
    if not isinstance(parsed, dict):
        return ProbeResult(False, "upstream", "工具参数不是 JSON 对象", latency,
                           {"finish_reason": finish, "arguments": raw_args[:120]})
    # probe_echo 的必填字段是 text：缺字段说明模型没按 schema 生成参数
    if "text" not in parsed:
        return ProbeResult(False, "upstream", "工具参数缺少必需字段 text", latency,
                           {"finish_reason": finish, "arguments": parsed})

    flags = []
    if finish != "tool_calls":
        # 少数实现会在带 tool_calls 时仍返回 stop，不判失败但如实标记，避免"看起来正常"
        flags.append("finish_reason_mismatch")
    return ProbeResult(True, "ok",
                       f"Function Calling 正常（finish_reason={finish}）", latency,
                       {"finish_reason": finish, "tool": name, "arguments": parsed,
                        "flags": flags})
