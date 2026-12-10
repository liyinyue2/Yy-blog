"""S3 增量7 AI 工作流：步骤校验、顺序执行、调度到期契约测试（进程内）。

覆盖：migrate 幂等、步骤校验（暴露集/类型/参数/note）、stop_on_error 语义
（failed/partial/skipped）、运行历史、调度 set/due/enabled、删除级联、
HTTP 401 与登录后 CRUD 往返、静态路由先于 /{flow_id} 注册。
自带隔离 + 真实库硬闸门（照抄 test_s3_calendar.py 模式）。

    .venv/Scripts/python.exe tests/test_s3_flows.py
"""
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_TMP = Path(tempfile.mkdtemp(prefix="s3-flows-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))

sys.path.insert(0, str(REPO))

from app.core.config import settings                        # noqa: E402

if str(settings.DATABASE_DIR.resolve()).startswith(str((REPO / "data").resolve())):
    print("FATAL: DATABASE_DIR 落在仓库 data/ 内，拒绝执行")
    sys.exit(2)

from app.core.database import db                            # noqa: E402
from app.scripts.migrate_v2 import run as migrate           # noqa: E402
from app.scripts import init_admin                          # noqa: E402
from app.modules.flows import service                       # noqa: E402

PASS = 0
FAIL = 0

def ok(cond, label):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL: {label}")

db.init()
migrate(quiet=True)
migrate(quiet=True)                      # 幂等
ok(True, "migrate 幂等")

STEPS = [{"kind": "tool", "tool_name": "list_todos", "args": {}},
         {"kind": "note", "note": "检查待办"}]

# ---------- 步骤校验 ----------
flow = service.create_flow("晨检", STEPS)
ok(flow["id"] > 0 and len(flow["steps"]) == 2, "create 往返")
ok(flow["stop_on_error"] is True, "默认 stop_on_error")
try:
    service.create_flow("晨检", STEPS)
    ok(False, "重名应报错")
except ValueError:
    ok(True, "重名 422")
for steps, label in [
    ([], "空步骤"),
    ([{"kind": "tool", "tool_name": "no_such_tool", "args": {}}], "未知工具"),
    ([{"kind": "magic", "note": "x"}], "未知类型"),
    ([{"kind": "note", "note": ""}], "空 note"),
    ([{"kind": "tool", "tool_name": "list_todos", "args": "x"}], "args 非对象"),
]:
    try:
        service.create_flow("坏-" + label, steps)
        ok(False, label + " 应报错")
    except ValueError:
        ok(True, label + " 422")
try:
    service.update_flow(flow["id"], "晨检改", [{"kind": "note", "note": "ok"}], False)
    ok(service.get_flow(flow["id"])["steps"][0]["kind"] == "note", "update 往返")
except ValueError:
    ok(False, "update 不应报错")

# ---------- 顺序执行 ----------
run = service.run_flow(service.create_flow("晨检跑", STEPS)["id"])
ok(run["status"] == "ok" and len(run["steps"]) == 2, "run ok")
ok(run["steps"][0]["ok"] is True and run["steps"][1]["ok"] is True, "两步皆 ok")
ok(len(service.list_runs(run["flow_id"])) >= 1, "运行历史")

BAD = [{"kind": "tool", "tool_name": "list_todos", "args": {"project_id": "abc"}},
       {"kind": "note", "note": "后步"}]
f_stop = service.create_flow("停机", BAD)
r_stop = service.run_flow(f_stop["id"])
ok(r_stop["status"] == "failed", "stop_on_error 首败即停 → failed")
ok(r_stop["steps"][1]["skipped"] is True, "后步标记 skipped")
f_cont = service.create_flow("续跑", BAD)
service.update_flow(f_cont["id"], "续跑", BAD, False)
r_cont = service.run_flow(f_cont["id"])
ok(r_cont["status"] == "partial" and r_cont["steps"][1]["skipped"] is False, "stop=0 → partial 续跑")
try:
    service.run_flow(999999)
    ok(False, "不存在流程应 404")
except KeyError:
    ok(True, "run 不存在 404")

# ---------- 调度 ----------
sched = service.set_schedule(flow["id"], 60, True)
ok(sched["next_run_at"] != "", "set schedule 有 next_run")
past = datetime.now() - timedelta(minutes=5)
future = datetime.now() + timedelta(minutes=61)
executed = service.run_due_schedules(future)
ok(len(executed) == 1 and executed[0]["flow_id"] == flow["id"], "到期执行一次")
sched2 = service.get_schedule(flow["id"])
ok(sched2["next_run_at"] > future.strftime("%Y-%m-%d %H:%M:%S"), "next_run 已推进")
ok(len(service.run_due_schedules(past)) == 0, "未到期不执行")
service.set_schedule(flow["id"], 60, False)
ok(service.run_due_schedules(datetime.now() + timedelta(days=1)) == [], "enabled=0 不执行")
try:
    service.set_schedule(999999, 10, True)
    ok(False, "调度不存在流程应 404")
except KeyError:
    ok(True, "调度 404")
try:
    service.set_schedule(flow["id"], 0, True)
    ok(False, "间隔 0 应报错")
except ValueError:
    ok(True, "间隔下限 422")

# ---------- HTTP ----------
from fastapi.testclient import TestClient                   # noqa: E402
from app.main import app                                    # noqa: E402

from app.modules.flows.router import router as flows_router      # noqa: E402
paths = [r.path for r in flows_router.routes]
ok(paths.index("/api/space/ai/flows/runs") < paths.index("/api/space/ai/flows/{flow_id}"),
   "静态路由先于参数路由")
client = TestClient(app)
for method, url in [("get", "/api/space/ai/flows"), ("post", "/api/space/ai/flows"),
                    ("get", "/api/space/ai/flows/runs"), ("get", "/api/space/ai/flows/schedules"),
                    ("post", "/api/space/ai/flows/1/run"), ("put", "/api/space/ai/flows/schedules/1")]:
    resp = client.request(method, url, json={} if method in ("post", "put") else None)
    ok(resp.status_code == 401, f"{method.upper()} {url} 未登录 401")

init_admin.main()
login = client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
ok(login.status_code == 200, "登录成功")
token = login.json().get("access_token") or login.json().get("token") or ""
ok(bool(token), "拿到令牌")
head = {"Authorization": f"Bearer {token}"}
resp = client.post("/api/space/ai/flows", json={"name": "HTTP流", "steps": STEPS}, headers=head)
ok(resp.status_code == 200 and resp.json()["item"]["id"] > 0, "HTTP create")
fid = resp.json()["item"]["id"]
ok(client.get("/api/space/ai/flows", headers=head).json()["items"][-1]["name"] == "HTTP流", "HTTP list")
resp = client.post(f"/api/space/ai/flows/{fid}/run", headers=head)
ok(resp.status_code == 200 and resp.json()["item"]["status"] == "ok", "HTTP run")
resp = client.put(f"/api/space/ai/flows/schedules/{fid}", json={"interval_minutes": 30, "enabled": True}, headers=head)
ok(resp.status_code == 200, "HTTP schedule upsert")
ok(any(s["flow_id"] == fid for s in client.get("/api/space/ai/flows/schedules", headers=head).json()["items"]), "HTTP schedule list")
resp = client.delete(f"/api/space/ai/flows/{fid}", headers=head)
ok(resp.status_code == 200 and resp.json()["deleted"] is True, "HTTP delete")
ok(client.get(f"/api/space/ai/flows/{fid}", headers=head).status_code == 404, "删除后 404")
ok(service.delete_flow(flow["id"]) is True, "service delete 级联")
ok(service.list_schedules() == [], "级联清调度")

print(f"通过 {PASS} / 失败 {FAIL}")
sys.exit(1 if FAIL else 0)
