"""S3 日程：重复规则展开与 CRUD 契约测试（进程内，不访问网络）。

覆盖：none/daily/weekly/monthly 展开、repeat_until 截断、月边界、
非法日期/规则 422、未登录 401、CRUD 往返。自带隔离 + 真实库硬闸门
（照抄 test_s3_links_pages.py 模式）。

    .venv/Scripts/python.exe tests/test_s3_calendar.py
"""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_TMP = Path(tempfile.mkdtemp(prefix="s3-cal-"))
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
from app.modules.calendar import service                    # noqa: E402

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

# ---------- service 展开 ----------
def mk(title, day, rule="none", until="", **kw):
    data = {"title": title, "day": day, "start_time": kw.get("start_time", ""),
            "end_time": "", "place": "", "note": "", "repeat_rule": rule,
            "repeat_until": until}
    return service.create_event(data, "t", "-")

one = mk("单次", "2026-03-05")
daily = mk("每日站会", "2026-03-01", "daily", start_time="09:00")
weekly = mk("周报", "2026-03-04", "weekly")          # 周三
monthly = mk("还款", "2026-03-15", "monthly")
skipper = mk("月末31", "2026-01-31", "monthly")
until_ev = mk("限期每日", "2026-03-10", "daily", until="2026-03-12")

march = service.list_month("2026-03")
days = [x["occurrence"] for x in march if x["title"] == "单次"]
ok(days == ["2026-03-05"], "none 仅当日")
d = [x["occurrence"] for x in march if x["title"] == "每日站会"]
ok(len(d) == 31 and d[0] == "2026-03-01" and d[-1] == "2026-03-31", "daily 全月 31 天")
w = [x["occurrence"] for x in march if x["title"] == "周报"]
ok(w == ["2026-03-04", "2026-03-11", "2026-03-18", "2026-03-25"], "weekly 同 weekday 4 次")
mo = [x["occurrence"] for x in march if x["title"] == "还款"]
ok(mo == ["2026-03-15"], "monthly 当月 1 次")
ok([x["occurrence"] for x in march if x["title"] == "月末31"] == ["2026-03-31"], "monthly 31 日在 3 月出现（2026-03 有 31 日）")
jan = service.list_month("2026-01")
ok([x["occurrence"] for x in jan if x["title"] == "月末31"] == ["2026-01-31"], "monthly 1 月 31 日出现")
feb = service.list_month("2026-02")
ok([x["occurrence"] for x in feb if x["title"] == "月末31"] == [], "monthly 2 月跳过 31 日")
u = [x["occurrence"] for x in march if x["title"] == "限期每日"]
ok(u == ["2026-03-10", "2026-03-11", "2026-03-12"], "repeat_until 截断")
ok(all(x["start_time"] == "09:00" for x in march if x["title"] == "每日站会"), "occurrence 携带原事件字段")
sorted_days = [x["occurrence"] for x in march]
ok(sorted_days == sorted(sorted_days), "月列表按日排序")

# ---------- CRUD ----------
eid = one["id"]
ok(service.get_event(eid)["title"] == "单次", "get_event 命中")
up = service.update_event(eid, {"title": "单次改", "day": "2026-03-06", "start_time": "",
                                "end_time": "", "place": "家", "note": "",
                                "repeat_rule": "none", "repeat_until": ""})
ok(up["title"] == "单次改" and up["day"] == "2026-03-06", "update_event 生效")
ok(service.delete_event(eid) is True, "delete_event 生效")
ok(service.get_event(eid) is None, "删除后 get 为 None")
ok(service.delete_event(99999) is False, "删除不存在返回 False")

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

r = client.get("/api/calendar/events?month=2026-03")
ok(r.status_code == 401, "未登录 401")
r = client.get("/api/calendar/events?month=2026-03", headers=H)
ok(r.status_code == 200 and r.json()["ok"] is True and isinstance(r.json()["items"], list),
   "登录 GET 信封 ok/items")
r = client.get("/api/calendar/events?month=2026-13", headers=H)
ok(r.status_code == 422, "月份 13 → 422")
r = client.post("/api/calendar/events", headers=H,
                json={"title": "体检", "day": "2026-03-09", "start_time": "08:30",
                      "end_time": "", "place": "医院", "note": "",
                      "repeat_rule": "monthly", "repeat_until": ""})
ok(r.status_code == 200, "POST 200")
new_id = r.json()["event"]["id"]
r = client.post("/api/calendar/events", headers=H,
                json={"title": "坏", "day": "2026-02-30", "start_time": "",
                      "end_time": "", "place": "", "note": "",
                      "repeat_rule": "none", "repeat_until": ""})
ok(r.status_code == 422, "非法日期 422")
r = client.post("/api/calendar/events", headers=H,
                json={"title": "坏", "day": "2026-03-01", "start_time": "",
                      "end_time": "", "place": "", "note": "",
                      "repeat_rule": "yearly", "repeat_until": ""})
ok(r.status_code == 422, "非法规则 422")
r = client.post("/api/calendar/events", headers=H,
                json={"title": "坏", "day": "2026-03-01", "start_time": "25:00",
                      "end_time": "", "place": "", "note": "",
                      "repeat_rule": "none", "repeat_until": ""})
ok(r.status_code == 422, "非法时间 422")
r = client.put(f"/api/calendar/events/{new_id}", headers=H,
               json={"title": "体检改", "day": "2026-03-09", "start_time": "09:00",
                     "end_time": "10:00", "place": "", "note": "",
                     "repeat_rule": "none", "repeat_until": ""})
ok(r.status_code == 200 and r.json()["event"]["title"] == "体检改", "PUT 生效")
r = client.put("/api/calendar/events/99999", headers=H,
               json={"title": "x", "day": "2026-03-01", "start_time": "",
                     "end_time": "", "place": "", "note": "",
                     "repeat_rule": "none", "repeat_until": ""})
ok(r.status_code == 404, "PUT 不存在 404")
r = client.delete(f"/api/calendar/events/{new_id}", headers=H)
ok(r.status_code == 200, "DELETE 200")
r = client.delete("/api/calendar/events/99999", headers=H)
ok(r.status_code == 404, "DELETE 不存在 404")

print(f"结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
