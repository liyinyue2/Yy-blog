"""个人知识关联：关键词 + 标签共现 + 同项目共现，**不做向量检索**。

为什么不用 embedding：
- 项目是单机 SQLite + 无额外依赖的定位，引入向量库等于引入一条新的运维链；
- 关键词/标签/项目共现的每一次打分都能用一句人话解释（`reason` 字段），
  而相似度分数无法向用户解释"为什么把这两条放在一起"。

关联强度 `weight` 的构成（可解释、可加总，上限 10）：

| 来源 | 权重 | reason 示例 |
|---|---|---|
| 关键词命中目标正文 | 每个词 1.0 | 命中关键词：计划、复盘 |
| 关键词命中目标标题/名称 | 每个词额外 +1.0（即 2.0） | 命中项目名：Yy-blog |
| 标签共现（`taggables`，entity_type=note/article） | 每个共同标签 1.5 | 共享标签：学习方法 |
| 同项目共现（笔记显式关联过该项目，待办属于该项目） | 每次 0.5 | 同属项目「30 天运动计划」 |

数据落在 `workspace.note_links(note_id, target_type, target_id, weight, origin)`：
- `origin='manual'`：人工建立，重算不清除；
- `origin='auto'`：`sync_note()` 现算后 UPSERT，重算会清掉过期项，但不堆重复行（唯一索引）。
"""
import re

from app.core.database import db
from app.modules.ai.tools.paging import clamp_page, envelope

MAX_SCAN_NOTES = 300        # 单次最多扫描的笔记数（按更新时间倒序）
SCAN_CHARS = 4000           # 单篇笔记参与匹配的正文长度上限
MAX_TERMS = 24
AUTO_LINK_LIMIT = 8         # 单篇笔记自动关联条数上限
WEIGHT_CAP = 10.0

TARGET_TYPES = ("project", "todo", "article", "note")

CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
ASCII_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+#.\-]{1,24}")

STOP_CJK = {
    "我的", "我们", "你们", "他们", "这个", "那个", "这些", "那些", "什么", "怎么", "如何",
    "可以", "需要", "现在", "已经", "还是", "就是", "因为", "所以", "如果", "但是", "以及",
    "或者", "一个", "进行", "相关", "内容", "问题", "情况", "时候", "今天", "最近", "一下",
    "帮我", "请问", "能否", "到底", "目前", "之前", "之后", "然后", "不是", "没有", "所有",
    "一些", "有没", "哪些", "还有", "多少", "怎样", "是否", "其中", "对于", "关于", "通过",
}
STOP_ASCII = {
    "the", "and", "for", "with", "that", "this", "from", "have", "are", "was", "were", "you",
    "your", "not", "but", "can", "will", "would", "should", "about", "into", "over", "more",
    "than", "then", "they", "their", "there", "here", "what", "when", "which", "how", "why",
    "all", "any", "our", "out", "get", "got", "just", "also", "very", "much", "many", "some",
}

# 含虚词/代词的汉字不做二元组：否则「完全不存在」「不只是」这类碎片会大面积误召回
SOFT_CHARS = set("的了在是和与就也都很不有会个这那我你他她它时上下中为以及等把被对从到而但或因所之其可要能过吗呢吧啊")


# ---------- 关键词 ----------

def terms_of(text: str, limit: int = MAX_TERMS) -> list[str]:
    """中英混排的轻量分词：英文取词、中文取二元组，去停用词、保序去重。

    不引入 jieba 这类依赖：二元组召回足够做"关键词命中"，且每个词都能回显给用户。
    """
    text = (text or "")[:SCAN_CHARS]
    out: list[str] = []

    def push(token: str) -> None:
        if token and token not in out:
            out.append(token)

    for m in ASCII_RE.finditer(text):
        word = m.group(0).lower()
        if word not in STOP_ASCII:
            push(word)
    for m in CJK_RE.finditer(text):
        run = m.group(0)
        if len(run) == 2:
            if run not in STOP_CJK:
                push(run)
        elif len(run) > 2:
            for i in range(len(run) - 1):
                gram = run[i:i + 2]
                if gram in STOP_CJK or (set(gram) & SOFT_CHARS):
                    continue
                push(gram)
        if len(out) >= limit:
            break
    return out[:limit]


