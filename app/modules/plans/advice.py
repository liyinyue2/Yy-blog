"""计划风险建议（P2.6）：把 `analysis.analyze_gaps` 的结构化差异交给模型给处理建议。

为什么单独一个模块而不是塞进 router：
`POST/GET /{project_id}/advice` 与 Agent 工具 `get_plan_risks(include_advice=true)`
需要**同一份**建议与**同一个**缓存，两处各写一遍必然漂移；`analysis.py`
属于只读判定层（改动风险高且被 adjust/alerts 复用），不适合再加网络调用。
因此新建本模块，只做"取差异 → 组 prompt → 缓存"。

缓存策略（成本控制的唯一手段）：
- 键：`project_id`；值：`(数据指纹, 过期时间戳, 结果)`
- 指纹 = sha1(排序后的 `gap.kind:gap.level` 列表 + progress 五个数字 +
  逾期任务 ID 列表 + expected_rate + lag_points)
- TTL 600 秒：数据没变时 10 分钟内重复进入页面/重复问 Agent 都复用同一次调用；
  数据一变指纹就不匹配，立刻重算，不存在"改了任务还看到旧建议"。
- 指纹刻意只用**判定结果与关键计数**，不用整份 gaps（其中 `detail` 文案或
  任务标题微调不该触发一次付费调用）。

模型不可用时 `advice` 回退为把各 gap 的 `detail` 拼起来的规则文本，
`source="rule"`，HTTP 仍为 200——计划页在没有 AI 的环境下必须能正常用。
"""
import hashlib
import json
import time
from datetime import datetime

from app.core.config import settings
from app.modules.ai import analyst
from app.modules.plans import analysis

CACHE_TTL = 600             # 建议缓存有效期（秒）
GAP_KEEP = 10               # 送去模型的最多差异条数，控制 prompt 长度
TASK_ID_KEEP = 8
TOOL_TEXT_CAP = 600         # 工具结果里建议文本的截断长度（token 预算）

# project_id -> (fingerprint, expire_at, result)
_CACHE: dict[int, tuple[str, float, dict]] = {}


# ---------- 指纹与依据 ----------

def overdue_ids(data: dict) -> list[int]:
    """逾期任务 ID（取自 task_overdue 的 evidence，而非任务标题）。"""
    ids: list[int] = []
    for gap in data.get("gaps") or []:
        if gap.get("kind") != "task_overdue":
            continue
        for tid in (gap.get("evidence") or {}).get("task_ids") or []:
            try:
                ids.append(int(tid))
            except (TypeError, ValueError):
                continue
    return sorted(set(ids))


