"""Agent 引擎：模型 → 工具 → 模型 的循环，及 SSE 事件编排。

协议向后兼容：
- 文本增量仍是 {"delta": "..."}（旧前端无需改动即可工作）；
- 新增三类事件：{"type":"tool_call"} / {"type":"tool_result"} / {"type":"notice"}，
  旧前端因只判断 evt.delta 会静默忽略，不会报错。

上游兼容性要点：
- tool_calls 在流式响应中按 index 分片下发，arguments 是字符串片段必须累加；
- 名称多数 provider 只给一次，少数分片下发，此处用"已存在则不重复追加"的策略合并；
- finish_reason 不参与决策，以"本轮是否收到 tool_calls"为准，兼容性最好。
"""
import json
import urllib.error
import urllib.request

from pydantic import ValidationError

from app.core.config import settings
from app.modules.ai import actions as action_store
from app.modules.ai import config_store
from app.modules.ai.guard import ToolDenied, require_tool_access
from app.modules.ai.tools import registry
from app.modules.ai.tools.executor import execute_tool

UPSTREAM_TIMEOUT = 120   # 兼容旧引用；实际超时取自当前生效配置（cfg.timeout）


def sse(payload: dict) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def _accumulate(existing: str, piece: str) -> str:
    """拼接流式片段，兼容三种上游风格。

    - 增量式：`list_` + `todos` → `list_todos`
    - 累计式重发：`list_` + `list_todos` → `list_todos`（不能拼成 list_list_todos）
    - 重复发送：`list_todos` + `list_todos` → `list_todos`
    """
    if not piece:
        return existing
    if not existing:
        return piece
    if piece == existing or existing.endswith(piece):
        return existing
    if piece.startswith(existing):          # 累计式：以新值整体覆盖
        return piece
    if existing.startswith(piece):          # 收到的更短，保留已有
        return existing
    return existing + piece


def _merge_call(calls: dict, tc: dict) -> None:
    idx = tc.get("index", 0)
    slot = calls.setdefault(idx, {"id": "", "type": "function",
                                  "function": {"name": "", "arguments": ""}})
    if tc.get("id"):
        slot["id"] = _accumulate(slot["id"], tc["id"])
    fn = tc.get("function") or {}
    slot["function"]["name"] = _accumulate(slot["function"]["name"], fn.get("name") or "")
    args = fn.get("arguments")
    if args:
        slot["function"]["arguments"] += args


