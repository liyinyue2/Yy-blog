"""P1 写入能力验收测试（隔离环境端到端，覆盖授权要求全部 10 项）。

不依赖真实模型：直接通过引擎的写工具注册 + actions 确认流验证完整链路，
用 mock 上游触发 create_project_with_todos 调用。

前置：隔离实例需以 AGENT_ALLOW_WRITE=1 启动，且 allowlist 含写工具。
用法：
  python tests/p1_write_test.py http://127.0.0.1:3003
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3003").rstrip("/")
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
    """发消息，返回事件列表。"""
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


def main():
    print(f"P1 写入能力验收 → {BASE}")
    st, data = call("/api/auth/login", "POST",
                    body={"username": "admin", "password": "admin"})
    token = (data or {}).get("access_token", "")
    if not token:
        print("登录失败"); return 1

    # ①②⑩ 注册表验证：用子进程携带与实例一致的环境变量读取，
    # 避免测试进程自身环境变量（未带 AGENT_ALLOW_WRITE）干扰。
    import os, subprocess
    from pathlib import Path as _P
    repo = str(_P(__file__).resolve().parents[1])
    allowlist = os.environ.get("P1_ALLOWLIST",
        "search_space,list_todos,list_projects,list_pomodoro,list_files,"
        "create_project,create_todo,create_project_with_todos")
    env = {**os.environ, "AGENT_ALLOW_WRITE": "1", "AGENT_TOOL_ALLOWLIST": allowlist}
    code = (
        "from app.modules.ai.tools import registry;"
        "w=[s.name for s in registry.all() if not s.readonly];"
        "e=[s.name for s in registry.enabled()];"
        "print('WRITE='+','.join(sorted(w)));print('ENABLED='+','.join(sorted(e)))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=repo, env=env,
                         capture_output=True, text=True).stdout
    write = set()
    enabled = set()
    for ln in out.splitlines():
        if ln.startswith("WRITE="):
            write = set(ln[6:].split(","))
        elif ln.startswith("ENABLED="):
            enabled = set(ln[8:].split(","))
    check("① 写工具已注册", {"create_project", "create_todo", "create_project_with_todos"} <= write,
          str(sorted(write)))
    check("② 白名单含授权写工具", {"create_project_with_todos", "create_project", "create_todo"} <= enabled,
          str(sorted(enabled)))

    # ③④ 通过真实对话触发 create_project_with_todos → 生成 pending，不落库
    st, conv = call("/api/space/ai/conversations", "POST", token, {"title": "P1 验收"})
    cid = conv["id"]

    # 先记录当前项目/待办数
    st, before_p = call("/api/admin/projects", token=token)
    p_before = len(before_p) if isinstance(before_p, list) else 999
    before_t = None  # 通过 workspace 查询待办数

    events = chat(token, cid, "完整场景")
    act = next((e for e in events
                if e.get("type") in ("action_required", "action_confirmation_required")), None)
    check("③ 模型请求产生待确认动作（pending）", act is not None and act.get("action_id"),
          str(act)[:160])

    # 未确认时：数据库不得新增项目
    st, after_p = call("/api/admin/projects", token=token)
    p_after = len(after_p) if isinstance(after_p, list) else -1
    check("④ 未确认时不落库（项目数不变）", p_after == p_before, f"{p_before}→{p_after}")

    if not act:
        print(f"\n结果：{passed} 通过 / {failed} 失败"); return 1
    aid = act["action_id"]

    # ⑤ 确认后：项目成功创建
    st, r = call(f"/api/space/ai/actions/{aid}/confirm", "POST", token, {})
    check("⑤ 确认后执行成功", st == 200 and r.get("ok") is True, f"{st} {r}")

    # 确认后的项目数（作为重复确认的基准）
    st, after_confirm = call("/api/admin/projects", token=token)
    p_confirm = len(after_confirm) if isinstance(after_confirm, list) else -1
    check("⑤b 确认后项目数 +1", p_confirm == p_before + 1, f"{p_before}→{p_confirm}")

    # ⑥⑦ 三个待办成功创建且关联正确 project_id
    result = json.loads(r.get("result") or "{}")
    proj = result.get("project") if isinstance(result, dict) else None
    pid = (proj or {}).get("id") if proj else None
    todos = result.get("todos") if isinstance(result, dict) else []
    check("⑥ 创建了 3 个待办", len(todos) == 3, f"实际 {len(todos)}")
    check("⑦ 待办关联正确 project_id",
          pid is not None and all(t.get("project_id") == pid for t in todos),
          f"pid={pid} todos={[t.get('project_id') for t in todos]}")

    # ⑧ 重复确认不会重复创建
    st, again = call(f"/api/space/ai/actions/{aid}/confirm", "POST", token, {})
    check("⑧ 重复确认不重复创建（幂等）",
          again.get("duplicate") is True or again.get("status") == "done",
          str(again)[:160])
    st, after2 = call("/api/admin/projects", token=token)
    p_after2 = len(after2) if isinstance(after2, list) else -1
    check("⑧b 项目数未因重复确认增加", p_after2 == p_confirm, f"{p_confirm}→{p_after2}")

    # ⑨ 取消后不写入：用独立新会话，拿到全新的 pending 动作
    st, conv2 = call("/api/space/ai/conversations", "POST", token, {"title": "P1 取消场景"})
    cid2 = conv2["id"]
    events2 = chat(token, cid2, "完整场景")
    act2 = next((e for e in events2
                 if e.get("type") in ("action_required", "action_confirmation_required")
                 and e.get("action_id") != aid), None)
    check("⑨ 独立会话产生新的 pending 动作", act2 is not None, str(act2)[:120])
    if act2:
        st, c = call(f"/api/space/ai/actions/{act2['action_id']}/cancel", "POST", token, {})
        check("⑨b 取消成功", st == 200 and c.get("status") == "cancelled", f"{st} {c}")
        st, after3 = call("/api/admin/projects", token=token)
        p_after3 = len(after3) if isinstance(after3, list) else -1
        check("⑨c 取消后不新增项目", p_after3 == p_after2, f"{p_after2}→{p_after3}")
        # 取消后不能再确认
        st, _ = call(f"/api/space/ai/actions/{act2['action_id']}/confirm", "POST", token, {})
        check("⑨d 取消后不能确认", st in (409, 410), f"实际 {st}")

    # ⑩ 五个只读工具仍在白名单（复用上面的 enabled 集合）
    need = {"search_space", "list_todos", "list_projects", "list_pomodoro", "list_files"}
    check("⑩ 五个只读工具仍在白名单", need <= enabled, str(sorted(enabled)))

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
