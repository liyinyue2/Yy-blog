"""把"已经算好的事实"写成一句中文；模型不可用时回退到同样引用真实数字的规则文案。

三条纪律（与 `ai.analyst` 的分工）：

1. **不算数字**：payload 里的每个数字都由 service 层从数据库现算，本模块只做
   文字装配，绝不 `sum()` / `count()` / `len()` 出新的统计值；
2. **不写库、不重试**：一次调用内完成"模型 or 规则"的取舍，调用方拿到的永远是
   `text` 非空的 dict —— 所以事件一定能落到 `ready`，HTTP 一定是 200；
3. **不新建模型客户端**：真正打上游的仍然是 `ai.analyst.analyze()`，这里只
   覆写系统提示（`system=` 参数）与超时预算（8s，气泡比页面更没耐心）。
"""
import re

from app.modules.ai import analyst
from app.modules.assistant import settings_store

TIMEOUT = 8          # 气泡的耐心上限，比 analyst 默认的 20s 更短
MAX_CHARS = 80       # 系统提示与兜底裁剪的硬上限：一行气泡只放得下这么多

SYSTEM = """你是一个安静、靠谱的个人助理，只在"真的有事"时说一句话。
你收到的 JSON 是系统**已经算好**的事实，你唯一的任务是把它写成一句自然的中文。

硬约束（违反即视为无效输出）：
1. 只能引用 JSON 里出现过的数字，不得重新计算、不得推算、不得使用 JSON 之外的任何数值；
2. 不得编造用户的行为、情绪、喜好或完成情况；信息不足就直接说"我还不确定"；
3. 中文，不超过 80 字，只用一句话或两句短句；
4. 不要 Markdown、不要项目符号、不要小标题、不要引号包裹整句；
5. 不要提出 JSON 里没有依据的建议，不要承诺你做不到的事；
6. 不要出现"主人""亲爱的"等称呼，直接说事。"""

STYLE_HINT = {
    "concise": "语气简洁克制，像同事递来一句话。",
    "friendly": "语气温和，可以带一点关心，但不要肉麻。",
    "playful": "语气轻松一点，可以有一个很轻的俏皮词，但必须把事说清楚。",
}

FACT_HINT = "把上面的 JSON 写成一句给我看的中文，只用一个最重要的数字或事实。"

# 按 kind 收紧提示：greeting / daily_brief 的口径是"**先说未完成待办总数**"。
# 为什么不能共用那句"只用一个最重要的数字"：模型会自己挑一个更"戏剧化"的数字
# （实测挑了 overdue=1），于是气泡说「有 1 项已逾期」，而待办其实是 14 项 ——
# 用户第一眼就对不上账。规则兜底路径反而是对的，所以提示词必须把口径写死。
KIND_HINT = {
    "greeting": (
        "这句话的主句必须是「未完成待办总数」（payload.open_todos 那个数字），"
        "写清「还有 N 项待办」；只有在 N 之外确实还有到期或逾期时，才能再补半句。"
        "绝对不要用其它数字（逾期数、项目数）当主句。"
    ),
    "daily_brief": (
        "先说「未完成待办总数」（payload.open_todos），再说今天到期数（payload.due_today）；"
        "若 payload.top_alert 非空，最后可以补一句风险。不要把逾期数或其它数字当主句。"
    ),
}

# 这些 kind 的文案必须出现 payload.open_todos 这个数字，否则回退规则文案
ANCHOR_FIELD = {"greeting": "open_todos", "daily_brief": "open_todos"}


# ---------- 规则兜底：每一条都必须引用真实数字 ----------

