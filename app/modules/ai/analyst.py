"""统一的分析调用封装（P2.6）：把已算好的结构化事实交给模型做定性解读。

职责边界（刻意做窄，避免又长出一个 Agent 引擎）：

- **不查库、不写库、不落审计**：payload 由调用方传入，本模块只负责组 prompt、
  发一次非流式请求、把结果归一成固定形状；
- **不算数字**：所有统计值都由调用方从数据库现算后放进 payload，模型只允许
  原样引用，prompt 里明确禁止"重新计算"与"编造 payload 外的新数字"；
- **绝不抛异常**：无配置 / 超时 / 非 200 / 空输出 / 解析失败一律回退规则文案，
  调用方拿到的永远是 `text` 非空的 dict；
- **不重试**：一次失败即回退。分析是"锦上添花"，在失败上重试只会把
  用户等待时间翻倍，收益为零。

返回结构固定为：

    {"text": str, "source": "model" | "rule", "model": str,
     "duration_ms": int, "error": str}

`source` 是前端标注「AI 分析」还是「规则建议（模型不可用）」的唯一依据，
调用方不得自行推断。

时间预算：单次上游请求硬超时 20 秒（`MODEL_TIMEOUT`）；比 Agent 对话短，
因为分析是页面加载/点击后的同步等待，20 秒已经是耐心上限。
"""
import json
import os
import time
import urllib.error
import urllib.request

MODEL_TIMEOUT = 20           # 单次请求硬超时（秒）
MAX_PROMPT_CHARS = 6000      # payload 序列化后的截断长度，控制 token 与耗时
MAX_OUTPUT_CHARS = 4000      # 读取上游响应体的上限，防超大响应
MAX_TEXT_CHARS = 1200        # 回给前端的分析正文上限（超出截断并标注）
UNSET_MODEL = ""

WEEKLY_HINT = (
    "请解读这一周：找出 1-2 个最关键的模式或因果，然后给出下周可直接执行的行动。"
    "界面已单独展示统计卡片，不要复述统计数字表。"
)

ADVICE_HINT = (
    "请判断这个计划应该先处理哪一条差异、具体怎么做、做完哪些指标会改善。"
    "优先考虑阻塞关系与成本，不要平均用力。"
)


# ---------- 配置 ----------

def _cfg():
    """只有显式配置过 AI 才尝试模型。

    Settings 的 `AI_BASE_URL` 默认值是公网占位地址，若把它当成"已配置"，
    无 AI 环境每次生成周报都会打外网并空等 20 秒。因此这里要求
    「数据库里显式启用」或「环境变量里显式给过 base_url / api_key」二者之一。
    """
    try:
        from app.modules.ai import config_store

        enabled = config_store.is_enabled()
        cfg = config_store.effective()
    except Exception:                                     # noqa: BLE001
        return None
    explicit = bool(os.environ.get("AI_BASE_URL") or os.environ.get("AI_API_KEY"))
    if not enabled and not explicit:
        return None
    if not (cfg.base_url and cfg.model):
        return None
    return cfg


# ---------- 提示词 ----------

WEEKLY_SYSTEM = """你是个人时间管理复盘助手。用户会给你一周的结构化统计（JSON）以及系统按规则生成的建议。

你的任务是**定性解读**，不是复述数据。

硬约束（违反即视为无效输出）：
1. 所有数字都已由系统算好，你不得重新计算、不得推算新数字、不得使用 payload 里没有的数值；
   需要引用时原样照抄 payload 中的值。
2. 不要罗列统计（界面已单独展示数字卡片），聚焦"为什么会这样"和"下周该做什么"。
3. 中文输出，严格分两段，小标题原样使用：
   「本周表现分析」——2 到 4 句，指出 1 到 2 个最关键的模式或脱节；
   「下周行动建议」——2 到 4 条，每条一句话，必须具体可执行（含对象与动作）。
4. 不要输出 Markdown 表格、不要代码块、不要项目符号以外的排版。
5. 全文不超过 500 字。"""

ADVICE_SYSTEM = """你是计划执行教练。用户会给你一个计划项目与真实进度的差异分析结果（JSON，含 gaps / evidence / progress）。

你的任务是判断处理顺序与手法。

硬约束（违反即视为无效输出）：
1. 数字全部来自 JSON，不得重新计算、不得编造 JSON 之外的数字。
2. 中文输出，严格三段，小标题原样使用：
   「先做这个」——点名 gaps 中的某一条（引用它的 title），说明为什么它优先（阻塞关系/成本/影响面）；
   「怎么做」——1 到 3 条具体动作，每条一句话；
   「预期效果」——说明处理完之后哪些指标会改善，引用 JSON 中的字段值。
3. 不超过 400 字，不要表格、不要代码块。"""


# ---------- 工具函数 ----------

def _dump(payload: dict) -> str:
    try:
        text = json.dumps(payload, ensure_ascii=False, sort_keys=False)
    except (TypeError, ValueError):
        text = str(payload)
    if len(text) > MAX_PROMPT_CHARS:
        text = text[:MAX_PROMPT_CHARS] + "…（已截断）"
    return text


def _system_prompt(kind: str) -> str:
    return ADVICE_SYSTEM if kind == "advice" else WEEKLY_SYSTEM


def _default_hint(kind: str) -> str:
    return ADVICE_HINT if kind == "advice" else WEEKLY_HINT


def _clip(text: str) -> str:
    text = (text or "").strip()
    if len(text) <= MAX_TEXT_CHARS:
        return text
    return text[:MAX_TEXT_CHARS].rstrip() + "…"


