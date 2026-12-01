"""P2.6 知识关联确认流回归（隔离库 C:/tmp/p26b，进程内运行）。

覆盖：
- 推荐 / 确认 / 忽略 / 重算不复活（origin 三态）
- 语义打分成功与失败降级：score_source 标注、weight/reason 口径、内存缓存 TTL
- project_id / todo_id 维度检索，无关联返回空不报错
- router 端点（含 confirm / ignore）返回结构

用法：.venv/Scripts/python.exe tests/test_p26_knowledge.py
"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

DB_DIR = os.environ.get("P26_DB_DIR", "C:/tmp/p26b")
os.environ["DATABASE_DIR"] = DB_DIR
Path(DB_DIR).mkdir(parents=True, exist_ok=True)
for _p in Path(DB_DIR).glob("*.db*"):
    _p.unlink()

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from starlette.requests import Request                            # noqa: E402

from app.core.database import db                                  # noqa: E402
from app.modules.knowledge import router as knowledge_router      # noqa: E402
from app.modules.knowledge import service as knowledge            # noqa: E402
from app.scripts.migrate_v2 import run as migrate                 # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
REQ = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 1234)})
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


def link_of(note_id, target_type, target_id):
    rows = db.conn().execute(
        "SELECT * FROM workspace.note_links WHERE note_id=? AND target_type=? AND target_id=?",
        (note_id, target_type, target_id)).fetchall()
    return [dict(r) for r in rows]


def main():
    db.init()
    migrate()
    conn = db.conn()
    print("\n【一】造数：3 笔记 + 1 项目 + 3 待办")
    notes = {}
    for title, body in (
        ("索引优化笔记", "SQLite 索引与查询优化，覆盖 B-tree 与 EXPLAIN 分析"),
        ("番茄钟复盘", "番茄钟专注 25 分钟，计划与复盘方法"),
        ("运动计划记录", "30 天运动计划，跑步与力量训练"),
    ):
        cur = conn.execute(
            "INSERT INTO workspace.notes (title,content,created_at,updated_at)"
            " VALUES (?,?,datetime('now'),datetime('now'))", (title, body))
        notes[title] = cur.lastrowid
    conn.execute("INSERT INTO projects (slug,name,summary,status,visibility)"
                 " VALUES ('p26','30 天运动计划','跑步与力量训练','building','private')")
    pid = conn.execute("SELECT id FROM projects WHERE slug='p26'").fetchone()["id"]
    todos = {}
    for content in ("整理索引优化清单", "番茄钟复盘本周计划", "完成跑步训练"):
        cur = conn.execute(
            "INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
            " VALUES (?,0,'',0,?,datetime('now'))", (content, pid))
        todos[content] = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
        " VALUES ('核对增值税发票号码',0,'',0,0,datetime('now'))")
    todos["核对增值税发票号码"] = cur.lastrowid
    conn.commit()
    check("① 造数完成",
          conn.execute("SELECT COUNT(*) n FROM workspace.notes").fetchone()["n"] == 3
          and conn.execute("SELECT COUNT(*) n FROM workspace.todos").fetchone()["n"] == 4)

    print("\n【二】检索与 score_source（无模型配置 → lexical）")
    kw = knowledge.related_notes("索引优化")
    check("② 关键词检索命中", any(i["title"] == "索引优化笔记" for i in kw["items"]),
          str([i["title"] for i in kw["items"]]))
    check("③ 降级路径标注 lexical", kw["score_source"] == "lexical"
          and all(i["score_source"] == "lexical" for i in kw["items"]))
    empty = knowledge.related_notes("")
    check("④ 空关键词返回空不报错", empty["total"] == 0 and empty["score_source"] == "lexical")
    none = knowledge.related_notes("量子火箭发动机")
    check("⑤ 无命中返回空不报错", none["total"] == 0 and none["score_source"] == "lexical")
    proj = knowledge.recommend_for_project(pid)
    check("⑥ 项目维度命中笔记", any(i["title"] == "运动计划记录" for i in proj["items"]),
          str([i["title"] for i in proj["items"]]))
    check("⑦ 项目响应带 score_source", proj["score_source"] in ("model", "lexical"))
    todo = knowledge.related_for_todo(todos["整理索引优化清单"])
    check("⑧ 待办维度命中笔记", any(i["title"] == "索引优化笔记" for i in todo["items"]),
          str([i["title"] for i in todo["items"]]))
    check("⑨ 待办响应带 todo 元信息", todo["todo"]["id"] == todos["整理索引优化清单"])
    no_link = knowledge.related_for_todo(todos["核对增值税发票号码"])
    check("⑩ 无关联待办返回空不报错", no_link["total"] == 0 and no_link["items"] == [])
    try:
        knowledge.related_for_todo(999999)
        check("⑪ 不存在的待办报错", False)
    except ValueError:
        check("⑪ 不存在的待办报错", True)

    print("\n【三】auto / manual / ignored 三态")
    synced = knowledge.sync_note(notes["运动计划记录"])
    auto_rows = [l for l in synced["links"] if l["origin"] == "auto"]
    check("⑫ 重算产生 auto 关联", len(auto_rows) >= 1,
          str([(l["target_type"], l["origin"]) for l in synced["links"]]))
    check("⑬ 重算响应带 score_source", synced["score_source"] in ("model", "lexical"))
    before = len(knowledge.links_of_note(notes["运动计划记录"]))
    knowledge.sync_note(notes["运动计划记录"])
    check("⑭ 重算幂等不堆行",
          len(knowledge.links_of_note(notes["运动计划记录"])) == before)

    project_link = link_of(notes["运动计划记录"], "project", pid)
    check("⑮ 已产生项目关联", len(project_link) == 1, str(project_link))
    confirm_id = project_link[0]["id"]
    old_weight = project_link[0]["weight"]
    knowledge.confirm_link(confirm_id)
    manual = link_of(notes["运动计划记录"], "project", pid)[0]
    check("⑯ 确认后 origin=manual", manual["origin"] == "manual")
    check("⑰ 确认保留原行与 weight", manual["id"] == confirm_id
          and manual["weight"] == old_weight)
    knowledge.sync_note(notes["运动计划记录"])
    after = link_of(notes["运动计划记录"], "project", pid)[0]
    check("⑱ manual 重算不被清除/覆盖",
          after["origin"] == "manual" and after["weight"] == old_weight)

    knowledge.add_link(notes["运动计划记录"], "note", notes["番茄钟复盘"],
                       3.0, origin="ignored")
    ignored_rows = link_of(notes["运动计划记录"], "note", notes["番茄钟复盘"])
    check("⑲ 忽略保留行且 origin=ignored",
          len(ignored_rows) == 1 and ignored_rows[0]["origin"] == "ignored")
    ignore_id = ignored_rows[0]["id"]
    cands = knowledge.compute_links(notes["运动计划记录"])
    check("⑳ 忽略目标不再进入候选",
          all(not (c["target_type"] == "note" and c["target_id"] == notes["番茄钟复盘"])
              for c in cands))
    knowledge.sync_note(notes["运动计划记录"])
    still = link_of(notes["运动计划记录"], "note", notes["番茄钟复盘"])
    check("㉑ 忽略后不复活",
          len(still) == 1 and still[0]["id"] == ignore_id and still[0]["origin"] == "ignored")
    knowledge.confirm_link(ignore_id)
    check("㉒ 忽略项可恢复为 manual",
          link_of(notes["运动计划记录"], "note", notes["番茄钟复盘"])[0]["origin"] == "manual")
    knowledge.ignore_link(ignore_id)
    knowledge.ignore_link(ignore_id)
    check("㉓ 重复忽略幂等",
          len(link_of(notes["运动计划记录"], "note", notes["番茄钟复盘"])) == 1
          and link_of(notes["运动计划记录"], "note", notes["番茄钟复盘"])[0]["origin"] == "ignored")
    listed = knowledge.links_of_note(notes["运动计划记录"])
    check("㉔ 关联列表带来源与理由",
          all("source" in l and "reason" in l for l in listed), str(listed[:1]))

    print("\n【四】语义打分：成功 / 失败 / 缓存")
    original_scores = knowledge._model_scores
    original_cfg = knowledge._model_cfg
    original_urlopen = knowledge.urllib.request.urlopen
    try:
        knowledge._model_scores = lambda *_a, **_k: (_ for _ in ()).throw(
            RuntimeError("模型不可用"))
        degraded = knowledge.related_notes("索引优化")
        check("㉕ 模型抛异常仍返回词面结果",
              degraded["total"] > 0 and degraded["score_source"] == "lexical")

        knowledge._model_scores = original_scores
        knowledge._model_cfg = lambda: None
        check("㉖ 无配置不尝试模型",
              knowledge._model_scores("索引优化", [("note", 1, "x")]) is None)

        def fake_scores(_query, candidates):
            hit = {}
            for target_type, target_id, title in candidates:
                if "索引" in (title or ""):
                    hit[(target_type, int(target_id))] = (0.95, "语义高度相关：索引优化")
            return hit or None
        knowledge._model_scores = fake_scores
        semantic = knowledge.related_notes("索引优化")
        best = next(i for i in semantic["items"] if i["title"] == "索引优化笔记")
        check("㉗ 成功时标注 model", semantic["score_source"] == "model"
              and best["score_source"] == "model", str(semantic["score_source"]))
        check("㉘ 0-1 分数映射到 0-10 weight", best["weight"] == 9.5, str(best["weight"]))
        check("㉙ 理由来自模型", best["reason"] == "语义高度相关：索引优化", best["reason"])

        class FakeResp:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self, _n=0):
                content = json.dumps(
                    [{"key": "note:1", "score": 0.7, "reason": "缓存测试"}],
                    ensure_ascii=False)
                return json.dumps({"choices": [{"message": {"content": content}}]}).encode()

        calls = []
        def fake_urlopen(_req, timeout=None):
            calls.append(timeout)
            return FakeResp()

        knowledge._model_cfg = lambda: SimpleNamespace(
            base_url="http://mock.local/v1", model="m", api_key="", timeout=60)
        knowledge.urllib.request.urlopen = fake_urlopen
        knowledge._MODEL_CACHE.clear()
        knowledge._model_scores = original_scores
        a = knowledge._model_scores("cache-key", [("note", 1, "标题")])
        b = knowledge._model_scores("cache-key", [("note", 1, "标题")])
        check("㉚ 同一次查询只调一次模型", len(calls) == 1 and a == b, str(calls))
        check("㉛ 单次超时不超过 8 秒", calls and calls[0] <= 8, str(calls))
    finally:
        knowledge._model_scores = original_scores
        knowledge._model_cfg = original_cfg
        knowledge.urllib.request.urlopen = original_urlopen

    print("\n【五】router 端点")
    r = knowledge_router.related(q="索引优化", project_id=-1, todo_id=-1,
                                 limit=10, offset=0, user=USER)
    check("㉜ GET /related 含 score_source", "score_source" in r, str(sorted(r)))
    r2 = knowledge_router.related(q="", project_id=-1, todo_id=todos["完成跑步训练"],
                                  limit=10, offset=0, user=USER)
    check("㉝ GET /related?todo_id 可用", "todo" in r2 and "score_source" in r2)
    try:
        knowledge_router.related(q="", project_id=pid, todo_id=todos["完成跑步训练"],
                                 limit=10, offset=0, user=USER)
        check("㉞ 两个维度互斥", False)
    except Exception as exc:
        check("㉞ 两个维度互斥", getattr(exc, "status_code", None) == 400, str(exc))
    confirm_out = knowledge_router.confirm_link(confirm_id, REQ, USER)
    check("㉟ POST /links/{id}/confirm", confirm_out["origin"] == "manual")
    ignore_out = knowledge_router.ignore_link(confirm_id, REQ, USER)
    check("㊱ POST /links/{id}/ignore", ignore_out["origin"] == "ignored")
    created = knowledge_router.create_link(knowledge_router.LinkBody(
        note_id=notes["索引优化笔记"], target_type="todo",
        target_id=todos["整理索引优化清单"], origin="ignored"), REQ, USER)
    check("㊲ POST /links 可指定 ignored", created["origin"] == "ignored")

    print(f"\n{'=' * 46}\nPASS {passed} / FAIL {failed}\n{'=' * 46}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