def rule_text(kind: str, payload: dict) -> str:
    """规则文案。**只取值拼装，不做任何计算**，所以不会引入与统计口径不符的数字。"""
    p = payload or {}

    def n(key: str, default=0):
        value = p.get(key, default)
        return value if value not in (None, "") else default

    if kind == "greeting":
        return f"我在。今天有 {n('due_today')} 项到期，{n('open_todos')} 项待办还没动。"

    if kind == "daily_brief":
        top = p.get("top_alert") or ""
        if top:
            return f"今天 {n('due_today')} 项到期，{n('open_todos')} 项待办未完成；最近的风险是「{top}」。"
        return f"今天 {n('due_today')} 项到期，还有 {n('open_todos')} 项待办没完成。"

    if kind == "todo_insight":
        return (f"还有 {n('open_todos')} 项待办，其中 {n('due_today')} 项今天到期、"
                f"{n('overdue')} 项已经逾期。")

    if kind == "project_insight":
        # 列表页的"项目概览"payload（没有 project_id）：用计数说话，不假装是某个项目
        if "project_count" in p:
            head = (f"你有 {n('project_count')} 个带阶段计划的项目，"
                    f"其中 {n('active_count')} 个在进行中")
            if p.get("top_risk"):
                return f"{head}；{n('risk_count')} 条风险待处理，最紧要的是「{p['top_risk']}」。"
            return f"{head}，当前没有未处理的风险。"
        return (f"「{p.get('name') or '这个项目'}」完成 {n('done')}/{n('total')} 项"
                f"（{n('rate')}%），{n('overdue')} 项逾期。")

    if kind == "note_insight":
        latest = p.get("latest_title") or ""
        if latest:
            return f"知识库有 {n('notes')} 篇笔记，最近更新的是「{latest}」。"
        return f"知识库现在有 {n('notes')} 篇笔记。"

    if kind == "focus_insight":
        return f"最近 {n('days')} 天专注 {n('minutes')} 分钟，共 {n('sessions')} 次。"

    if kind == "chat_injected":
        model = p.get("model") or ""
        if model:
            return f"当前用的是 {model}，上次自测{'通过' if p.get('last_ok') else '还没通过'}。"
        return "当前还没有可用的模型配置，我可以先用规则给你结论。"

    if kind == "task_done":
        return (f"「{p.get('content') or '这项任务'}」完成了，"
                f"今天已经完成 {n('done_today')} 项。")

    if kind == "project_risk":
        title = p.get("title") or ""
        if title:
            return f"「{p.get('project') or '项目'}」出现 {n('gap_count')} 条风险：{title}。"
        return f"「{p.get('project') or '项目'}」出现 {n('gap_count')} 条风险需要看一下。"

    if kind == "weekly_ready":
        return (f"{p.get('week_start') or '本周'}的周报生成了：到期 {n('due')} 项完成 "
                f"{n('due_done')} 项，专注 {n('focus_minutes')} 分钟。")

    if kind == "focus_done":
        return f"{n('minutes')} 分钟专注结束了，今天累计 {n('today_minutes')} 分钟。"

    if kind == "task_due_soon":
        days = p.get("min_days", p.get("days"))
        when = f"{int(days)} 天内到期" if days is not None else "快到期了"
        head = f"有 {n('count')} 项任务{when}"
        content = p.get("content") or ""
        return f"{head}，最近的一项是「{content}」。" if content else f"{head}。"

    if kind == "task_overdue":
        return f"有 {n('count')} 项任务已经逾期，最久的 {n('max_days')} 天。"

    return f"我这儿有一条新消息：{p.get('summary') or '暂时没有更多细节'}。"


# ---------- 文本清洗 ----------

_MD = re.compile(r"[*_`#>]+")
_BULLET = re.compile(r"^\s*(?:[-·•]|\d+[.)])\s*")


def clean(text: str, fallback: str = "") -> str:
    """压成一行、去 Markdown 痕迹、裁到 80 字。空文本回退 fallback。"""
    raw = (text or "").strip()
    if not raw:
        return fallback
    lines = [ln.strip() for ln in raw.replace("\r", "").split("\n") if ln.strip()]
    if not lines:
        return fallback
    body = " ".join(_BULLET.sub("", ln) for ln in lines)
    body = _MD.sub("", body)
    body = re.sub(r"\s{2,}", " ", body).strip()
    if not body:
        return fallback
    if len(body) > MAX_CHARS:
        body = body[:MAX_CHARS - 1].rstrip("，。；、,; ") + "…"
    return body


# ---------- 对外 ----------

def compose(kind: str, payload: dict, user_id: int = 0) -> dict:
    """生成一条主动消息的文字；**任何异常都回退**，返回结构固定。

    返回：{"text", "source", "model", "trace", "model_calls", "duration_ms"}
    `model_calls` 是这次真正消耗的模型调用次数（恒 ≤1）：
    - 没有可用模型（analyst 直接回退、error 含"未配置"）→ 0
    - 调了但失败/超时（error 是别的）→ 1（钱已经花了，必须计入额度）
    - 成功 → 1

    另有一条**口径校验**（`ANCHOR_FIELD`）：`greeting` / `daily_brief` 的文案必须
    出现 `payload.open_todos`。模型没照做就整句退回规则文案 —— 气泡说「有 1 项已
    逾期」而待办其实是 14 项，比不说更糟。此时 `model_calls` 仍记 1（确实调过）。
    """
    facts = payload or {}
    fallback = rule_text(kind, facts)
    style = settings_store.hint_style(user_id)
    hint = STYLE_HINT.get(style, STYLE_HINT["concise"]) + KIND_HINT.get(kind, FACT_HINT)
    try:
        result = analyst.analyze(kind, facts, prompt_hint=hint, fallback=fallback,
                                 timeout=TIMEOUT, system=SYSTEM)
    except Exception as exc:                            # noqa: BLE001
        # analyst 承诺不抛异常；这里再加一层，主动消息永远不能把业务打挂
        return {"text": clean(fallback, fallback), "source": "rule", "model": "",
                "trace": f"compose 异常（{type(exc).__name__}）", "model_calls": 0,
                "duration_ms": 0}

    source = result.get("source") or "rule"
    error = result.get("error") or ""
    text = clean(result.get("text") or "", fallback)
    if source == "model" and len(text) <= 1:
        # 模型只回了空白/标点，等同于没生成
        source, text = "rule", clean(fallback, fallback)

    anchor = ANCHOR_FIELD.get(kind)
    if source == "model" and anchor:
        want = str(int(facts.get(anchor) or 0))
        if want not in text:
            text = clean(fallback, fallback)
            source = "rule"
            error = (error + " 模型输出未包含未完成待办总数，已回退规则文案").strip()

    calls = 0 if (source == "rule" and "未配置" in error) else 1
    return {"text": text, "source": source, "model": result.get("model") or "",
            "trace": error, "model_calls": calls,
            "duration_ms": int(result.get("duration_ms") or 0)}
