"""P2.1 学习计划能力验收（隔离环境端到端，覆盖授权要求全部 12 项）。

用 mock 上游触发 create_learning_plan，验证结构化计划的完整链路：
提案生成 → 确认前零写入 → 确认后写入+关联 → 幂等 → 过期 → 范围覆盖。

前置：隔离实例以 AGENT_ALLOW_WRITE=1 启动，allowlist 含 create_learning_plan，
上游指向 tests/mock_upstream.py（触发词「学习计划」）。

用法：python tests/p21_e2e_test.py http://127.0.0.1:3003
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3003").rstrip("/")
DB_DIR = os.environ.get("P21_DB_DIR")     # 用于直接改库测过期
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
        with urllib.request.urlopen(req, data=data, timeout=60) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"null")
        except ValueError:
            return exc.code, {"raw": exc.read().decode("utf-8", "replace")[:200]}


def chat(token, cid, text):
    req = urllib.request.Request(BASE + "/api/space/ai/chat", method="POST")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Content-Type", "application/json")
    events = []
    try:
        with urllib.request.urlopen(req, data=json.dumps(
                {"conversation_id": cid, "content": text}).encode(), timeout=60) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data: "):
                    continue
                p = line[6:].strip()
                if p == "[DONE]":
                    continue
                try:
                    events.append(json.loads(p))
                except ValueError:
                    pass
    except urllib.error.HTTPError as exc:
        return [{"_http": exc.code}]
    return events


def project_count(token):
    st, data = call("/api/admin/projects", token=token)
    return len(data) if isinstance(data, list) else -1


def todo_count(token):
    st, data = call("/api/workspace/todos?limit=200", token=token)
    if isinstance(data, dict) and "items" in data:
        return len(data["items"])
    return len(data) if isinstance(data, list) else -1


def backdate_action(action_id, days=1):
    """直接把某动作 created_at 拨到过去，模拟过期（不重启实例）。"""
    if not DB_DIR:
        return False
    import sqlite3
    conn = sqlite3.connect(os.path.join(DB_DIR, "blog.db"))
    conn.execute(
        "UPDATE ai_tool_calls SET created_at=datetime('now','localtime', ?)"
        " WHERE id=?", (f"-{days} day", action_id))
    conn.commit()
    conn.close()
    return True


def main():
    print(f"P2.1 学习计划验收 → {BASE}")
    st, data = call("/api/auth/login", "POST",
                    body={"username": "admin", "password": "admin"})
    token = (data or {}).get("access_token", "")
    if not token:
        print("登录失败"); return 1

    # ① 注册表：create_learning_plan 已注册并暴露
    repo = str(Path(__file__).resolve().parents[1])
    env = {**os.environ, "AGENT_ALLOW_WRITE": "1",
           "AGENT_TOOL_ALLOWLIST": os.environ.get("P21_ALLOWLIST",
               "search_space,list_todos,list_projects,list_pomodoro,list_files,"
               "create_project,create_todo,create_project_with_todos,create_learning_plan")}
    code = ("from app.modules.ai.tools import registry;"
            "print('ENABLED='+','.join(sorted(s.name for s in registry.enabled())))")
    out = subprocess.run([sys.executable, "-c", code], cwd=repo, env=env,
                         capture_output=True, text=True).stdout
    enabled = set(out.split("ENABLED=", 1)[1].strip().split(",")) if "ENABLED=" in out else set()
    check("① create_learning_plan 已暴露", "create_learning_plan" in enabled, str(enabled))

    # 触发计划提案
    st, conv = call("/api/space/ai/conversations", "POST", token, {"title": "P2.1 学习计划"})
    cid = conv["id"]
    p_before = project_count(token)
    t_before = todo_count(token)

    events = chat(token, cid, "帮我制定一个30天网络运维学习计划")
    act = next((e for e in events
                if e.get("type") in ("action_required", "action_confirmation_required")), None)
    check("② 产生待确认动作（pending）", act is not None and act.get("action_id"),
          str(act)[:160])

    # ③ 提案是 create_learning_plan，且含阶段与任务
    tool = (act or {}).get("tool")
    check("③ 工具为 create_learning_plan", tool == "create_learning_plan", str(tool))
    ops = (act or {}).get("ops") or []
    op_types = [o["type"] for o in ops]
    check("④ 提案含阶段(plan_phase)与任务(create_todo)",
          "plan_phase" in op_types and "create_todo" in op_types, str(op_types))

    # ⑤ 三个学习方向覆盖（来自 mock 阶段名）
    flat = json.dumps(ops, ensure_ascii=False)
    for direction in ("Linux网络服务配置", "网络故障排查", "基础网络安全"):
        check(f"⑤ 覆盖方向「{direction}」", direction in flat, flat[:160])

    # ⑥ 不含无关任务（英语）
    check("⑥ 提案不含「英语」等无关任务", "英语" not in flat, flat[:200])

    # ⑦ 确认前零写入
    check("⑦ 确认前项目数不变", project_count(token) == p_before,
          f"{p_before}→{project_count(token)}")
    check("⑦b 确认前待办数不变", todo_count(token) == t_before,
          f"{t_before}→{todo_count(token)}")

    if not act:
        print(f"\n结果：{passed} 通过 / {failed} 失败"); return 1
    aid = act["action_id"]

    # ⑧ 确认后写入
    st, r = call(f"/api/space/ai/actions/{aid}/confirm", "POST", token, {})
    check("⑧ 确认后执行成功", st == 200 and r.get("ok") is True, f"{st} {r}")

    result = json.loads(r.get("result") or "{}") if isinstance(r.get("result"), str) else (r.get("result") or {})
    proj = result.get("project") if isinstance(result, dict) else None
    pid = (proj or {}).get("id") if proj else None
    task_ids = result.get("task_ids") if isinstance(result, dict) else []
    check("⑨ 项目已创建", pid is not None, str(proj))
    check("⑩ 任务已创建（4 个）", result.get("task_count") == 4 and len(task_ids) == 4,
          f"count={result.get('task_count')} ids={len(task_ids)}")

    # ⑪ 任务关联 + 截止日期合法（查库核对）
    if DB_DIR and pid:
        import sqlite3 as _sq
        wconn = _sq.connect(os.path.join(DB_DIR, "workspace.db"))
        linked = wconn.execute(
            "SELECT COUNT(*) FROM todos WHERE project_id = ? AND id IN (%s)"
            % ",".join("?" * len(task_ids)), (pid, *task_ids)).fetchone()[0] if task_ids else 0
        check("⑪ 任务关联正确项目", linked == len(task_ids),
              f"linked={linked}/{len(task_ids)}")
        bad_due = wconn.execute(
            "SELECT COUNT(*) FROM todos WHERE id IN (%s) AND (due IS NULL OR due=''"
            " OR due NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')"
            % ",".join("?" * len(task_ids)), task_ids).fetchone()[0] if task_ids else 0
        check("⑪b 任务截止日期合法", bad_due == 0, str(bad_due))
        wconn.close()
    else:
        check("⑪ 任务关联正确项目", False, "缺 DB_DIR 无法核对")
        check("⑪b 任务截止日期合法", False, "缺 DB_DIR 无法核对")

    # ⑫ 重复确认幂等
    st, again = call(f"/api/space/ai/actions/{aid}/confirm", "POST", token, {})
    check("⑫ 重复确认幂等", again.get("duplicate") is True or again.get("status") == "done",
          str(again)[:120])
    check("⑫b 项目数未因重复确认增加", project_count(token) == p_before + 1,
          f"{p_before}→{project_count(token)}")

    # ⑬ 过期提案不可执行（新会话 + 回拨 created_at）
    st, conv2 = call("/api/space/ai/conversations", "POST", token, {"title": "P2.1 过期场景"})
    events2 = chat(token, conv2["id"], "帮我制定一个30天网络运维学习计划")
    act2 = next((e for e in events2
                 if e.get("type") in ("action_required", "action_confirmation_required")
                 and e.get("action_id") != aid), None)
    check("⑬ 独立会话产生新 pending", act2 is not None, str(act2)[:100])
    if act2 and backdate_action(act2["action_id"]):
        st, _ = call(f"/api/space/ai/actions/{act2['action_id']}/confirm", "POST", token, {})
        check("⑬b 过期确认被拒(410)", st == 410, f"实际 {st}")

    # ⑭ 完成计划后正确结束：事件流里仅 1 个 action_id（同动作会发两个兼容事件）
    conf_ids = {e.get("action_id") for e in events
                if e.get("type") in ("action_required", "action_confirmation_required")}
    check("⑭ 一次请求仅 1 个 action_id", len(conf_ids) == 1, str(conf_ids))

    # ⑮ P0 只读工具仍正常（用新会话，避免历史消息触发 mock 场景）
    st, conv4 = call("/api/space/ai/conversations", "POST", token, {"title": "P2.1 只读回归"})
    events3 = chat(token, conv4["id"], "我还有哪些待办")
    tools3 = [e.get("name") for e in events3 if e.get("type") == "tool_call"]
    check("⑮ 只读工具仍可调用（list_todos）", "list_todos" in tools3, str(tools3))

    # ⑯ P1 create_project_with_todos 仍可用
    st, conv3 = call("/api/space/ai/conversations", "POST", token, {"title": "P2.1 P1回归"})
    events4 = chat(token, conv3["id"], "完整场景")
    act4 = next((e for e in events4
                 if e.get("type") in ("action_required", "action_confirmation_required")), None)
    check("⑯ P1 create_project_with_todos 仍可用", act4 is not None and act4.get("tool") == "create_project_with_todos",
          str(act4)[:120])

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
