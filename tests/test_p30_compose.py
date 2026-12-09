"""P3.0 S2 · 自然语言生成与规则兜底（自建临时库，不碰真实数据）。

覆盖（对应验收 13 与 S2 完成标准 ⑥）：
1. 无模型配置 → `text_source='rule'`、文字非空、`model_calls=0`、**不打外网**；
2. 上游超时 → 仍能生成（回退规则），`trace` 含"超时"，**不重试**（上游计数 ==1）；
3. 上游成功 → `text_source='model'`，`model_calls=1`，文本被裁到 ≤80 字；
4. `model_calls` 恒 ≤1；
5. 生成文本 ≤80 字（气泡一行）；
6. 规则文案里的数字**全部**来自 payload（正则抽数字逐个核对），
   不允许出现"你有任务要处理"这种没有依据的空话；
7. 同一事件重复触发不会第二次调用模型（去重层已挡住，模型计数不变）。

用法：.venv/Scripts/python.exe tests/test_p30_compose.py
"""
import os
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="p30-compose-"))
os.environ.setdefault("DATABASE_DIR", str(_TMP / "data"))
os.environ.setdefault("LOG_DIR", str(_TMP / "logs"))
os.environ.setdefault("UPLOAD_DIR", str(_TMP / "uploads"))
os.environ["AI_CONFIG_ENCRYPTION_KEY"] = "test-master-key-0123456789abcdef"
for _key in ("AI_BASE_URL", "AI_API_KEY", "AI_MODEL"):
    os.environ.pop(_key, None)

sys.path.insert(0, str(REPO))

from app.core.config import settings                                       # noqa: E402


# ---------- 硬闸门：真实库一律拒绝执行 ----------
_REAL_DATA = (REPO / "data").resolve()


def _resolve_variants(p: Path) -> list:
    out = []
    for base in (Path.cwd(), REPO):
        cand = (p if p.is_absolute() else base / p).resolve()
        if cand not in out:
            out.append(cand)
    return out


def _guard_real_database() -> None:
    for cand in _resolve_variants(Path(settings.DATABASE_DIR)):
        if cand == _REAL_DATA or _REAL_DATA in cand.parents:
            print("拒绝执行：该用例会写入 assistant_events，必须在隔离库运行。")
            print(f"  生效的 DATABASE_DIR = {settings.DATABASE_DIR}（解析为 {cand}）")
            print(f"  真实库目录         = {_REAL_DATA}")
            sys.exit(2)


_guard_real_database()

from app.core.database import db                                           # noqa: E402
from app.modules.ai import analyst                                          # noqa: E402
from app.modules.assistant import compose, events                           # noqa: E402
from app.scripts.migrate_v2 import run as migrate                           # noqa: E402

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


# ---------- 假上游：只替换 transport，不新建第二套客户端 ----------

class FakeCfg:
    base_url = "http://stub.invalid/v1"
    model = "stub-model"
    api_key = ""


def patch_analyst(post, cfg=None):
    """替换 analyst 的 `_cfg` 与 `_post`（唯一允许的"假上游"方式）。"""
    analyst._cfg = (lambda: (cfg if cfg is not None else FakeCfg()))
    analyst._post = post


def restore_analyst(orig_cfg, orig_post):
    analyst._cfg = orig_cfg
    analyst._post = orig_post


CASES = {
    "greeting": {"open_todos": 4, "due_today": 2},
    "daily_brief": {"open_todos": 7, "due_today": 3, "overdue": 1, "top_alert": "2 项任务逾期"},
    "todo_insight": {"open_todos": 5, "due_today": 2, "overdue": 1},
    "project_insight": {"project_id": 9, "name": "网络运维", "total": 20, "done": 12,
                        "overdue": 3, "rate": 60},
    "note_insight": {"notes": 18, "latest_title": "索引为什么快"},
    "focus_insight": {"days": 7, "minutes": 145, "sessions": 6, "today_minutes": 25},
    "task_done": {"todo_id": 3, "content": "写事件地基", "priority": 1, "done_today": 4},
    "project_risk": {"project_id": 9, "project": "网络运维", "gap_count": 3,
                     "title": "3 项任务已逾期", "level": "high"},
    "weekly_ready": {"week_start": "2026-11-30", "due": 9, "due_done": 6,
                     "completion_rate": 67, "focus_minutes": 300},
    "focus_done": {"session_id": 4, "minutes": 25, "label": "写代码", "today_minutes": 50},
    "task_due_soon": {"count": 3, "min_days": 1, "content": "交周报"},
    "task_overdue": {"count": 2, "max_days": 6, "content": "交周报"},
}


