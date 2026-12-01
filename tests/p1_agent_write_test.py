"""P1 Agent 写入能力验收（Mock 上游 + 隔离数据库）。

用法：python tests/p1_agent_write_test.py [BASE]
前置：隔离实例已启动（AGENT_ALLOW_WRITE=1），且 AI 配置指向 tests/mock_upstream.py。

覆盖任务书 18 项：
 1 正常创建项目 / 2 正常创建待办 / 3 项目+多待办关联 / 4 不完整参数 / 5 日期格式错误
 6 priority 越界 / 7 project_id 不存在 / 8 取消 / 9 过期 / 10 重复确认 / 11 并发确认
 12 写入失败(批量部分失败) / 13 写入关闭 / 14 写入开启 / 15 确认前零写入 / 16 确认后落库
 17 SSE 操作卡状态 / 18 只读工具不受影响
真实模型测试不在本脚本内（见 real_model_acceptance.py），结果分开统计。
"""
import json
import os
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8099").rstrip("/")
REPO = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("DATABASE_DIR", str(REPO / "data")))

passed, failed = 0, 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def api(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw[:200]}


def login():
    _, data = api("POST", "/api/auth/login", {"username": "admin", "password": "admin"})
    return data["access_token"]


def chat_sse(token, conv_id, text):
    """发送消息并收集全部 SSE 事件（阻塞到 [DONE]）。"""
    req = urllib.request.Request(BASE + "/api/space/ai/chat", method="POST",
                                 data=json.dumps({"conversation_id": conv_id, "content": text}).encode())
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + token)
    events = []
    with urllib.request.urlopen(req, timeout=90) as resp:
        buf = b""
        while True:
            chunk = resp.read(1)
            if not chunk:
                break
            buf += chunk
            while b"\n\n" in buf:
                raw, buf = buf.split(b"\n\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    return events
                try:
                    events.append(json.loads(payload))
                except ValueError:
                    continue
    return events


def db_paths():
    return list(DATA_DIR.glob("*.db"))


def count_rows(table, where="1=1", args=()):
    for f in db_paths():
        conn = sqlite3.connect(f, timeout=15)
        try:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            if table in tables:
                return conn.execute(f"SELECT COUNT(*) c FROM {table} WHERE {where}", args).fetchone()[0]
        finally:
            conn.close()
    raise AssertionError(f"表 {table} 不存在")


def find_rows(sql, args=()):
    for f in db_paths():
        conn = sqlite3.connect(f, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        except sqlite3.Error:
            continue
        finally:
            conn.close()
    return []


def new_conv(token):
    _, data = api("POST", "/api/space/ai/conversations", {"title": "p1 验收"}, token)
    return data["id"]


def first_action(events):
    for e in events:
        if e.get("type") in ("action_confirmation_required", "action_required"):
            return e
    return None


def main():
    token = login()

    # ---------- 3/15/16/17：完整场景（项目 + 3 待办） ----------
    conv = new_conv(token)
    base_projects = count_rows("projects")
    base_todos = count_rows("todos")
    events = chat_sse(token, conv, "完整场景：创建项目并安排三个初始任务")
    act = first_action(events)
    check("3a SSE 推送待确认动作", act is not None, str(events)[-200:])
    check("17a 确认卡含 4 项操作预览", bool(act) and len(act.get("ops") or []) == 4,
          str(act)[:200] if act else "无动作")
    check("15 确认前数据库零写入",
          count_rows("projects") == base_projects and count_rows("todos") == base_todos)
    check("17b 动作状态为 pending", bool(act) and act.get("status") == "pending")
    if act is None:
        print("  中止：未拿到待确认动作，后续用例依赖它")
        print(f"\nMock 验收结果：{passed} 通过 / {failed} 失败")
        return 1

    st, res = api("POST", f"/api/space/ai/actions/{act['action_id']}/confirm", {}, token)
    check("3b 确认执行成功", st == 200 and res.get("ok"), str(res)[:200])
    proj = find_rows("SELECT * FROM projects ORDER BY id DESC LIMIT 1")
    todos = find_rows("SELECT * FROM todos WHERE project_id=? ORDER BY id", (proj[0]["id"],)) if proj else []
    check("16 确认后项目落库", len(proj) == 1 and proj[0]["name"] == "网络运维学习项目", str(proj)[:160])
    check("3c 三条待办关联真实项目 ID", len(todos) == 3 and all(t["project_id"] == proj[0]["id"] for t in todos),
          str(todos)[:200])
    check("3d 待办字段完整（优先级/截止）",
          any(t["priority"] == 1 for t in todos) and any(t["due"] == "2026-12-05" for t in todos),
          str([(t["priority"], t["due"]) for t in todos]))
    _, msgs = api("GET", f"/api/space/ai/conversations/{conv}/messages", token=token)
    done_acts = [a for m in msgs if isinstance(m, dict) for a in (m.get("actions") or [])]
    check("17c 刷新后确认卡状态为 done",
          any(a["id"] == act["action_id"] and a["status"] == "done" for a in done_acts),
          str(done_acts)[:200])

    # ---------- 10：重复确认 ----------
    st2, res2 = api("POST", f"/api/space/ai/actions/{act['action_id']}/confirm", {}, token)
    check("10 重复确认幂等（不二次执行）",
          st2 == 200 and res2.get("duplicate") is True and count_rows("projects") == base_projects + 1,
          str(res2)[:160])

    # ---------- 1/11：正常创建项目 + 并发确认 ----------
    conv2 = new_conv(token)
    ev2 = chat_sse(token, conv2, "建项目：单独创建一个项目")
    act2 = first_action(ev2)
    results = []

    def race():
        s, r = api("POST", f"/api/space/ai/actions/{act2['action_id']}/confirm", {}, token)
        results.append((s, r))

    threads = [threading.Thread(target=race) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    winners = [r for s, r in results if s == 200 and r.get("duplicate") is False]
    check("11 并发确认仅一个执行者", len(winners) == 1, str(results)[:240])
    check("1 正常创建项目", len(winners) == 1 and winners[0].get("ok") is True
          and count_rows("projects") == base_projects + 2, str(results)[:240])

    # ---------- 2：正常创建待办 ----------
    conv3 = new_conv(token)
    ev3 = chat_sse(token, conv3, "写待办：帮我记一条待办")
    act3 = first_action(ev3)
    st3, res3 = api("POST", f"/api/space/ai/actions/{act3['action_id']}/confirm", {}, token)
    check("2 正常创建待办", st3 == 200 and res3.get("ok") and count_rows("todos") == base_todos + 4,
          str(res3)[:160])

    # ---------- 8：取消 ----------
    ev4 = chat_sse(token, conv3, "写待办：再记一条（将被取消）")
    act4 = first_action(ev4)
    before = count_rows("todos")
    st4, res4 = api("POST", f"/api/space/ai/actions/{act4['action_id']}/cancel", {}, token)
    check("8 取消后不写入", st4 == 200 and res4.get("status") == "cancelled"
          and count_rows("todos") == before, str(res4)[:160])

    # ---------- 9：过期 ----------
    ev5 = chat_sse(token, conv3, "写待办：过期用例")
    act5 = first_action(ev5)
    for f in db_paths():
        conn = sqlite3.connect(f, timeout=15)
        try:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            if "ai_tool_calls" in tables:
                conn.execute("UPDATE ai_tool_calls SET created_at=datetime('now','localtime','-400 seconds') WHERE id=?",
                             (act5["action_id"],))
                conn.commit()
        finally:
            conn.close()
    st5, res5 = api("POST", f"/api/space/ai/actions/{act5['action_id']}/confirm", {}, token)
    check("9 过期动作拒绝执行（410）", st5 == 410, f"{st5} {res5}")

    # ---------- 7：project_id 不存在 ----------
    conv6 = new_conv(token)
    user = {"id": 1, "username": "admin", "role": "admin"}
    sys.path.insert(0, str(REPO))
    os.chdir(REPO)
    from app.modules.ai import actions as store  # noqa: E402
    pend = store.create_pending(conv6, "call_noproject", "create_todo",
                                {"content": "挂到不存在项目的待办", "project_id": 999999}, user)
    st6, res6 = api("POST", f"/api/space/ai/actions/{pend['id']}/confirm", {}, token)
    check("7 project_id 不存在→执行失败且不留数据",
          st6 == 200 and res6.get("ok") is False and count_rows("todos") == before,
          str(res6)[:200])

    # ---------- 4/5/6：参数校验（Schema 单元） ----------
    from app.modules.ai.tools import registry as reg  # noqa: E402
    model = reg.get("create_todo").args_model
    from pydantic import ValidationError  # noqa: E402
    try:
        model.model_validate({"due": "", "priority": 0})
        check("4 不完整参数被拒绝", False, "空标题竟通过")
    except ValidationError:
        check("4 不完整参数被拒绝", True)
    try:
        model.model_validate({"content": "x", "due": "2026/13/01"})
        check("5 日期格式错误被拒绝", False, "非法日期竟通过")
    except ValidationError:
        check("5 日期格式错误被拒绝", True)
    try:
        model.model_validate({"content": "x", "priority": 9})
        check("6 priority 越界被拒绝", False, "priority=9 竟通过")
    except ValidationError:
        check("6 priority 越界被拒绝", True)

    # ---------- 12：批量部分失败 ----------
    batch = store._run_batch({"ops": [
        {"tool": "create_todo", "args": {"content": "批量第一条"}},
        {"tool": "create_todo", "args": {"content": "批量第二条", "project_id": 999999}},
    ]}, user, "-")
    check("12 批量部分失败：整体失败且记录明细",
          batch["ok"] is False and len(json.loads(batch["result"])["ops"]) == 2
          and json.loads(batch["result"])["ops"][1]["ok"] is False, batch["result"][:200])

    # ---------- 18：只读工具不受影响 ----------
    conv7 = new_conv(token)
    ev7 = chat_sse(token, conv7, "列一下待办")
    read_ok = [e for e in ev7 if e.get("type") == "tool_result" and e.get("name") == "list_todos" and e.get("ok")]
    check("18 只读工具链路正常", bool(read_ok), str(ev7)[-200:])

    # ---------- 13/14：写开关（子进程，独立环境） ----------
    def gate_probe(allow):
        env = dict(os.environ, AGENT_ALLOW_WRITE=allow, AGENT_TOOL_ALLOWLIST="",
                   DATABASE_DIR=str(DATA_DIR))
        code = ("from app.modules.ai.tools import registry;"
                "from app.modules.ai.guard import require_tool_access, ToolDenied;"
                "from app.modules.ai.tools.registry import ToolSpec;"
                "from pydantic import BaseModel\n"
                "class M(BaseModel): pass\n"
                "try:\n"
                "    registry.register(ToolSpec(name='w_probe', description='d', args_model=M,"
                " handler=lambda a: {}, readonly=False))\n"
                "except ValueError: pass\n"
                "try:\n"
                "    require_tool_access({'role':'admin','username':'u'}, 'w_probe'); print('ALLOWED')\n"
                "except ToolDenied: print('DENIED')\n"
                "print(','.join(registry.names()))")
        proc = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env,
                              capture_output=True, text=True, timeout=60)
        return (proc.stdout.strip() + "\n" + proc.stderr.strip()[-300:]).strip()

    off_out = gate_probe("0")
    on_out = gate_probe("1")
    off_names = next((l for l in off_out.splitlines() if "search_space" in l), "")
    on_names = next((l for l in on_out.splitlines() if "search_space" in l), "")
    check("13 写入关闭：写工具不注册且 guard 拒绝",
          "DENIED" in off_out and "create_todo" not in off_names, off_out[:200])
    check("14 写入开启：三个写工具在列",
          all(t in on_names for t in
              ("create_project", "create_todo", "create_project_with_todos")), on_out[:200])

    print(f"\nMock 验收结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
