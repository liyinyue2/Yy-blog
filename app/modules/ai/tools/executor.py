"""工具执行器：校验 → 执行（带超时）→ 结果裁剪 → 审计。

三条纪律：
1. 工具名必须精确命中 Registry（白名单），未注册一律拒绝；
2. 参数用工具自带的 Pydantic 模型校验，错误以结构化信息回给模型自我修正；
3. 异常不抛给模型：统一归一到 {ok:false, error:"人话"}，原始堆栈只进日志。
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from pydantic import ValidationError

from app.core.audit import audit_log
from app.core.config import settings
from app.modules.ai.tools.paging import PAGE_LIMIT_MAX, envelope
from app.modules.ai.tools.registry import registry

MAX_RESULT_CHARS = 3000      # 单次工具结果上限，防上下文膨胀（约 20 条标准待办）
MAX_LIST_ITEMS = PAGE_LIMIT_MAX  # 列表兜底上限，与工具 limit 上限一致（不再压到 10）

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="aitool")


def _list_refs(node, out=None):
    """收集 payload 里所有非空列表的位置（父容器 + key），用于结构化缩量。"""
    out = [] if out is None else out
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, list) and v:
                out.append((node, k, len(v)))
            elif isinstance(v, (dict, list)):
                _list_refs(v, out)
    elif isinstance(node, list):
        for v in node:
            if isinstance(v, (dict, list)):
                _list_refs(v, out)
    return out


def _shrink_json(payload) -> tuple[str, bool] | None:
    """按"砍最长列表"的方式把 JSON 压进预算，始终保持合法 JSON。

    硬截断会产生半个 JSON 或半个中文字符，模型拿到就无法解析；
    这里保证：要么返回合法且完整的结构，要么交给调用方兜底。
    """
    text = json.dumps(payload, ensure_ascii=False)
    if len(text) <= MAX_RESULT_CHARS:
        return text, False
    work = json.loads(text)
    notes: list[str] = []
    while len(json.dumps(work, ensure_ascii=False)) > MAX_RESULT_CHARS:
        refs = _list_refs(work)
        if not refs:
            return None
        refs.sort(key=lambda r: r[2], reverse=True)
        parent, key, n = refs[0]
        keep = max(1, n // 2)
        parent[key] = parent[key][:keep]
        notes.append(f"{key} 仅保留前 {keep}/{n} 条")
        if isinstance(work, dict):
            work["truncated"] = True
    if isinstance(work, dict):
        work["note"] = ("结果较长已精简：" + "；".join(notes[:4]) +
                        "。需要完整明细请用更精确的查询条件或分页工具。")
    text = json.dumps(work, ensure_ascii=False)
    if len(text) > MAX_RESULT_CHARS:      # 说明 note 本身过长，回退到无 note
        work.pop("note", None)
        text = json.dumps(work, ensure_ascii=False)
    return text, True


def _fit(payload) -> tuple[str, bool]:
    """结果裁剪：列表类按"整条"回收，绝不产生计数矛盾。返回 (文本, 是否截断)。

    两类结果区别对待：
    - 带 items 的分页结果：逐条回退，并同步 returned / has_more / next_offset，
      保证 returned 恒等于 len(items)，且下一分页信息始终可用；
    - 其他结构（如计划详情）：按"砍最长列表"缩量，输出始终是合法 JSON。
    """
    if not (isinstance(payload, dict) and isinstance(payload.get("items"), list)):
        shrunk = _shrink_json(payload)
        if shrunk is not None:
            return shrunk
        text = json.dumps(payload, ensure_ascii=False)
        return text[:MAX_RESULT_CHARS], True

    items = payload["items"]
    total = payload.get("total")
    offset = payload.get("offset") or 0
    limit = payload.get("limit") or len(items) or 1
    keep = min(len(items), MAX_LIST_ITEMS)

    while True:
        base = envelope(items[:keep], total if total is not None else len(items),
                        limit, offset)
        # 保留工具自带的附加字段（hint / today_completed / returned_minutes 等），
        # 但分页字段一律以重算结果为准。
        page = {**payload, **base}
        if keep < len(items):
            page["note"] = (f"结果较长，本次返回 {len(items[:keep])} 条（共 {page['total']} 条）；"
                            f"用 offset={page['next_offset']} 继续查询")
        text = json.dumps(page, ensure_ascii=False)
        if len(text) <= MAX_RESULT_CHARS or keep == 0:
            return text, keep < len(items)
        keep -= 1


def execute_tool(tool_name: str, raw_args: dict | None, user: dict, ip: str = "-") -> dict:
    """执行一个工具。返回 {ok, result, truncated, duration_ms}；result 为字符串（喂给模型）。"""
    spec = registry.get(tool_name)
    if spec is None:
        return {"ok": False, "result": json.dumps(
            {"error": f"工具未注册：{tool_name}"}, ensure_ascii=False),
            "truncated": False, "duration_ms": 0}

    try:
        args = spec.args_model.model_validate(raw_args or {})
    except ValidationError as exc:
        detail = [{"field": ".".join(str(x) for x in e["loc"]), "msg": e["msg"]}
                  for e in exc.errors()][:5]
        return {"ok": False, "result": json.dumps(
            {"error": "参数校验失败，请修正后重试", "detail": detail}, ensure_ascii=False),
            "truncated": False, "duration_ms": 0}

    started = time.monotonic()
    ok = True
    try:
        data = _pool.submit(spec.handler, args).result(timeout=settings.AGENT_TOOL_TIMEOUT)
    except FutureTimeout:
        ok, data = False, {"error": f"执行超时（超过 {settings.AGENT_TOOL_TIMEOUT} 秒）"}
    except ValueError as exc:                                  # 业务校验错误：人话直传
        ok, data = False, {"error": str(exc)}
    except Exception as exc:                                   # noqa: BLE001 统一兜底
        ok, data = False, {"error": f"执行失败：{type(exc).__name__}"}
    duration_ms = int((time.monotonic() - started) * 1000)

    text, truncated = _fit(data)
    audit_log("ai-tool", f"{tool_name} ok={ok} {duration_ms}ms", ip, user=user.get("username", "-"))
    return {"ok": ok, "result": text, "truncated": truncated, "duration_ms": duration_ms}
