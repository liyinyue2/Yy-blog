"""S3 计划操作：详情页勾选 + 阶段批量调期 契约测试（进程内）。

覆盖：toggle_task（completed_at 只写一次 / 取消清空 / 跨项目 False）、
reschedule_phase（set 全改未完成任务、shift 平移且无截止日跳过、已完成不动、
非法 mode/due/days 报错、跨项目 404）、HTTP 401/200/404/422。
自带隔离 + 真实库硬闸门（照抄 test_s3_calendar.py 模式）。

    .venv/Scripts/python.exe tests/test_s3_plan_ops.py
"""
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_TMP = Path(tempfile.mkdtemp(prefix="s3-planops-"))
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
from app.modules.plans import service                       # noqa: E402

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

today = dt.date.today()
iso = lambda d: d.isoformat()

conn = db.conn()
conn.execute("INSERT INTO workspace.plan_phases (project_id, name, sort_order) VALUES (7, '阶段一', 1)")
ph_id = conn.execute("SELECT id FROM workspace.plan_phases WHERE project_id = 7").fetchone()["id"]
conn.execute("INSERT INTO workspace.plan_phases (project_id, name, sort_order) VALUES (8, '别项目阶段', 1)")
ph_other = conn.execute("SELECT id FROM workspace.plan_phases WHERE project_id = 8").fetchone()["id"]

def add_todo(title, due, done=0, phase=ph_id, project=7):
    conn.execute("INSERT INTO workspace.todos (content, done, due, priority, project_id, phase_id, created_at)"
                 " VALUES (?, ?, ?, 0, ?, ?, ?)", (title, done, due, project, phase, iso(today)))
    conn.commit()
    return conn.execute("SELECT id FROM workspace.todos WHERE content = ?", (title,)).fetchone()["id"]

t1 = add_todo("任务一", iso(today))
t2 = add_todo("任务二", iso(today + dt.timedelta(days=2)))
t3 = add_todo("任务三无截止", "")
t4 = add_todo("任务四已完成", iso(today), done=1)
t_foreign = add_todo("外项目任务", iso(today), project=8, phase=ph_other)

# ---------- toggle ----------
ok(service.toggle_task(7, t1, True), "toggle 0→1")
row = conn.execute("SELECT done, completed_at FROM workspace.todos WHERE id = ?", (t1,)).fetchone()
ok(row["done"] == 1 and row["completed_at"], "完成写 completed_at")
first = row["completed_at"]
ok(service.toggle_task(7, t1, False), "toggle 1→0")
row = conn.execute("SELECT done, completed_at FROM workspace.todos WHERE id = ?", (t1,)).fetchone()
ok(row["done"] == 0 and row["completed_at"] == "", "取消清空 completed_at")
ok(service.toggle_task(7, t1, True), "再完成")
row = conn.execute("SELECT completed_at FROM workspace.todos WHERE id = ?", (t1,)).fetchone()
ok(row["completed_at"] == first, "重复完成保留原 completed_at")
ok(not service.toggle_task(7, t_foreign, True), "跨项目 toggle 拒绝")
ok(not service.toggle_task(7, 999999, True), "不存在任务返回 False")

# ---------- reschedule set ----------
out = service.reschedule_phase(7, ph_id, "set", due=iso(today + dt.timedelta(days=5)))
ok(out["updated"] == 2 and out["skipped"] == 0, "set 改 2 条未完成任务（任务一已完成不动")
dues = {r["content"]: r["due"] for r in conn.execute("SELECT content, due FROM workspace.todos WHERE project_id = 7")}
ok(all(dues[k] == iso(today + dt.timedelta(days=5)) for k in ("任务二", "任务三无截止")), "set 后未完成任务截止日统一")
done_due = conn.execute("SELECT due FROM workspace.todos WHERE id = ?", (t4,)).fetchone()["due"]
ok(done_due == iso(today), "已完成任务截止日不动")

# ---------- reschedule shift ----------
out = service.reschedule_phase(7, ph_id, "shift", days=3)
ok(out["updated"] == 2 and out["skipped"] == 0, "shift 平移 2 条未完成任务")
# 任务三无截止日在 set 之后已有 due，故 skipped=0；另建一条无截止日任务验证 skip
t5 = add_todo("任务五无截止", "")
out = service.reschedule_phase(7, ph_id, "shift", days=-1)
ok(out["skipped"] == 1, "shift 跳过无截止日任务")
dues = {r["content"]: r["due"] for r in conn.execute("SELECT content, due FROM workspace.todos WHERE project_id = 7")}
ok(dues["任务二"] == iso(today + dt.timedelta(days=7)), "shift 负数回拨")

# ---------- 报错路径 ----------
for kwargs, label in [
    ({"mode": "nope"}, "非法 mode"),
    ({"mode": "set", "due": "2026-13-99"}, "非法 due"),
    ({"mode": "shift", "days": 400}, "days 超界"),
]:
    try:
        service.reschedule_phase(7, ph_id, **kwargs)
        ok(False, label + " 应报错")
    except (ValueError, KeyError):
        ok(True, label + " 报错")
try:
    service.reschedule_phase(7, ph_other, "set", due=iso(today))
    ok(False, "跨项目阶段应 KeyError")
except KeyError:
    ok(True, "跨项目阶段 KeyError")

# ---------- HTTP ----------
from fastapi.testclient import TestClient                   # noqa: E402
from app.main import app                                    # noqa: E402

conn.execute("INSERT INTO users (username, password_hash, role, created_at) VALUES ('admin', ?, 'admin', ?)",
             (settings.PASSWORD_SCHEME if hasattr(settings, "PASSWORD_SCHEME") else "x", iso(today)))
conn.commit()
import app.core.security as security
conn.execute("UPDATE users SET password_hash = ? WHERE username = 'admin'",
             (security.hash_password("admin"),))
conn.commit()

client = TestClient(app)
r = client.post(f"/api/space/plans/7/phases/{ph_id}/reschedule", json={"mode": "set", "due": iso(today)})
ok(r.status_code == 401, "未登录 401")
r = client.post(f"/api/space/plans/7/tasks/{t1}/toggle", json={"done": True})
ok(r.status_code == 401, "toggle 未登录 401")
tok = client.post("/api/auth/login", json={"username": "admin", "password": "admin"}).json()["access_token"]
H = {"Authorization": "Bearer " + tok}
r = client.post(f"/api/space/plans/7/tasks/{t_foreign}/toggle", headers=H, json={"done": True})
ok(r.status_code == 404, "跨项目任务 404")
r = client.post(f"/api/space/plans/7/phases/{ph_other}/reschedule", headers=H, json={"mode": "set", "due": iso(today)})
ok(r.status_code == 404, "跨项目阶段 404")
r = client.post(f"/api/space/plans/7/phases/{ph_id}/reschedule", headers=H, json={"mode": "bad"})
ok(r.status_code == 422, "非法 mode 422")
r = client.post(f"/api/space/plans/7/phases/{ph_id}/reschedule", headers=H, json={"mode": "set", "due": "x"})
ok(r.status_code == 422, "非法 due 422")
r = client.post(f"/api/space/plans/7/tasks/{t2}/toggle", headers=H, json={"done": True})
ok(r.status_code == 200 and r.json()["ok"], "toggle 200")

print(f"结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
