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
- `origin='auto'`：系统推荐，尚未处理；`sync_note()` 只清理/覆盖这一类；
- `origin='manual'`：用户确认（人工建立同值），重算不清也不覆盖；
- `origin='ignored'`：用户忽略，保留该行，重算不再推荐同一目标。

语义打分（P2.6）：AI 配置显式可用时，把「笔记标题+摘要」与候选目标标题一起发给模型，
拿回 0-1 相关度与一句理由；无配置/失败/超时一律回退到词面打分，响应带 `score_source`。
不做 embedding，不引入向量库。
"""
import hashlib
import json
import os
import re
import time
import urllib.request

from app.core.database import db
from app.modules.ai.tools.paging import clamp_page, envelope

MAX_SCAN_NOTES = 300        # 单次最多扫描的笔记数（按更新时间倒序）
SCAN_CHARS = 4000           # 单篇笔记参与匹配的正文长度上限
MAX_TERMS = 24
AUTO_LINK_LIMIT = 8         # 单篇笔记自动关联条数上限
WEIGHT_CAP = 10.0

TARGET_TYPES = ("project", "todo", "article", "note")
ORIGINS = ("auto", "manual", "ignored")

# 语义打分降级参数：单次请求硬上限 8 秒，失败不阻断词面结果
MODEL_TIMEOUT = 8
MODEL_CACHE_TTL = 3600        # 内存缓存 1 小时；进程重启后由 note_links.weight 兜底
MODEL_MAX_ITEMS = 20          # 单次最多让模型评多少候选，控制 prompt 与耗时
MODEL_SCORE_SCALE = 10.0      # 0-1 相关度映射到既有 0-10 的 weight 口径
_MODEL_CACHE: dict[tuple[str, str], tuple[float, str, float]] = {}
_REASON_CACHE: dict[tuple[int, str, int], str] = {}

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


# ---------- 可选语义打分（无向量库） ----------

def _model_cfg():
    """只有显式配置过 AI 才尝试模型。

    Settings 里 AI_BASE_URL 默认是 https://api.openai.com/v1，那只是占位默认值；
    若把它当成"配置可用"，无配置环境每次检索都会打外网并空等 8 秒。
    """
    try:
        from app.modules.ai import config_store
        enabled = config_store.is_enabled()
        cfg = config_store.effective()
    except Exception:
        return None
    explicit = bool(os.environ.get("AI_BASE_URL") or os.environ.get("AI_API_KEY"))
    if not enabled and not explicit:
        return None
    return cfg if (cfg.base_url and cfg.model) else None


def _json_array(text: str) -> list | None:
    text = (text or "").strip()
    if text.startswith("```") and text.count("```") >= 2:
        text = text.split("```", 2)[1]
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, list) else None


def _model_scores(query: str, candidates: list[tuple[str, int, str]]):
    """一次请求评完候选，返回 {(target_type, target_id): (score, reason)}。

    命中内存缓存的候选不再发给模型；请求失败/超时/字段异常时返回已缓存的部分
    （没有则 None），调用方据此回退词面打分，绝不把异常抛给接口。
    """
    candidates = list(candidates or [])[:MODEL_MAX_ITEMS]
    if not candidates:
        return None
    cfg = _model_cfg()
    if cfg is None:
        return None
    qkey = hashlib.sha1((query or "")[:1200].encode("utf-8", "replace")).hexdigest()
    out: dict[tuple[str, int], tuple[float, str]] = {}
    pending = []
    for target_type, target_id, title in candidates:
        key = (target_type, int(target_id))
        ck = (qkey, hashlib.sha1((title or "")[:300].encode("utf-8", "replace")).hexdigest())
        hit = _MODEL_CACHE.get(ck)
        if hit and hit[2] > time.time():
            out[key] = (hit[0], hit[1])
        else:
            pending.append((key, ck, title))
    if not pending:
        return out or None

    prompt = (
        "你是知识关联评分器。只返回 JSON 数组，不要 Markdown 或解释文字。\n"
        f"源内容：{(query or '')[:1200]}\n"
        "候选：" + json.dumps(
            [{"key": f"{t}:{i}", "title": (title or "")[:300]} for t, i, title in pending],
            ensure_ascii=False) + "\n"
        "给每项打 0-1 的相关度 score，并用不超过 30 字说明相关理由 reason。\n"
        '格式：[{"key":"note:12","score":0.8,"reason":"都谈到索引优化"}]')
    body = {"model": cfg.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False, "temperature": 0, "max_tokens": 500}
    try:
        from app.modules.ai import engine
        req = engine.build_request(engine.endpoint_url(cfg.base_url, "/chat/completions"),
                                   body, cfg.api_key)
        with urllib.request.urlopen(req, timeout=min(MODEL_TIMEOUT, max(1, cfg.timeout))) as resp:
            raw = resp.read(200_000).decode("utf-8", "replace")
        content = (json.loads(raw)["choices"][0].get("message") or {}).get("content") or ""
        rows = _json_array(content) or []
    except Exception:
        return out or None

    parsed: dict[str, tuple[float, str]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            score = float(row.get("score"))
        except (TypeError, ValueError):
            continue
        score = min(1.0, max(0.0, score))
        reason = str(row.get("reason") or "").strip()[:80]
        parsed[str(row.get("key") or "")] = (score, reason)
        if row.get("id") is not None:
            parsed[str(row["id"])] = (score, reason)
    for key, ck, _title in pending:
        hit = parsed.get(f"{key[0]}:{key[1]}") or parsed.get(str(key[1]))
        if hit is None:
            continue
        out[key] = hit
        _MODEL_CACHE[ck] = (hit[0], hit[1], time.time() + MODEL_CACHE_TTL)
    return out or None


def _apply_model_scores(query: str, items: list[dict], note_id: int = 0) -> str:
    """就地补 weight/reason/score_source；返回整体 score_source。失败逐条回落 lexical。"""
    candidates = []
    for it in items:
        target_type = it.get("target_type") or "note"
        target_id = it.get("target_id", it.get("id"))
        if target_id is not None:
            candidates.append((target_type, int(target_id), it.get("title") or ""))
    try:
        scores = _model_scores(query, candidates) if candidates else None
    except Exception:
        scores = None      # 语义打分是增强项：任何异常都不得让检索接口 500
    if not scores:
        for it in items:
            it["score_source"] = "lexical"
        return "lexical"
    used = False
    for it in items:
        target_type = it.get("target_type") or "note"
        target_id = it.get("target_id", it.get("id"))
        hit = scores.get((target_type, int(target_id))) if target_id is not None else None
        if not hit:
            it["score_source"] = "lexical"
            continue
        score, reason = hit
        it["weight"] = round(score * MODEL_SCORE_SCALE, 2)
        it["reason"] = reason or "模型判断相关"
        it["score_source"] = "model"
        used = True
        if note_id:
            _REASON_CACHE[(int(note_id), target_type, int(target_id))] = it["reason"]
    return "model" if used else "lexical"


def _ignored_keys(note_id: int) -> set[tuple[str, int]]:
    return {(r["target_type"], r["target_id"]) for r in db.conn().execute(
        "SELECT target_type, target_id FROM workspace.note_links"
        " WHERE note_id = ? AND origin = 'ignored'", (int(note_id),))}


def _link_reason(note_id: int, target_type: str, target_id: int, origin: str) -> str:
    """关联理由：优先用本次模型给出的理由；否则用词面命中现算，不落库。"""
    cached = _REASON_CACHE.get((int(note_id), target_type, int(target_id)))
    if cached:
        return cached
    if origin == "manual":
        return "人工确认"
    if origin == "ignored":
        return "已忽略，重算不会再推荐"
    note = _note(note_id)
    title = _target_title(target_type, int(target_id))
    if note and title:
        hits = _hits(terms_of(f"{note['title'] or ''} {note['content'] or ''}"), title)
        if hits:
            return _kw_reason(hits)
    return "系统推荐"


def related_notes(q: str, limit: int = 10, offset: int = 0) -> dict:
    """按关键词找相关笔记（回答"我以前记过什么"）。无命中返回空列表，不报错。"""
    q = (q or "").strip()[:80]
    limit, offset = clamp_page(limit, offset, maximum=50, default=10)
    if not q:
        return {**envelope([], 0, limit, offset), "score_source": "lexical"}
    terms = terms_of(q)
    if not terms:
        return {**envelope([], 0, limit, offset), "score_source": "lexical"}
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
        "target_type": "note",
        "target_id": n["id"],
        "title": n["title"] or "(无标题)",
        "excerpt": re.sub(r"\s+", " ", (n["content"] or ""))[:120],
        "weight": round(min(n["_score"], WEIGHT_CAP), 2),
        "reason": _kw_reason(n["_hits"]),
        "updated_at": n["updated_at"],
    } for n in page]
    source = _apply_model_scores(q, items)
    items.sort(key=lambda it: (-it["weight"], it["id"]))
    out = envelope(items, len(scored), limit, offset)
    out["q"] = q
    out["terms"] = terms[:8]
    out["score_source"] = source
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

    link_rows = db.conn().execute(
        "SELECT id, note_id, origin FROM workspace.note_links"
        " WHERE target_type = 'project' AND target_id = ?", (int(project_id),)).fetchall()
    link_meta = {r["note_id"]: (r["id"], r["origin"]) for r in link_rows}
    linked_ids = {nid for nid, (_id, origin) in link_meta.items()
                  if origin in ("auto", "manual")}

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
    items = []
    for n in page:
        link_id, origin = link_meta.get(n["id"], (None, ""))
        items.append({
            "id": n["id"],
            "target_type": "note",
            "target_id": n["id"],
            "link_id": link_id,
            "origin": origin,
            "title": n["title"] or "(无标题)",
            "excerpt": re.sub(r"\s+", " ", (n["content"] or ""))[:120],
            "weight": round(min(n["_score"], WEIGHT_CAP), 2),
            "reason": "；".join([r for r in n["_reasons"] if r]),
            "updated_at": n["updated_at"],
        })
    source = _apply_model_scores(goal_text, items)
    items.sort(key=lambda it: (-it["weight"], it["id"]))
    out = envelope(items, len(scored), limit, offset)
    out["project"] = {"id": project["id"], "name": project["name"],
                      "goal_terms": terms[:8]}
    out["score_source"] = source
    return out


def related_for_todo(todo_id: int, limit: int = 8, offset: int = 0) -> dict:
    """按待办内容推荐相关笔记：计划详情页「相关知识」入口的数据源。

    已被用户忽略的笔记不再出现在推荐里（行仍保留在 note_links，可恢复）。
    """
    limit, offset = clamp_page(limit, offset, maximum=50, default=8)
    row = db.conn().execute(
        "SELECT t.id, t.content, t.project_id, COALESCE(p.name, '') AS project_name"
        " FROM workspace.todos t LEFT JOIN projects p ON p.id = t.project_id"
        " WHERE t.id = ?", (int(todo_id),)).fetchone()
    if row is None:
        raise ValueError(f"待办 {todo_id} 不存在")
    todo = dict(row)
    source_text = f"{todo['content'] or ''} {todo.get('project_name') or ''}"
    terms = terms_of(source_text)
    meta = {"id": todo["id"], "content": (todo["content"] or "")[:80],
            "project": todo.get("project_name") or ""}
    if not terms:
        return {**envelope([], 0, limit, offset), "todo": meta, "score_source": "lexical"}

    link_rows = db.conn().execute(
        "SELECT id, note_id, origin FROM workspace.note_links"
        " WHERE target_type = 'todo' AND target_id = ?", (int(todo_id),)).fetchall()
    link_meta = {r["note_id"]: (r["id"], r["origin"]) for r in link_rows}
    ignored = {nid for nid, (_id, origin) in link_meta.items() if origin == "ignored"}

    scored = []
    for note in _notes():
        if note["id"] in ignored:
            continue
        score, hits = score_keywords(terms, note["title"] or "", note["content"] or "")
        if score <= 0:
            continue
        reasons = [_kw_reason(hits)] if hits else []
        if note["id"] in link_meta:
            reasons.append("已关联该待办")
        scored.append({**note, "_score": score, "_reasons": reasons})
    scored.sort(key=lambda n: (-n["_score"], n["id"]))
    items = []
    for n in scored[offset:offset + limit]:
        link_id, origin = link_meta.get(n["id"], (None, ""))
        items.append({
            "id": n["id"], "target_type": "note", "target_id": n["id"],
            "link_id": link_id, "origin": origin,
            "title": n["title"] or "(无标题)",
            "excerpt": re.sub(r"\s+", " ", (n["content"] or ""))[:120],
            "weight": round(min(n["_score"], WEIGHT_CAP), 2),
            "reason": "；".join([r for r in n["_reasons"] if r]),
            "updated_at": n["updated_at"],
        })
    source = _apply_model_scores(source_text, items)
    items.sort(key=lambda it: (-it["weight"], it["id"]))
    out = envelope(items, len(scored), limit, offset)
    out["todo"] = meta
    out["score_source"] = source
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
    ignored = _ignored_keys(note_id)
    for c in cands:
        key = (c["target_type"], c["target_id"])
        if key in seen:
            continue
        seen.add(key)
        if key in ignored:
            continue                      # 用户忽略过的目标不再出现在候选里
        c["weight"] = round(min(c["weight"], WEIGHT_CAP), 2)
        c["title"] = _target_title(c["target_type"], c["target_id"])
        if not c["title"]:
            continue                      # 目标已被删除：不返回悬空关联
        out.append(c)
        if len(out) >= AUTO_LINK_LIMIT:
            break
    _apply_model_scores(text, out, note_id=int(note_id))
    out.sort(key=lambda c: (-c["weight"], c["target_type"], c["target_id"]))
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
            "   weight = excluded.weight, origin = 'auto' WHERE origin = 'auto'",
            (int(note_id), c["target_type"], c["target_id"], c["weight"]))
    conn.commit()
    source = "model" if any(c.get("score_source") == "model" for c in cands) else "lexical"
    return {"note_id": int(note_id), "synced": len(cands), "score_source": source,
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
        item["source"] = {"auto": "系统推荐", "manual": "人工确认",
                          "ignored": "已忽略"}.get(r["origin"], r["origin"])
        key = (int(note_id), r["target_type"], r["target_id"])
        item["score_source"] = "model" if key in _REASON_CACHE else "lexical"
        item["reason"] = _link_reason(note_id, r["target_type"], r["target_id"], r["origin"])
        out.append(item)
    return out


def add_link(note_id: int, target_type: str, target_id: int, weight: float = 3.0,
             origin: str = "manual") -> dict:
    """建立关联：origin=manual（确认）或 ignored（忽略）；重算都不清除。"""
    if target_type not in TARGET_TYPES:
        raise ValueError(f"target_type 只能是：{'/'.join(TARGET_TYPES)}")
    if origin not in ("manual", "ignored"):
        raise ValueError("origin 只能是 manual 或 ignored")
    if _note(note_id) is None:
        raise ValueError(f"笔记 {note_id} 不存在")
    if not _target_title(target_type, int(target_id)):
        raise ValueError(f"{target_type} {target_id} 不存在")
    conn = db.conn()
    conn.execute(
        "INSERT INTO workspace.note_links (note_id, target_type, target_id, weight, origin,"
        " created_at) VALUES (?,?,?,?,?,datetime('now','localtime'))"
        " ON CONFLICT(note_id, target_type, target_id) DO UPDATE SET"
        "   weight = excluded.weight, origin = excluded.origin",
        (int(note_id), target_type, int(target_id), float(weight), origin))
    conn.commit()
    return {"ok": True, "origin": origin, "links": links_of_note(note_id)}


def _set_origin(link_id: int, origin: str) -> dict:
    """状态迁移只改 origin，行与 weight 保留；重复调用幂等。"""
    conn = db.conn()
    row = conn.execute("SELECT note_id, origin FROM workspace.note_links WHERE id = ?",
                       (int(link_id),)).fetchone()
    if row is None:
        raise ValueError(f"关联 {link_id} 不存在")
    if row["origin"] != origin:
        conn.execute("UPDATE workspace.note_links SET origin = ? WHERE id = ?",
                     (origin, int(link_id)))
        conn.commit()
    return {"ok": True, "link_id": int(link_id), "note_id": row["note_id"],
            "origin": origin, "links": links_of_note(row["note_id"])}


def confirm_link(link_id: int) -> dict:
    """用户确认推荐：auto / ignored → manual，重算不再覆盖。"""
    return _set_origin(link_id, "manual")


def ignore_link(link_id: int) -> dict:
    """用户忽略推荐：保留行（origin=ignored），重算不再推荐同一目标。"""
    return _set_origin(link_id, "ignored")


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