def _rule_text(kind: str, payload: dict) -> str:
    """最后一道兜底：调用方没给 fallback 时，用 payload 里的现成数字拼一句话。

    这里**不做任何计算**，只取值拼装，所以不会引入与统计口径不符的新数字。
    """
    if kind == "advice":
        gaps = payload.get("gaps") or []
        if not gaps:
            return "当前没有检测到计划差异，继续保持当前节奏即可。"
        lines = [f"共 {len(gaps)} 条差异待处理："]
        for g in gaps[:4]:
            lines.append(f"· {g.get('title') or g.get('kind')}：{g.get('detail') or ''}")
        return "\n".join(lines)
    tasks = payload.get("tasks") or {}
    focus = payload.get("focus") or {}
    return (f"本周到期 {tasks.get('due', 0)} 项、完成 {tasks.get('completed', 0)} 项、"
            f"逾期 {tasks.get('due_overdue', 0)} 项；专注 {focus.get('minutes', 0)} 分钟 / "
            f"{focus.get('sessions', 0)} 次。模型不可用，以上为规则口径的数字摘要。")


def _result(text: str, source: str, model: str, duration_ms: int, error: str) -> dict:
    return {"text": _clip(text), "source": source, "model": model,
            "duration_ms": int(duration_ms), "error": error}


def _fallback(kind: str, payload: dict, fallback: str, model: str,
              duration_ms: int, error: str) -> dict:
    text = (fallback or "").strip() or _rule_text(kind, payload)
    return _result(text, "rule", model, duration_ms, error)


def _post(cfg, messages: list[dict], timeout: float) -> str:
    """发一次非流式 chat completions，返回正文；失败抛异常由上层捕获。"""
    from app.core.config import settings
    from app.modules.ai.engine import build_request, endpoint_url

    body = {
        "model": cfg.model,
        "messages": messages,
        "stream": False,
        "temperature": 0.4,
        "max_tokens": 800,
    }
    url = endpoint_url(cfg.base_url, "/chat/completions")
    req = build_request(url, body, cfg.api_key)
    cap = max(4096, int(getattr(settings, "AI_MAX_RESPONSE_BYTES", 524288)))
    with urllib.request.urlopen(req, timeout=timeout) as resp:          # noqa: S310
        raw = resp.read(cap)
    data = json.loads(raw.decode("utf-8", "replace") or "{}")
    choices = data.get("choices") or []
    if not choices:
        raise ValueError("上游未返回 choices")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):        # 少数实现返回分段数组
        content = "".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
    content = (content or "").strip()
    if not content:
        raise ValueError("上游返回空内容")
    return content


# ---------- 对外 ----------

def analyze(kind: str, payload: dict, prompt_hint: str = "",
            fallback: str = "", timeout: float = 0, system: str = "") -> dict:
    """调用模型做定性分析；任何异常都回退。

    参数：
        kind         "weekly"（周报解读）/ "advice"（计划风险建议）；
                     也可以是调用方自己的语义标签（如 P3.0 主动陪伴的 kind），
                     此时请显式传 `system` 覆写系统提示。
        payload      已经算好的结构化事实；模型只能引用，不能重算
        prompt_hint  追加在用户消息末尾的额外要求（可为空）
        fallback     模型不可用时使用的规则文案；为空则由本模块拼一句
        timeout      本次调用的超时秒数；0 表示用 MODEL_TIMEOUT。
                     Agent 工具链路的超时（AGENT_TOOL_TIMEOUT，默认 5 秒）比本模块
                     的 20 秒短，必须由调用方显式收窄，否则工具会被上层判为
                     "执行超时"而连规则兜底都拿不到。
        system       覆写系统提示（默认按 kind 选内置提示）。
                     P3.0 主动陪伴用它把"一句话、≤80 字、不许编造"的硬约束塞进来，
                     **复用同一个客户端**，不新建第二套上游调用。

    返回：{"text", "source", "model", "duration_ms", "error"}
    """
    payload = payload or {}
    started = time.monotonic()
    budget = float(timeout) if timeout and timeout > 0 else float(MODEL_TIMEOUT)

    def elapsed() -> int:
        return int((time.monotonic() - started) * 1000)

    cfg = _cfg()
    if cfg is None:
        return _fallback(kind, payload, fallback, UNSET_MODEL, 0,
                         "未配置可用的模型服务，已回退规则文案")

    messages = [
        {"role": "system", "content": system or _system_prompt(kind)},
        {"role": "user", "content": "结构化事实（JSON）：\n" + _dump(payload)
                                    + "\n\n" + (prompt_hint or _default_hint(kind))},
    ]
    try:
        text = _post(cfg, messages, budget)
    except urllib.error.HTTPError as exc:
        return _fallback(kind, payload, fallback, cfg.model, elapsed(),
                         f"上游返回 HTTP {exc.code}，已回退规则文案")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = "超时" if "timed out" in str(exc).lower() else "网络错误"
        return _fallback(kind, payload, fallback, cfg.model, elapsed(),
                         f"上游{reason}，已回退规则文案")
    except Exception as exc:                              # noqa: BLE001
        return _fallback(kind, payload, fallback, cfg.model, elapsed(),
                         f"模型输出不可用（{type(exc).__name__}），已回退规则文案")

    if not text.strip():                                  # 理论上 _post 已拦，双保险
        return _fallback(kind, payload, fallback, cfg.model, elapsed(),
                         "模型返回空内容，已回退规则文案")
    return _result(text, "model", cfg.model, elapsed(), "")
