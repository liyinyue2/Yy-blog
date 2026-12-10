"""S3 增量6 智能体角色（persona）契约测试（进程内）。

覆盖：CRUD 往返、重名/空名/未知工具 422 语义、effective_tools 交集口径、
会话指派与删除重置、HTTP 401/200/422/404、迁移幂等。
自带隔离 + 真实库硬闸门（照抄 test_s3_calendar.py 模式）。

    .venv/Scripts/python.exe tests/test_s3_personas.py
"""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_TMP = Path(tempfile.mkdtemp(prefix="s3-persona-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))
os.environ.setdefault("AGENT_TOOL_ALLOWLIST", "list_todos,create_todo,update_todo")

sys.path.insert(0, str(REPO))

from app.core.config import settings                        # noqa: E402

if str(settings.DATABASE_DIR.resolve()).startswith(str((REPO / "data").resolve())):
    print("FATAL: DATABASE_DIR 落在仓库 data/ 内，拒绝执行")
    sys.exit(2)

from app.core.database import db                            # noqa: E402
from app.core import security                               # noqa: E402
from app.scripts.migrate_v2 import run as migrate           # noqa: E402
from app.modules.ai import personas                         # noqa: E402
from app.modules.ai.tools.registry import registry          # noqa: E402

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
migrate(quiet=True)   # 幂等
ok(True, "migrate 重复执行不报错")

names = registry.names()
ok(set(names) == {"list_todos", "create_todo", "update_todo"}, f"registry 暴露集={names}")

# ---------- service ----------
p1 = personas.create_persona("周报写手", "你是周报助手，语气克制。", "list_todos")
ok(p1["id"] and p1["tool_allowlist"] == "list_todos", "create 往返+allowlist 规范化")
p2 = personas.create_persona("杂务", "", "")
ok(p2["tool_allowlist"] == "", "空 allowlist 存空串")
for kwargs, label in [
    ({"name": ""}, "空名"),
    ({"name": "周报写手"}, "重名"),
    ({"name": "x", "tool_allowlist": "delete_everything"}, "未知工具"),
]:
    try:
        personas.create_persona(**kwargs)
        ok(False, label + " 应报错")
    except ValueError:
        ok(True, label + " 报错")
p3 = personas.update_persona(p1["id"], system_prompt="更克制", tool_allowlist="list_todos,create_todo,list_todos")
ok(p3["system_prompt"] == "更克制" and p3["tool_allowlist"] == "list_todos,create_todo", "update 去重保序")
try:
    personas.update_persona(p2["id"], name="周报写手")
    ok(False, "改名撞名应报错")
except ValueError:
    ok(True, "改名撞名报错")

ok(personas.effective_tools(p3) == [x for x in names if x in {"list_todos", "create_todo"}], "effective_tools 交集保暴露序")
ok(personas.effective_tools(p2) == list(names), "空 allowlist = 全部暴露")
conn = db.conn()
conn.execute("INSERT INTO ai_personas (name, system_prompt, tool_allowlist) VALUES ('脏行', '', 'list_todos,ghost')")
conn.commit()
dirty = personas.get_persona(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
ok(personas.effective_tools(dirty) == ["list_todos"], "DB 脏 allowlist 交集时 ghost 被剔")

cid = conn.execute("INSERT INTO ai_conversations (title) VALUES ('t')").lastrowid
personas.assign_persona(cid, p1["id"])
ok(conn.execute("SELECT persona_id FROM ai_conversations WHERE id = ?", (cid,)).fetchone()["persona_id"] == p1["id"], "指派落库")
try:
    personas.assign_persona(cid, 9999)
    ok(False, "指派不存在角色应报错")
except KeyError:
    ok(True, "指派不存在角色报错")
try:
    personas.assign_persona(9999, p1["id"])
    ok(False, "指派不存在会话应报错")
except KeyError:
    ok(True, "指派不存在会话报错")
personas.delete_persona(p1["id"])
ok(conn.execute("SELECT persona_id FROM ai_conversations WHERE id = ?", (cid,)).fetchone()["persona_id"] == 0, "删角色重置会话")
ok(len(personas.list_personas()) == 2, "list 剩 2 条（p2+脏行）")

# ---------- HTTP ----------
from fastapi.testclient import TestClient                   # noqa: E402
from app.main import app                                    # noqa: E402

conn.execute("INSERT INTO users (username, password_hash, role, created_at) VALUES ('admin', ?, 'admin', datetime('now'))",
             (security.hash_password("admin"),))
conn.commit()
client = TestClient(app)
r = client.get("/api/space/ai/personas")
ok(r.status_code == 401, "未登录 401")
tok = client.post("/api/auth/login", json={"username": "admin", "password": "admin"}).json()["access_token"]
H = {"Authorization": "Bearer " + tok}
r = client.get("/api/space/ai/personas", headers=H)
ok(r.status_code == 200 and len(r.json()) == 2, "登录列表 200")
r = client.post("/api/space/ai/personas", headers=H, json={"name": "x", "tool_allowlist": "ghost"})
ok(r.status_code == 422, "未知工具 422")
r = client.put("/api/space/ai/personas/9999", headers=H, json={"name": "y"})
ok(r.status_code == 404, "改不存在 404")
r = client.delete("/api/space/ai/personas/9999", headers=H)
ok(r.status_code == 404, "删不存在 404")
r = client.put(f"/api/space/ai/conversations/{cid}/persona", headers=H, json={"persona_id": p2["id"]})
ok(r.status_code == 200 and r.json()["persona_id"] == p2["id"], "会话指派 200")
r = client.put(f"/api/space/ai/conversations/{cid}/persona", headers=H, json={"persona_id": 9999})
ok(r.status_code == 404, "指派不存在角色 404")
lst = client.get("/api/space/ai/conversations", headers=H).json()
ok(any(c["id"] == cid and c["persona_id"] == p2["id"] for c in lst), "会话列表带 persona_id")

print(f"结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