def fingerprint(data: dict) -> str:
    """数据指纹：判定结果 + 关键计数的稳定摘要。

    不含 `detail` / `title`（文案微调不该触发模型调用），也不含 `today`
    （日期推进本身不改变差异内容，改了差异自然会改 kind/level/计数）。
    """
    prog = data.get("progress") or {}
    return hashlib.sha1(json.dumps({
        "gaps": sorted(f"{g.get('kind')}:{g.get('level')}" for g in data.get("gaps") or []),
        "progress": [prog.get("total"), prog.get("done"), prog.get("todo"),
                     prog.get("overdue"), prog.get("rate")],
        "expected_rate": data.get("expected_rate"),
        "lag_points": data.get("lag_points"),
        "overdue_task_ids": overdue_ids(data),
    }, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def based_on(data: dict) -> list[dict]:
    """这条建议建立在哪些字段上——前端可逐项展示，便于用户质疑与复核。"""
    prog = data.get("progress") or {}
    gaps = data.get("gaps") or []
    levels = {"high": 0, "medium": 0, "info": 0}
    for g in gaps:
        levels[g.get("level", "info")] = levels.get(g.get("level", "info"), 0) + 1
    return [
        {"field": "project_id", "value": data.get("project_id")},
        {"field": "project_name", "value": data.get("name") or ""},
        {"field": "progress.total", "value": prog.get("total", 0)},
        {"field": "progress.done", "value": prog.get("done", 0)},
        {"field": "progress.todo", "value": prog.get("todo", 0)},
        {"field": "progress.overdue", "value": prog.get("overdue", 0)},
        {"field": "progress.rate", "value": prog.get("rate", 0)},
        {"field": "expected_rate", "value": data.get("expected_rate")},
        {"field": "lag_points", "value": data.get("lag_points", 0)},
        {"field": "plan.total_days", "value": (data.get("plan") or {}).get("total_days", 0)},
        {"field": "gap_count", "value": len(gaps)},
        {"field": "gaps.kind", "value": [g.get("kind") for g in gaps]},
        {"field": "gaps.levels", "value": levels},
        {"field": "overdue_task_ids", "value": overdue_ids(data)},
    ]


# ---------- 提示词素材 ----------

def model_payload(data: dict) -> dict:
    """给模型的事实子集：差异 + 进度，不带逐条任务标题（省 token 也少干扰）。"""
    gaps = []
    for g in (data.get("gaps") or [])[:GAP_KEEP]:
        ev = dict(g.get("evidence") or {})
        if isinstance(ev.get("task_ids"), list):
            ev["task_ids"] = ev["task_ids"][:TASK_ID_KEEP]
        gaps.append({"kind": g.get("kind"), "level": g.get("level"),
                     "title": g.get("title"), "detail": g.get("detail"),
                     "evidence": ev})
    return {
        "project": data.get("name") or "",
        "today": data.get("today") or "",
        "plan": data.get("plan") or {},
        "progress": data.get("progress") or {},
        "expected_rate": data.get("expected_rate"),
        "lag_points": data.get("lag_points"),
        "gaps": gaps,
        "summary": data.get("summary") or {},
    }


def rule_advice(data: dict) -> str:
    """模型不可用时的规则建议：逐条引用 gap.detail，不做任何新推断。"""
    gaps = data.get("gaps") or []
    if not gaps:
        return (f"计划「{data.get('name') or ''}」当前没有检测到差异，"
                f"完成率 {(data.get('progress') or {}).get('rate', 0)}%，保持当前节奏即可。")
    lines = [f"计划「{data.get('name') or ''}」共有 {len(gaps)} 条差异，按风险从高到低："]
    for g in gaps[:5]:
        lines.append(f"· [{g.get('level')}] {g.get('title')}：{g.get('detail')}")
    return "\n".join(lines)


# ---------- 对外 ----------

def clear(project_id: int = 0) -> None:
    """清缓存（project_id=0 清全部）。测试与"手动重算"用。"""
    if project_id:
        _CACHE.pop(int(project_id), None)
    else:
        _CACHE.clear()


def build(project_id: int, use_cache: bool = True, timeout: float = 0) -> dict | None:
    """生成（或复用）某项目的 AI 建议；项目无分阶段计划时返回 None。

    `timeout` 透传给 `analyst.analyze`：Agent 工具链路必须收窄到工具自身的超时以内，
    HTTP 入口则不传（用 20 秒默认值）。
    """
    data = analysis.analyze_gaps(project_id)
    if data is None:
        return None

    fp = fingerprint(data)
    now = time.time()
    if use_cache:
        hit = _CACHE.get(int(project_id))
        if hit and hit[0] == fp and hit[1] > now:
            out = dict(hit[2])
            out["cached"] = True
            return out

    result = analyst.analyze("advice", model_payload(data), fallback=rule_advice(data),
                             timeout=timeout)
    out = {
        "project_id": data.get("project_id"),
        "project_name": data.get("name") or "",
        "advice": result["text"],
        "source": result["source"],
        "model": result["model"],
        "duration_ms": result["duration_ms"],
        "error": result["error"],
        "cached": False,
        "based_on": based_on(data),
        "gap_count": len(data.get("gaps") or []),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    # 只缓存模型成功的结果。规则回退不缓存：否则一次偶发超时会把"规则建议"
    # 在 TTL 内固化给所有入口（前端、Agent），用户重试也拿不到模型输出。
    if result["source"] == "model":
        stored = {k: v for k, v in out.items() if k != "cached"}
        _CACHE[int(project_id)] = (fp, now + CACHE_TTL, stored)
    return out


def tool_brief(project_id: int) -> dict:
    """工具视角的短版：只要结论与来源，正文截断到 TOOL_TEXT_CAP。

    超时预算 = AGENT_TOOL_TIMEOUT − 1 秒：工具执行本身有 5 秒硬超时，
    若这里仍然等 20 秒，上层会先判"执行超时"，连规则文案都回不去。
    """
    budget = max(2.0, float(getattr(settings, "AGENT_TOOL_TIMEOUT", 5)) - 1.0)
    out = build(project_id, timeout=budget)
    if out is None:
        return {}
    text = out["advice"]
    if len(text) > TOOL_TEXT_CAP:
        text = text[:TOOL_TEXT_CAP].rstrip() + "…"
    return {"text": text, "source": out["source"], "cached": out["cached"],
            "gap_count": out["gap_count"]}