def _hits(terms: list[str], haystack: str) -> list[str]:
    low = (haystack or "").lower()
    return [t for t in terms if t in low]


# ---------- 数据装载（一次读全，避免 N+1） ----------

def _notes(limit: int = MAX_SCAN_NOTES) -> list[dict]:
    return [dict(r) for r in db.conn().execute(
        "SELECT id, title, substr(content, 1, ?) AS content, updated_at"
        " FROM workspace.notes ORDER BY updated_at DESC LIMIT ?", (SCAN_CHARS, limit))]


def _note(note_id: int) -> dict | None:
    row = db.conn().execute(
        "SELECT id, title, substr(content, 1, ?) AS content, updated_at"
        " FROM workspace.notes WHERE id = ?", (SCAN_CHARS, int(note_id))).fetchone()
    return dict(row) if row else None


def _projects() -> list[dict]:
    return [dict(r) for r in db.conn().execute(
        "SELECT id, name, summary, description, tech_stack, status, progress"
        " FROM projects ORDER BY id DESC")]


def _project(project_id: int) -> dict | None:
    row = db.conn().execute(
        "SELECT id, name, summary, description, tech_stack, status, progress"
        " FROM projects WHERE id = ?", (int(project_id),)).fetchone()
    return dict(row) if row else None


def _project_goals(project_id: int) -> str:
    """项目目标文本：计划阶段的目标与成果，是最能代表"想做什么"的字段。"""
    rows = db.conn().execute(
        "SELECT name, objective, deliverable FROM workspace.plan_phases"
        " WHERE project_id = ? ORDER BY sort_order", (int(project_id),)).fetchall()
    return " ".join(f"{r['name']} {r['objective']} {r['deliverable']}" for r in rows)


def _open_todos(limit: int = 200) -> list[dict]:
    return [dict(r) for r in db.conn().execute(
        "SELECT id, content, done, due, project_id FROM workspace.todos"
        " ORDER BY done ASC, id DESC LIMIT ?", (limit,))]


def _tag_map(entity_type: str) -> dict[int, set[str]]:
    rows = db.conn().execute(
        "SELECT g.entity_id AS eid, t.name AS name FROM taggables g"
        " JOIN tags t ON t.id = g.tag_id WHERE g.entity_type = ?", (entity_type,)).fetchall()
    out: dict[int, set[str]] = {}
    for r in rows:
        out.setdefault(r["eid"], set()).add(r["name"])
    return out


def _articles(limit: int = 100) -> list[dict]:
    return [dict(r) for r in db.conn().execute(
        "SELECT id, slug, title, summary FROM articles ORDER BY published_at DESC LIMIT ?",
        (limit,))]


# ---------- 打分 ----------

def score_keywords(terms: list[str], title: str, body: str) -> tuple[float, list[str]]:
    """关键词得分：正文命中 1.0，标题命中 2.0；返回 (分数, 命中词)。"""
    body_hits = _hits(terms, body)
    title_hits = _hits(terms, title)
    score = float(len(body_hits)) + float(len(title_hits))   # 标题额外 +1
    return score, list(dict.fromkeys(title_hits + body_hits))


def _merge_terms(hits) -> list[str]:
    """把相邻重叠的二元组合并回原词：番茄 + 茄钟 → 番茄钟（只是展示优化，不影响打分）。"""
    out: list[str] = []
    for h in hits or []:
        if out and len(h) == 2 and len(out[-1]) >= 2 and out[-1][-1] == h[0]:
            out[-1] = out[-1] + h[1]
        else:
            out.append(h)
    return out


def _kw_reason(hits) -> str:
    merged = _merge_terms(list(hits or []))
    return "命中关键词：" + "、".join(merged[:4]) if merged else ""


