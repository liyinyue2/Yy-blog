"""P3.0 · 主动消息同文去重（隔离库）。

背景：`inject_proactive` 只按 `event_id` 幂等。调度器对同一段提醒可能
反复生成事件（每次 event_id 不同），于是对话流里堆出多条一模一样的
「主动」消息——真实库里出现过 5 条相同文案，间隔 10 分钟。

期望：90 分钟内同一 conversation、同一 content 的主动消息只落一条；
后到的事件仍要 ack 掉，避免轮询重复投递。

用法：.venv/Scripts/python.exe tests/test_p30_proactive_dedupe.py
"""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="p30-dedupe-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))
os.environ["AI_CONFIG_ENCRYPTION_KEY"] = "test-master-key-0123456789abcdef"

sys.path.insert(0, str(REPO))

from app.core.config import settings                                       # noqa: E402
from app.core.database import db                                           # noqa: E402
from app.modules.ai import router as ai_router                             # noqa: E402
from app.modules.assistant import events as assistant_events              # noqa: E402
from app.scripts.migrate_v2 import run as migrate                          # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
TEXT = "我在。今天有 2 项到期，20 项待办还没动。"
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


class FakeRequest:
    class _Client:
        host = "127.0.0.1"

    client = _Client()
    headers = {}


def main() -> int:
    _real = (REPO / "data").resolve()
    if _real in Path(settings.DATABASE_DIR).resolve().parents or \
            Path(settings.DATABASE_DIR).resolve() == _real:
        print("拒绝执行：必须在隔离库运行")
        return 2

    db.init()
    migrate(quiet=True)
    conn = db.conn()
    conn.execute("INSERT OR IGNORE INTO users (id, username, password_hash, role, created_at)"
                 " VALUES (1,'admin','x','admin', datetime('now','localtime'))")
    cur = conn.execute("INSERT INTO ai_conversations (title, created_at, updated_at)"
                       " VALUES ('去重用例', datetime('now','localtime'), datetime('now','localtime'))")
    cid = int(cur.lastrowid)
    conn.commit()

    # 打桩：任何 event_id 都返回同一段文字；ack 记录调用
    acked = []
    original_get = assistant_events.get
    original_ack = assistant_events.ack
    assistant_events.get = lambda uid, eid: {"id": eid, "text": TEXT}
    assistant_events.ack = lambda uid, eid: acked.append(eid)
    try:
        first = ai_router.inject_proactive(
            cid, ai_router.ProactiveBody(event_id=101), FakeRequest(), USER)
        second = ai_router.inject_proactive(
            cid, ai_router.ProactiveBody(event_id=102), FakeRequest(), USER)
        third = ai_router.inject_proactive(
            cid, ai_router.ProactiveBody(event_id=103), FakeRequest(), USER)
    finally:
        assistant_events.get = original_get
        assistant_events.ack = original_ack

    rows = [dict(r) for r in conn.execute(
        "SELECT id, content, origin FROM ai_messages WHERE conversation_id = ?", (cid,)).fetchall()]

    check("第一条正常落库", first["duplicate"] is False)
    check("同文不同 event_id 被判重复", second["duplicate"] is True and third["duplicate"] is True)
    check("库里只有 1 条主动消息", len(rows) == 1 and rows[0]["origin"] == "proactive",
          f"rows={len(rows)}")
    check("重复事件仍被 ack（不重复投递）", acked == [101, 102, 103], str(acked))
    check("返回的是已有消息 id",
          second["message"]["id"] == rows[0]["id"] and third["message"]["id"] == rows[0]["id"])

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