def endpoint_url(base_url: str, path: str) -> str:
    """把 base 与端点拼起来。base 若被填成完整端点（含 /chat/completions 或 /models）先剥掉，
    避免出现 `.../v1/chat/completions/chat/completions` 这种 404 地址。
    """
    base = (base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions", "/models"):
        if base.lower().endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            break
    return base + path


def build_request(url: str, body: dict, api_key: str | None = None) -> urllib.request.Request:
    """构造上游请求。密钥为空时**不发送** Authorization 头。

    vLLM / SGLang / 内网推理服务通常不校验密钥，发 `Bearer `（空值）会被
    部分实现判为非法凭据直接 401，因此这里必须按"有才发"处理。
    api_key 为 None 时回落到环境变量（保持旧调用方与测试兼容）。
    """
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    key = (settings.AI_API_KEY if api_key is None else api_key) or ""
    key = key.strip()
    if key:
        req.add_header("Authorization", f"Bearer {key}")
    return req


def _fail(kind: str, message: str) -> tuple[str, str, str]:
    """统一的上游故障描述（不含密钥；只暴露 host 便于排查）。"""
    return "error", kind, message


def iter_upstream(messages: list[dict], with_tools: bool):
    """调用上游并逐块解析。

    yield ("delta", text) / ("finish", reason) / ("tool_calls", [...]) / ("error", kind, msg)
    """
    # 每次请求都重新解析配置：后台保存后无需重启即可生效
    cfg = config_store.effective()
    if not cfg.base_url:
        yield _fail("config", "未配置模型服务地址：请在「AI 模型配置」中填写 Base URL")
        return

    body: dict = {"model": cfg.model, "messages": messages, "stream": True}
    if with_tools:
        body["tools"] = registry.openai_schemas()
        body["tool_choice"] = "auto"

    req = build_request(endpoint_url(cfg.base_url, "/chat/completions"), body, cfg.api_key)

    calls: dict[int, dict] = {}
    finish_reason: str | None = None
    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                try:
                    choice = chunk["choices"][0]
                    delta = choice.get("delta") or {}
                except (KeyError, IndexError):
                    continue
                # finish_reason 只在最后一帧出现（stop / tool_calls / length）
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                content = delta.get("content")
                if content:
                    yield "delta", content
                for tc in delta.get("tool_calls") or []:
                    _merge_call(calls, tc)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        yield _fail("upstream", f"模型服务返回错误 {exc.code}：{detail}")
        return
    except urllib.error.URLError as exc:
        host = cfg.base_url.split("//")[-1].split("/")[0]
        yield _fail("network", f"无法连接模型服务 {host}：{exc.reason}")
        return
    except (TimeoutError, OSError) as exc:
        yield _fail("network", f"模型服务连接异常：{type(exc).__name__}")
        return

    yield "finish", finish_reason
    if calls:
        yield "tool_calls", [calls[i] for i in sorted(calls)]


def _error_result(message: str) -> dict:
    return {"ok": False, "result": json.dumps({"error": message}, ensure_ascii=False),
            "truncated": False, "duration_ms": 0}


def _todo_title(args: dict) -> str:
    return (args.get("content") or args.get("title") or "").strip()[:80]


def _action_message(tool_name: str, args: dict) -> str:
    """给用户看的确认文案：写清楚"将要做什么"。"""
    if tool_name == "create_todo":
        return f"将创建待办：{_todo_title(args)}"
    if tool_name == "create_project":
        return f"将创建项目：{(args.get('name') or '')[:60]}"
    if tool_name == "create_project_with_todos":
        n = len(args.get("todos") or [])
        return f"将创建项目「{(args.get('name') or '')[:40]}」及 {n} 条待办"
    if tool_name == "create_learning_plan":
        n_phase = len(args.get("phases") or [])
        n_task = sum(len(p.get("tasks") or []) for p in (args.get("phases") or []))
        return f"将创建学习计划「{(args.get('plan_name') or '')[:40]}」：{n_phase} 个阶段、{n_task} 个任务"
    if tool_name == "batch_write":
        n = len(args.get("ops") or [])
        return f"将执行 {n} 项写入操作"
    if tool_name == "update_todo":
        changes = []
        if args.get("done") is not None:
            changes.append("标记为已完成" if args["done"] else "标记为未完成")
        if args.get("content") is not None:
            changes.append("修改内容")
        if args.get("due") is not None:
            changes.append(f"截止日期改为 {args['due'] or '空'}")
        if args.get("priority") is not None:
            changes.append(f"优先级改为 {args['priority']}")
        return f"将修改待办 #{args.get('id')}：" + "、".join(changes or ["无变化"])
    if tool_name == "create_note":
        return f"将创建笔记：{args.get('title') or '(无标题)'}"
    if tool_name == "log_pomodoro":
        return f"将记录 {args.get('minutes', 25)} 分钟专注" + \
               (f"：{args.get('label')[:40]}" if args.get("label") else "")
    return f"将执行 {tool_name}"


def _emit_action_events(act: dict, tool: str, args: dict) -> list[str]:
    payload = {
        "action_id": act["id"],
        "tool": tool,
        "args": args,
        "ops": action_store.preview_ops(tool, args),
        "summary": action_store.write_summary(tool, args),
        "expires_in": settings.AGENT_ACTION_TTL,
        "message": _action_message(tool, args),
        "status": "pending",
    }
    return [
        sse({"type": "action_confirmation_required", **payload}),
        sse({"type": "action_required", **payload}),
    ]


def agent_stream(conversation_id: int, user: dict, ip: str, messages: list[dict],
                 text_sink: list[str]):
    """执行 Agent 循环并逐条 yield SSE 字符串。

    text_sink 收集最终文本，交由调用方（路由）在流结束时落库——
    与改造前的持久化行为保持一致。
    """
    tool_names = registry.names()
    total_calls = 0
    messages = list(messages)

    for round_no in range(settings.AGENT_MAX_ROUNDS):
        last_round = round_no == settings.AGENT_MAX_ROUNDS - 1
        text_parts: list[str] = []
        calls: list[dict] = []

        finish: str | None = None
        for event in iter_upstream(messages, with_tools=bool(tool_names) and not last_round):
            kind = event[0]
            if kind == "delta":
                payload = event[1]
                text_parts.append(payload)
                text_sink.append(payload)
                yield sse({"delta": payload})
            elif kind == "tool_calls":
                calls = event[1]
            elif kind == "finish":
                finish = event[1]
            elif kind == "error":
                # 上游故障走独立事件：不混入正文、不落库，前端单独渲染
                _, err_kind, message = event
                yield sse({"type": "error", "kind": err_kind, "message": message})
                return

        if not calls:
            # finish_reason 兜底：模型声称要调用工具却没给出可解析的调用，或回答被截断
            if finish == "tool_calls":
                note = "\n\n（模型声明要调用工具，但未解析出有效调用，请重试或换个问法。）"
                yield sse({"type": "notice", "text": note, "reason": "unparsed_tool_calls"})
                text_sink.append(note)
                yield sse({"delta": note})
            elif finish == "length":
                note = "\n\n（回答达到长度上限被截断。）"
                text_sink.append(note)
                yield sse({"delta": note})
            return

        # 记录本轮助手消息（含工具调用），供下一轮上游使用
        messages.append({
            "role": "assistant",
            "content": "".join(text_parts),
            "tool_calls": calls,
        })

        write_ops: list[dict] = []
        for call in calls:
            fn = call.get("function") or {}
            name = fn.get("name") or ""
            call_id = call.get("id") or f"call_{round_no}"
            raw_args = fn.get("arguments") or ""

            if last_round:            # 末轮已收回工具权限，拒绝再执行，保持语义一致
                note = "已达到本次请求的工具调用轮次上限，不再执行新的工具调用。"
                yield sse({"type": "notice", "text": note})
                messages.append({"role": "tool", "tool_call_id": call_id,
                                 "content": json.dumps({"error": note}, ensure_ascii=False)})
                continue

            if total_calls >= settings.AGENT_MAX_TOOL_CALLS:
                note = "已达到本次请求的工具调用上限，先基于已有信息作答。"
                yield sse({"type": "notice", "text": note})
                messages.append({"role": "tool", "tool_call_id": call_id,
                                 "content": json.dumps({"error": note}, ensure_ascii=False)})
                continue
            total_calls += 1

            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
                if not isinstance(args, dict):
                    raise ValueError
            except ValueError:
                yield sse({"type": "tool_call", "id": call_id, "name": name,
                           "args": {}, "ok": False})
                result = _error_result("工具参数不是合法 JSON 对象")
                yield sse({"type": "tool_result", "id": call_id, "name": name,
                           "ok": False, "duration_ms": 0, "preview": result["result"][:160]})
                messages.append({"role": "tool", "tool_call_id": call_id,
                                 "content": result["result"]})
                continue

            yield sse({"type": "tool_call", "id": call_id, "name": name, "args": args})
            try:
                spec = require_tool_access(user, name)
            except ToolDenied as exc:
                result = _error_result(str(exc))
                yield sse({"type": "tool_result", "id": call_id, "name": name,
                           "ok": False, "duration_ms": 0, "preview": result["result"][:160]})
                messages.append({"role": "tool", "tool_call_id": call_id,
                                 "content": result["result"]})
                continue

            if not spec.readonly:
                try:
                    spec.args_model.model_validate(args)
                except ValidationError as exc:
                    detail = [{"field": ".".join(str(x) for x in e["loc"]), "msg": e["msg"]}
                              for e in exc.errors()][:5]
                    result = _error_result("参数校验失败，请修正后重试：" + json.dumps(detail, ensure_ascii=False))
                    yield sse({"type": "tool_result", "id": call_id, "name": name,
                               "ok": False, "duration_ms": 0, "preview": result["result"][:160]})
                    messages.append({"role": "tool", "tool_call_id": call_id,
                                     "content": result["result"]})
                    continue
                write_ops.append({"call_id": call_id, "tool": name, "args": args})
                continue

            result = execute_tool(name, args, user, ip)
            action_store.record_read(conversation_id, call_id, name, args, result, user)
            yield sse({"type": "tool_result", "id": call_id, "name": name,
                       "ok": result["ok"], "duration_ms": result["duration_ms"],
                       "preview": result["result"][:160]})
            messages.append({"role": "tool", "tool_call_id": call_id,
                             "content": result["result"]})

        if write_ops:
            if len(write_ops) == 1:
                op = write_ops[0]
                act = action_store.create_pending(
                    conversation_id, op["call_id"], op["tool"], op["args"], user)
                tool, args = op["tool"], op["args"]
            else:
                batch_args = {"ops": [{"tool": o["tool"], "args": o["args"]} for o in write_ops]}
                act = action_store.create_pending(
                    conversation_id, write_ops[0]["call_id"], "batch_write", batch_args, user)
                tool, args = "batch_write", batch_args
            for line in _emit_action_events(act, tool, args):
                yield line
            pending = json.dumps({"status": "pending_confirmation",
                                  "action_id": act["id"]}, ensure_ascii=False)
            for op in write_ops:
                yield sse({"type": "tool_result", "id": op["call_id"], "name": op["tool"],
                           "ok": True, "pending": True, "duration_ms": 0,
                           "preview": "已生成待确认动作，确认前不会写入数据"})
                messages.append({"role": "tool", "tool_call_id": op["call_id"],
                                 "content": pending})
            return

    # 轮次用尽
    note = "\n\n（已达到工具调用轮次上限，先给出以上结论。）"
    text_sink.append(note)
    yield sse({"delta": note})