def related_notes(q: str, limit: int = 10, offset: int = 0) -> dict:
    """按关键词找相关笔记（回答"我以前记过什么"）。无命中返回空列表，不报错。"""
    q = (q or "").strip()[:80]
    limit, offset = clamp_page(limit, offset, maximum=50, default=10)
    if not q:
        return envelope([], 0, limit, offset)
    terms = terms_of(q)
    if not terms:
        return envelope([], 0, limit, offset)
    scored = []
    for note in _notes():
        score, hits = score_keywords(terms, note["title"] or "", note["content"] or "")
        if score <= 0:
            continue
        scored.append({**note, "_score": score, "_hits": hits})
    scored.sort(key=lambda n: (-n["_score"], n["id"]))
    page = scored[offset:offset + limit]
    items = [{
        "id": n["id"],
        "title": n["title"] or "(无标题)",
        "excerpt": re.sub(r"\s+", " ", (n["content"] or ""))[:120],
        "weight": round(min(n["_score"], WEIGHT_CAP), 2),
        "reason": _kw_reason(n["_hits"]),
        "updated_at": n["updated_at"],
    } for n in page]
    out = envelope(items, len(scored), limit, offset)
    out["q"] = q
    out["terms"] = terms[:8]
    return out


def recommend_for_project(project_id: int, limit: int = 8, offset: int = 0) -> dict:
    """按项目目标（名称/简介/描述/技术栈/阶段目标）推荐相关笔记。

    额外把"已显式关联到该项目"的笔记加权 0.5，保证人工确认过的关联不会被冲淡。
    """
    limit, offset = clamp_page(limit, offset, maximum=50, default=8)
    project = _project(project_id)
    if project is None:
        raise ValueError(f"项目 {project_id} 不存在")

    goal_text = f"{project['name']} {project['summary'] or ''} {project['description'] or ''}" \
                f" {project['tech_stack'] or ''} {_project_goals(project_id)}"
    terms = terms_of(goal_text)
    if not terms:
        return envelope([], 0, limit, offset, )

    linked = db.conn().execute(
        "SELECT note_id FROM workspace.note_links"
        " WHERE target_type = 'project' AND target_id = ?", (int(project_id),)).fetchall()
    linked_ids = {r["note_id"] for r in linked}

    scored = []
    for note in _notes():
        score, hits = score_keywords(terms, note["title"] or "", note["content"] or "")
        bonus = 0.5 if note["id"] in linked_ids else 0.0
        total = score + bonus
        if total <= 0:
            continue
        reasons = []
        if hits:
            reasons.append(_kw_reason(hits))
        if bonus:
            reasons.append(f"已关联项目「{project['name']}」")
        scored.append({**note, "_score": total, "_reasons": reasons, "_hits": hits})
    scored.sort(key=lambda n: (-n["_score"], n["id"]))
    page = scored[offset:offset + limit]
    items = [{
        "id": n["id"],
        "title": n["title"] or "(无标题)",
        "excerpt": re.sub(r"\s+", " ", (n["content"] or ""))[:120],
        "weight": round(min(n["_score"], WEIGHT_CAP), 2),
        "reason": "；".join([r for r in n["_reasons"] if r]),
        "updated_at": n["updated_at"],
    } for n in page]
    out = envelope(items, len(scored), limit, offset)
    out["project"] = {"id": project["id"], "name": project["name"],
                      "goal_terms": terms[:8]}
    return out


# ---------- 单篇笔记的关联实体 ----------

def _target_title(target_type: str, target_id: int) -> str:
    if target_type == "project":
        row = db.conn().execute("SELECT name FROM projects WHERE id = ?", (target_id,)).fetchone()
        return row["name"] if row else ""
    if target_type == "todo":
        row = db.conn().execute("SELECT content FROM workspace.todos WHERE id = ?",
                               (target_id,)).fetchone()
        return (row["content"] or "")[:80] if row else ""
    if target_type == "note":
        row = db.conn().execute("SELECT title FROM workspace.notes WHERE id = ?",
                               (target_id,)).fetchone()
        return row["title"] if row else ""
    if target_type == "article":
        row = db.conn().execute("SELECT title FROM articles WHERE id = ?", (target_id,)).fetchone()
        return row["title"] if row else ""
    return ""


