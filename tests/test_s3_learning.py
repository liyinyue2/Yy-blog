"""S3 学习记录：CRUD + 统计契约测试（进程内，不访问网络）。

覆盖：CRUD 往返、topic 过滤、统计口径（count/total/week/active_days/series/top_topics）、
非法输入 422、未登录 401、404。自带隔离 + 真实库硬闸门（照抄 test_s3_calendar.py 模式）。

    .venv/Scripts/python.exe tests/test_s3_learning.py
"""
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_TMP = Path(tempfile.mkdtemp(prefix="s3-learn-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))

sys.path.insert(0, str(REPO))

from app.core.config import settings                        # noqa: E402

if str(settings.DATABASE_DIR.resolve()).startswith(str((REPO / "data").resolve())):
    print("FATAL: DATABASE_DIR 落在仓库 data/ 内，拒绝执行")
    sys.exit(2)

from app.core.database import db                            # noqa: E402
from app.core import security                               # noqa: E402
from app.scripts.migrate_v2 import run as migrate           # noqa: E402
from app.modules.learning import service                    # noqa: E402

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
def iso(d):
    return d.isoformat()

# ---------- service CRUD + 统计 ----------
r1 = service.create_record({"title": "线性代数", "minutes": 30, "topic": "数学", "note": "第 3 章", "record_date": iso(today)})
r2 = service.create_record({"title": "线性代数", "minutes": 45, "topic": "数学", "note": "", "record_date": iso(today - dt.timedelta(days=1))})
r3 = service.create_record({"title": "英语单词", "minutes": 20, "topic": "语言", "note": "", "record_date": iso(today - dt.timedelta(days=2))})
r4 = service.create_record({"title": "跑步", "minutes": 60, "topic": "身体", "note": "", "record_date": iso(today - dt.timedelta(days=10))})
ok(r1["id"] and r4["title"] == "跑步", "create_record 往返")

lst = service.list_records()
ok(len(lst) == 4 and lst[0]["record_date"] >= lst[-1]["record_date"], "list_records 按日倒序")
ok(len(service.list_records(topic="数学")) == 2, "topic 过滤")

up = service.update_record(r1["id"], {"minutes": 50})
ok(up["minutes"] == 50 and up["title"] == "线性代数", "update 只改传入字段")
ok(service.delete_record(r4["id"]) is True and service.delete_record(r4["id"]) is False, "delete 幂等语义")

st = service.stats(days=14)
rows = service.list_records()
ok(st["count"] == 3, "stats.count")
ok(st["total_minutes"] == 115, "stats.total_minutes")
ok(st["active_days"] == 3, "stats.active_days")
ok(len(st["series"]) == 14, "series 长度")
win = {r["record_date"]: r["minutes"] for r in rows}
ok(sum(s["minutes"] for s in st["series"]) == sum(win.get(iso(today - dt.timedelta(days=i)), 0) for i in range(14)),
   "series 与列表口径一致")
monday = today - dt.timedelta(days=today.weekday())
exp_week = sum(r["minutes"] for r in rows if r["record_date"] >= monday.isoformat())
ok(st["week_minutes"] == exp_week, "week_minutes 周一起算")
ok(st["top_topics"][0]["topic"] == "数学" and st["top_topics"][0]["minutes"] == 95, "top_topics 按分钟排序")
ok(service.update_record(99999, {"minutes": 1}) is None, "update 不存在返回 None")

# ---------- HTTP 层 ----------
from fastapi.testclient import TestClient                   # noqa: E402
from app.main import app                                    # noqa: E402

conn = db.conn()
conn.execute("INSERT INTO users (username, password_hash, role, created_at) "
             "VALUES ('t', 'x', 'admin', datetime('now','localtime'))")
conn.commit()
token = security.create_access_token({"username": "t", "role": "admin"})
H = {"Authorization": f"Bearer {token}"}
client = TestClient(app)

r = client.get("/api/learning/records")
ok(r.status_code == 401, "未登录 401")
r = client.get("/api/learning/records", headers=H)
ok(r.status_code == 200 and isinstance(r.json(), list), "登录 GET 列表")
r = client.get("/api/learning/stats", headers=H)
ok(r.status_code == 200 and r.json()["count"] == 3, "GET stats")
r = client.post("/api/learning/records", headers=H,
                json={"title": "新记录", "minutes": 25, "topic": "", "note": "", "record_date": ""})
ok(r.status_code == 200 and r.json()["record_date"] == iso(today), "POST 缺省日期=今天")
nid = r.json()["id"]
r = client.post("/api/learning/records", headers=H,
                json={"title": "", "minutes": 10, "topic": "", "note": "", "record_date": ""})
ok(r.status_code == 422, "空标题 422")
r = client.post("/api/learning/records", headers=H,
                json={"title": "坏", "minutes": 2000, "topic": "", "note": "", "record_date": ""})
ok(r.status_code == 422, "超界分钟 422")
r = client.post("/api/learning/records", headers=H,
                json={"title": "坏", "minutes": 10, "topic": "", "note": "", "record_date": "2026-02-30"})
ok(r.status_code == 422, "非法日期 422")
r = client.put(f"/api/learning/records/{nid}", headers=H,
               json={"title": "新记录改", "minutes": 30, "topic": "杂", "note": "", "record_date": iso(today)})
ok(r.status_code == 200 and r.json()["topic"] == "杂", "PUT 生效")
r = client.put("/api/learning/records/99999", headers=H,
               json={"title": "x", "minutes": 1, "topic": "", "note": "", "record_date": ""})
ok(r.status_code == 404, "PUT 不存在 404")
r = client.delete(f"/api/learning/records/{nid}", headers=H)
ok(r.status_code == 200, "DELETE 200")
r = client.delete(f"/api/learning/records/{nid}", headers=H)
ok(r.status_code == 404, "重复 DELETE 404")

print(f"通过 {PASS} / 失败 {FAIL}")
sys.exit(1 if FAIL else 0)