def numbers_of(text: str) -> set:
    return set(re.findall(r"\d+", text or ""))


def payload_numbers(payload) -> set:
    found: set = set()

    def walk(node):
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                walk(value)
        elif isinstance(node, bool):
            return
        elif isinstance(node, (int, float)):
            found.add(str(int(node)))
        elif isinstance(node, str):
            found.update(re.findall(r"\d+", node))

    walk(payload)
    return found


def main() -> int:
    db.init()
    migrate(quiet=True)
    db.conn().execute(
        "INSERT OR IGNORE INTO users (id, username, password_hash, role, created_at)"
        " VALUES (1,'admin','x','admin', datetime('now','localtime'))")
    db.conn().commit()

    orig_cfg, orig_post = analyst._cfg, analyst._post

    # ---------- ① 无模型配置 → 规则文案 ----------
    calls = {"n": 0}

    def never_called(*_a, **_k):
        calls["n"] += 1
        raise AssertionError("无模型配置时不应该打上游")

    patch_analyst(never_called, cfg=None)
    analyst._cfg = lambda: None                     # 真正模拟"没有可用模型"
    out = compose.compose("daily_brief", CASES["daily_brief"], user_id=1)
    check("① 无模型配置 → text_source='rule'", out["source"] == "rule", out["source"])
    check("①b 规则文案非空且 ≤80 字",
          bool(out["text"].strip()) and len(out["text"]) <= compose.MAX_CHARS,
          f"len={len(out['text'])}")
    check("①c 无模型配置 → model_calls=0", out["model_calls"] == 0, str(out["model_calls"]))
    check("①d 无模型配置 → 一次上游请求都没发（不空等外网）", calls["n"] == 0,
          f"calls={calls['n']}")
    print(f"      规则文案示例：{out['text']}")

    # ---------- ② 上游超时 → 回退、不重试 ----------
    def timeout_post(*_a, **_k):
        calls["n"] += 1
        raise TimeoutError("timed out")

    calls["n"] = 0
    patch_analyst(timeout_post)
    out = compose.compose("todo_insight", CASES["todo_insight"], user_id=1)
    check("② 上游超时 → 仍生成文字（回退规则）",
          out["source"] == "rule" and out["text"].strip() != "", out["source"])
    check("②b trace 含“超时”", "超时" in (out["trace"] or ""), out["trace"])
    check("②c 不重试（上游调用计数 ==1）", calls["n"] == 1, f"calls={calls['n']}")
    check("②d 超时也计 1 次 model_calls（钱已花，必须计入额度）",
          out["model_calls"] == 1, str(out["model_calls"]))

    # ---------- ③ 上游成功 → model 且裁到 80 字 ----------
    long_text = "这是一段明显超过八十个字的模型输出，" * 8

    def ok_post(*_a, **_k):
        calls["n"] += 1
        return long_text

    calls["n"] = 0
    patch_analyst(ok_post)
    out = compose.compose("project_risk", CASES["project_risk"], user_id=1)
    check("③ 上游成功 → text_source='model'", out["source"] == "model", out["source"])
    check("③b 模型输出被裁到 ≤80 字（气泡一行放得下）",
          len(out["text"]) <= compose.MAX_CHARS and out["text"].endswith("…"),
          f"len={len(out['text'])}")
    check("③c model_calls=1", out["model_calls"] == 1, str(out["model_calls"]))

    # Markdown / 列表符号被清洗
    def md_post(*_a, **_k):
        return "**今天有 3 项到期**\n- 先做最重要的\n- 再做次紧急的"

    patch_analyst(md_post)
    out = compose.compose("daily_brief", CASES["daily_brief"], user_id=1)
    check("③d 清洗掉 Markdown 与列表符号，只留一句话",
          "*" not in out["text"] and "-" not in out["text"] and "\n" not in out["text"],
          out["text"])


    # ---------- ④ model_calls 恒 ≤1 ----------
    for kind, payload in CASES.items():
        row = compose.compose(kind, payload, user_id=1)
        check(f"④ compose({kind}) model_calls ≤1 且文本非空",
              int(row["model_calls"]) <= 1 and bool(row["text"].strip()),
              str(row["model_calls"]))

    # ---------- ⑤ 全部规则文案 ≤80 字 ----------
    over = [kind for kind, payload in CASES.items()
            if len(compose.rule_text(kind, payload)) > compose.MAX_CHARS]
    check("⑤ 12 类规则文案全部 ≤80 字", not over, str(over))

    # ---------- ⑥ 规则文案的数字必须来自 payload ----------
    bad = []
    for kind, payload in CASES.items():
        text = compose.rule_text(kind, payload)
        stray = numbers_of(text) - payload_numbers(payload)
        if stray:
            bad.append((kind, sorted(stray), text))
    check("⑥ 规则文案不含 payload 之外的数字", not bad, str(bad))
    check("⑥b 规则文案不是空话（至少含 1 个具体数字）",
          all(numbers_of(compose.rule_text(kind, payload)) for kind, payload in CASES.items()))

    # ---------- ⑦ 同一事件重复触发不二次调用模型 ----------
    calls["n"] = 0
    patch_analyst(ok_post)
    first = events.emit(1, "todo_insight", scope="page:space-todos",
                        window="day:compose", payload=CASES["todo_insight"])
    calls_after_first = calls["n"]
    second = events.emit(1, "todo_insight", scope="page:space-todos",
                         window="day:compose", payload=CASES["todo_insight"])
    check("⑦ 同一事件重复触发 → 不再调用模型（上游计数不变）",
          first["created"] is True and second["skipped"] == "duplicate"
          and calls["n"] == calls_after_first,
          f"skipped={second['skipped']} calls={calls['n']}")
    # ---------- ③e 模型没写"未完成待办总数" → 整句退回规则文案 ----------
    def off_topic_post(*_a, **_k):
        calls["n"] += 1
        return "有 1 项任务已逾期。"          # 只挑了个更抓眼的数字，口径错

    patch_analyst(off_topic_post)
    guarded = compose.compose("greeting", {"open_todos": 14, "due_today": 1, "overdue": 1},
                              user_id=1)
    check("③e greeting 的模型输出未包含 open_todos → 回退规则文案",
          guarded["source"] == "rule" and "14" in guarded["text"]
          and "已回退规则文案" in (guarded["trace"] or ""),
          f"{guarded['source']} / {guarded['text']} / {guarded['trace']}")
    check("③e2 回退仍记 1 次 model_calls（钱已花）", guarded["model_calls"] == 1,
          str(guarded["model_calls"]))

    def on_topic_post(*_a, **_k):
        calls["n"] += 1
        return "还有 14 项待办没完成，今天有 1 项到期。"

    patch_analyst(on_topic_post)
    good = compose.compose("greeting", {"open_todos": 14, "due_today": 1, "overdue": 1},
                           user_id=1)
    check("③e3 模型照做（含 open_todos）→ 保留 model 文案",
          good["source"] == "model" and "14" in good["text"], good["text"])

    restore_analyst(orig_cfg, orig_post)

    row = db.conn().execute(
        "SELECT model_calls, text_source, text FROM assistant_events"
        " WHERE kind='todo_insight' ORDER BY id DESC LIMIT 1").fetchone()
    check("⑦b 事件落库的 model_calls/text_source 与生成结果一致",
          int(row["model_calls"]) == 1 and row["text_source"] == "model" and row["text"],
          str(dict(row)))

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