def compute_links(note_id: int) -> list[dict]:
    """现算一篇笔记的关联候选（不写库）。返回 [{target_type, target_id, weight, reason}]。"""
    note = _note(note_id)
    if note is None:
        raise ValueError(f"笔记 {note_id} 不存在")
    text = f"{note['title'] or ''} {note['content'] or ''}"
    terms = terms_of(text)
    note_tags = _tag_map("note").get(int(note_id), set())
    article_tags = _tag_map("article")
    note_tags_all = _tag_map("note")
    cands: list[dict] = []

    # 1) 项目：关键词 + 同项目
    for p in _projects():
        hay = f"{p['name']} {p['summary'] or ''} {p['description'] or ''} {p['tech_stack'] or ''}"
        proj_terms = terms_of(hay + " " + _project_goals(p["id"]))
        hits = _hits(proj_terms, text)
        name_hits = _hits(proj_terms, note["title"] or "")
        weight = len(hits) + len(name_hits) * 1.0
        if weight <= 0:
            continue
        reason = _kw_reason(dict.fromkeys(name_hits + hits))
        cands.append({"target_type": "project", "target_id": p["id"],
                      "weight": weight, "reason": reason})

    # 2) 待办：关键词命中（只匹配未完成的，已完成的不再推荐）
    for t in _open_todos():
        t_terms = terms_of(t["content"] or "")
        hits = _hits(terms, t["content"] or "") + _hits(t_terms, text)
        hits = list(dict.fromkeys(hits))
        if not hits:
            continue
        cands.append({"target_type": "todo", "target_id": t["id"],
                      "weight": float(len(hits)),
                      "reason": _kw_reason(hits)})

    # 3) 笔记：标签共现优先，其次标题关键词
    for other in _notes():
        if other["id"] == int(note_id):
            continue
        shared = note_tags & note_tags_all.get(other["id"], set())
        weight = 1.5 * len(shared)
        reason = "共享标签：" + "、".join(sorted(shared)[:3]) if shared else ""
        hits = _hits(terms, other["title"] or "")
        if hits:
            weight += len(hits)
            reason = "；".join([r for r in (reason, _kw_reason(hits)) if r])
        if weight <= 0:
            continue
        cands.append({"target_type": "note", "target_id": other["id"],
                      "weight": weight, "reason": reason})

    # 4) 文章：标签共现
    for art in _articles():
        shared = note_tags & article_tags.get(art["id"], set())
        if not shared:
            continue
        cands.append({"target_type": "article", "target_id": art["id"],
                      "weight": 1.5 * len(shared),
                      "reason": "共享标签：" + "、".join(sorted(shared)[:3])})

    cands.sort(key=lambda c: (-c["weight"], c["target_type"], c["target_id"]))
    out = []
    seen: set[tuple[str, int]] = set()
    for c in cands:
        key = (c["target_type"], c["target_id"])
        if key in seen:
            continue
        seen.add(key)
        c["weight"] = round(min(c["weight"], WEIGHT_CAP), 2)
        c["title"] = _target_title(c["target_type"], c["target_id"])
        if not c["title"]:
            continue                      # 目标已被删除：不返回悬空关联
        out.append(c)
        if len(out) >= AUTO_LINK_LIMIT:
            break
    return out


