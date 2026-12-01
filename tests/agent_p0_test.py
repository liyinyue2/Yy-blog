"""P0 只读 Agent 验收测试（覆盖授权要求的 11 个场景）。

前置：启动仓库内置的 Mock 上游（tests/mock_upstream.py，监听 3999），
再起一个指向它的隔离实例：

    .venv/Scripts/python.exe tests/mock_upstream.py            # 另开终端
    DATABASE_DIR=C:/tmp/p0-data AI_API_KEY=x AI_BASE_URL=http://127.0.0.1:3999/v1 \
        AI_MODEL=m AI_RATE_MAX=200 .venv/Scripts/python.exe -m uvicorn app.main:app --port 3003

    .venv/Scripts/python.exe tests/agent_p0_test.py http://127.0.0.1:3003

HTTP 部分验证端到端行为；进程内部分验证超时/权限/参数等不易用假模型触发的分支。
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# 允许直接 `python tests/agent_p0_test.py` 运行（进程内检查需要能 import app）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3003").rstrip("/")
USERNAME, PASSWORD = "admin", "admin"

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def call(path, method="GET", token=None, body=None):
    req = urllib.request.Request(BASE + path, method=method)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "null")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode() or "null")
        except ValueError:
            return exc.code, None


def chat(token, cid, text):
    """发一条消息，返回解析后的事件列表。"""
    req = urllib.request.Request(BASE + "/api/space/ai/chat", method="POST")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Content-Type", "application/json")
    data = json.dumps({"conversation_id": cid, "content": text}).encode()
    events = []
    try:
        with urllib.request.urlopen(req, data=data, timeout=60) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data: "):
                    continue
                payload = line[6:].strip()
                if payload == "[DONE]":
                    continue
                try:
                    events.append(json.loads(payload))
                except ValueError:
                    pass
    except urllib.error.HTTPError as exc:
        return [{"_http_error": exc.code}]
    return events


def types(events):
    return [e.get("type") for e in events if e.get("type")]


def main():
    print(f"P0 验收 → {BASE}")
    status, data = call("/api/auth/login", "POST", body={"username": USERNAME, "password": PASSWORD})
    token = (data or {}).get("access_token", "")
    if not token:
        print("登录失败，测试中止")
        return 1

    def new_conv(title):
        st, d = call("/api/space/ai/conversations", "POST", token, {"title": title})
        return (d or {}).get("id")

    # 1. 普通文本对话
    ev = chat(token, new_conv("t1"), "纯聊天测试")
    text = "".join(e.get("delta", "") for e in ev)
    check("① 纯文本对话（无工具调用）",
          "你好" in text and not any(t == "tool_call" for t in types(ev)), str(types(ev)))

    # 2. 单工具
    ev = chat(token, new_conv("t2"), "我还有哪些待办")
    calls = [e for e in ev if e.get("type") == "tool_call"]
    results = [e for e in ev if e.get("type") == "tool_result"]
    check("② 模型调用单个工具并回灌结果",
          len(calls) == 1 and calls[0]["name"] == "list_todos"
          and len(results) == 1 and results[0]["ok"] is True, f"{calls} {results}")
    check("②b 最终回答基于工具结果",
          any(e.get("delta") for e in ev if "delta" in e), "无文本增量")

    # 3. 连续两个工具
    ev = chat(token, new_conv("t3"), "两步测试")
    names = [e["name"] for e in ev if e.get("type") == "tool_call"]
    check("③ 连续调用两个工具", names == ["list_todos", "list_pomodoro"], str(names))

    # 4. 多分片 tool_calls（id / name / arguments 各自拆帧）
    ev = chat(token, new_conv("t4"), "分片测试")
    calls = [e for e in ev if e.get("type") == "tool_call"]
    check("④ 分片 tool_calls 正确累积（含 id 与名称）",
          len(calls) == 1 and calls[0]["name"] == "list_todos"
          and calls[0]["id"] == "call_split"
          and calls[0]["args"] == {"limit": 2, "done": -1}, str(calls))

    # 4b. 参数 JSON 不完整 → 不得执行
    ev = chat(token, new_conv("t4b"), "坏JSON测试")
    calls = [e for e in ev if e.get("type") == "tool_call"]
    results = [e for e in ev if e.get("type") == "tool_result"]
    check("④b 未完成的 JSON 参数不执行",
          calls and calls[0].get("ok") is False
          and results and results[0]["ok"] is False
          and "不是合法 JSON" in results[0].get("preview", ""), f"{calls} {results}")

    # 4c. 同一条消息内并行两个工具
    ev = chat(token, new_conv("t4c"), "并行两工具测试")
    names = [e["name"] for e in ev if e.get("type") == "tool_call"]
    oks = [e["ok"] for e in ev if e.get("type") == "tool_result"]
    check("④c 并行多工具调用均被执行",
          names[:2] == ["list_todos", "list_pomodoro"] and oks[:2] == [True, True], f"{names} {oks}")

    # 5. 格式错误的工具参数
    ev = chat(token, new_conv("t5"), "坏参数测试")
    results = [e for e in ev if e.get("type") == "tool_result"]
    check("⑤ 非法参数被 Schema 拒绝",
          results and results[0]["ok"] is False and "参数校验失败" in results[0].get("preview", ""),
          str(results))

    # 6. 不存在的工具
    ev = chat(token, new_conv("t6"), "幽灵工具测试")
    results = [e for e in ev if e.get("type") == "tool_result"]
    check("⑥ 不存在的工具被拒绝",
          results and results[0]["ok"] is False
          and "工具不存在" in results[0].get("preview", ""), str(results))

    # 7. P0 不暴露写工具（白名单）
    ev = chat(token, new_conv("t7"), "写待办测试")
    results = [e for e in ev if e.get("type") == "tool_result"]
    check("⑦ P0 下写工具不可见/不可执行",
          results and results[0]["ok"] is False
          and "工具不存在" in results[0].get("preview", ""), str(results))

    # 8. 超过最大轮次
    ev = chat(token, new_conv("t8"), "超轮测试")
    calls = [e for e in ev if e.get("type") == "tool_call"]
    notices = [e for e in ev if e.get("type") == "notice"]
    check("⑧ 超过轮次上限被强制收尾",
          1 <= len(calls) <= 4 and len(notices) == 1, f"calls={len(calls)} notices={len(notices)}")

    # 9. 旧前端协议兼容
    ev = chat(token, new_conv("t9"), "纯聊天兼容测试")
    first = ev[0] if ev else {}
    check("⑨ 首帧与 delta 事件保持旧协议",
          first.get("ok") is True and "conversation_id" in first
          and any("delta" in e for e in ev), str(first))

    # 10. 只读工具不得接受 user_id（模型无法指定身份）
    from app.modules.ai.tools import registry
    todo_spec = registry.get("list_todos")
    fields = set(todo_spec.args_model.model_fields) if todo_spec else set()
    check("⑩ 工具参数不含 user_id（身份只来自认证上下文）",
          "user_id" not in fields and "username" not in fields, str(fields))

    # 11. 进程内：非管理员身份被拒
    from app.modules.ai.guard import ToolDenied, require_tool_access
    try:
        require_tool_access({"id": 2, "username": "viewer", "role": "viewer"}, "list_todos")
        denied = False
    except ToolDenied:
        denied = True
    check("⑪ 非管理员调用工具被拒绝", denied)

    # 12. 进程内：工具超时
    from app.core.config import settings
    from app.modules.ai.tools import executor as tool_executor
    from app.modules.ai.tools.registry import ToolSpec, registry as reg
    from pydantic import BaseModel

    class _A(BaseModel):
        pass

    def _slow(_args):
        time.sleep(3)
        return {"ok": True}

    probe = ToolSpec(name="slow_probe", description="test", args_model=_A,
                     handler=_slow, readonly=True)
    if reg.get("slow_probe") is None:
        reg.register(probe)
    old_timeout = settings.AGENT_TOOL_TIMEOUT
    settings.AGENT_TOOL_TIMEOUT = 1
    res = tool_executor.execute_tool("slow_probe", {}, {"username": "admin", "role": "admin"})
    settings.AGENT_TOOL_TIMEOUT = old_timeout
    check("⑫ 工具超时被拦截且不抛异常",
          res["ok"] is False and "超时" in res["result"], res["result"][:60])

    # 13. 进程内：工具内部异常归一化
    def _boom(_args):
        raise RuntimeError("boom")

    boom = ToolSpec(name="boom_probe", description="test", args_model=_A,
                    handler=_boom, readonly=True)
    if reg.get("boom_probe") is None:
        reg.register(boom)
    res = tool_executor.execute_tool("boom_probe", {}, {"username": "admin", "role": "admin"})
    check("⑬ 工具异常被归一化为错误（不泄露堆栈）",
          res["ok"] is False and "RuntimeError" in res["result"] and "Traceback" not in res["result"],
          res["result"][:80])

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