def sync_note(note_id: int) -> dict:
    """重算并落库自动关联：UPSERT 保幂等，清掉本次不再成立的 auto 行（manual 保留）。"""
    note = _note(note_id)
    if note is None:
        raise ValueError(f"笔记 {note_id} 不存在")
    cands = compute_links(note_id)
    conn = db.conn()
    keep = {(c["target_type"], c["target_id"]) for c in cands}
    stale = conn.execute(
        "SELECT id, target_type, target_id FROM workspace.note_links"
        " WHERE note_id = ? AND origin = 'auto'", (int(note_id),)).fetchall()
    for row in stale:
        if (row["target_type"], row["target_id"]) not in keep:
            conn.execute("DELETE FROM workspace.note_links WHERE id = ?", (row["id"],))
    for c in cands:
        conn.execute(
            "INSERT INTO workspace.note_links (note_id, target_type, target_id, weight, origin,"
            " created_at) VALUES (?,?,?,?, 'auto', datetime('now','localtime'))"
            " ON CONFLICT(note_id, target_type, target_id) DO UPDATE SET"
            "   weight = excluded.weight, origin = 'auto'",
            (int(note_id), c["target_type"], c["target_id"], c["weight"]))
    conn.commit()
    return {"note_id": int(note_id), "synced": len(cands),
            "links": links_of_note(note_id)}


def links_of_note(note_id: int) -> list[dict]:
    note = _note(note_id)
    if note is None:
        raise ValueError(f"笔记 {note_id} 不存在")
    rows = db.conn().execute(
        "SELECT id, note_id, target_type, target_id, weight, origin, created_at"
        " FROM workspace.note_links WHERE note_id = ?"
        " ORDER BY weight DESC, id ASC", (int(note_id),)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["target_title"] = _target_title(r["target_type"], r["target_id"])
        out.append(item)
    return out


def add_link(note_id: int, target_type: str, target_id: int, weight: float = 3.0) -> dict:
    """人工建立关联（origin=manual）。重算不会清除人工关联。"""
    if target_type not in TARGET_TYPES:
        raise ValueError(f"target_type 只能是：{'/'.join(TARGET_TYPES)}")
    if _note(note_id) is None:
        raise ValueError(f"笔记 {note_id} 不存在")
    if not _target_title(target_type, int(target_id)):
        raise ValueError(f"{target_type} {target_id} 不存在")
    conn = db.conn()
    conn.execute(
        "INSERT INTO workspace.note_links (note_id, target_type, target_id, weight, origin,"
        " created_at) VALUES (?,?,?,?, 'manual', datetime('now','localtime'))"
        " ON CONFLICT(note_id, target_type, target_id) DO UPDATE SET"
        "   weight = excluded.weight, origin = 'manual'",
        (int(note_id), target_type, int(target_id), float(weight)))
    conn.commit()
    return {"ok": True, "links": links_of_note(note_id)}


def remove_link(link_id: int) -> dict:
    conn = db.conn()
    row = conn.execute("SELECT note_id FROM workspace.note_links WHERE id = ?",
                       (int(link_id),)).fetchone()
    if row is None:
        raise ValueError(f"关联 {link_id} 不存在")
    conn.execute("DELETE FROM workspace.note_links WHERE id = ?", (int(link_id),))
    conn.commit()
    return {"ok": True, "note_id": row["note_id"], "links": links_of_note(row["note_id"])}


def overview(limit: int = 8) -> dict:
    """知识关联视图：最近若干篇笔记 + 每篇的前几条关联（节点/边结构）。"""
    limit = max(1, min(int(limit), 20))
    notes = _notes(limit)
    nodes, edges = [], []
    for note in notes:
        nodes.append({"id": f"note:{note['id']}", "type": "note",
                      "label": note["title"] or "(无标题)", "ref_id": note["id"]})
        for link in links_of_note(note["id"])[:4]:
            node_id = f"{link['target_type']}:{link['target_id']}"
            if not any(n["id"] == node_id for n in nodes):
                nodes.append({"id": node_id, "type": link["target_type"],
                              "label": link["target_title"] or "(已删除)",
                              "ref_id": link["target_id"]})
            edges.append({"source": f"note:{note['id']}", "target": node_id,
                          "weight": link["weight"], "origin": link["origin"]})
    return {"nodes": nodes, "edges": edges, "notes": len(notes)}
