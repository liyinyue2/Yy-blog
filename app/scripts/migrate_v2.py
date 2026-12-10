"""v2.0 幂等数据库迁移：CREATE TABLE IF NOT EXISTS，可重复执行。"""
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.database import db  # noqa: E402

BLOG_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        slug TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        description TEXT DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS articles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        slug TEXT UNIQUE NOT NULL,
        title TEXT NOT NULL,
        category_id INTEGER NOT NULL REFERENCES categories(id),
        summary TEXT DEFAULT '',
        content TEXT DEFAULT '',
        published_at TEXT NOT NULL,
        views INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now', 'localtime')),
        updated_at TEXT DEFAULT (datetime('now', 'localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS subscribers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE NOT NULL,
        created_at TEXT DEFAULT (datetime('now', 'localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        contact TEXT DEFAULT '',
        content TEXT NOT NULL,
        reply TEXT DEFAULT '',
        visible INTEGER DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT DEFAULT (datetime('now', 'localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT DEFAULT ''
    )""",
]

INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at)",
    "CREATE INDEX IF NOT EXISTS idx_taggables_entity ON taggables(entity_type, entity_id)",
    "CREATE INDEX IF NOT EXISTS idx_messages_visible ON messages(visible, id)",
]

SEED_CATEGORIES = [
    ("frontend", "前端开发", "组件、交互、性能，以及让产品更好用的工程细节。"),
    ("design", "UI 设计", "视觉秩序、留白、节奏与界面里那些看不见的情绪。"),
    ("life", "个人成长", "关于工作方式、长期主义，以及如何与自己相处。"),
]

MIGRATIONS = [
    """CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'admin',
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS tags (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS taggables (
        tag_id INTEGER NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id INTEGER NOT NULL,
        UNIQUE(tag_id, entity_type, entity_id),
        FOREIGN KEY(tag_id) REFERENCES tags(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uuid_name TEXT UNIQUE NOT NULL,
        original_name TEXT NOT NULL,
        size INTEGER NOT NULL,
        mime TEXT NOT NULL,
        uploader_id INTEGER,
        created_at TEXT NOT NULL
    )""",
]

PROJECT_MIGRATIONS = [
    """CREATE TABLE IF NOT EXISTS projects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        slug TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        summary TEXT DEFAULT '',
        description TEXT DEFAULT '',
        tech_stack TEXT DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'idea'
            CHECK (status IN ('idea','building','maintained','archived')),
        repo_url TEXT DEFAULT '',
        demo_url TEXT DEFAULT '',
        progress INTEGER NOT NULL DEFAULT 0,
        cover_path TEXT DEFAULT '',
        sort INTEGER NOT NULL DEFAULT 0,
        visibility TEXT NOT NULL DEFAULT 'public'
            CHECK (visibility IN ('public','private')),
        created_at TEXT DEFAULT (datetime('now','localtime')),
        updated_at TEXT DEFAULT (datetime('now','localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS project_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        title TEXT DEFAULT '',
        content TEXT DEFAULT '',
        log_date TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    )""",
    "CREATE INDEX IF NOT EXISTS idx_project_logs_project ON project_logs(project_id)",
]

AI_MIGRATIONS = [
    """CREATE TABLE IF NOT EXISTS ai_conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL DEFAULT '新的对话',
        created_at TEXT DEFAULT (datetime('now','localtime')),
        updated_at TEXT DEFAULT (datetime('now','localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS ai_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK (role IN ('user','assistant')),
        content TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    )""",
    "CREATE INDEX IF NOT EXISTS idx_ai_messages_conv ON ai_messages(conversation_id)",
]

POMODORO_MIGRATIONS = [
    """CREATE TABLE IF NOT EXISTS pomodoro_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        label TEXT DEFAULT '',
        minutes INTEGER NOT NULL DEFAULT 25,
        completed INTEGER NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL
    )""",
]

WORKSPACE_MIGRATIONS = [
    """CREATE TABLE IF NOT EXISTS workspace.notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL DEFAULT '',
        content TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS workspace.todos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content TEXT NOT NULL,
        done INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS workspace.bookmarks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        url TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""",
]

MUSIC_MIGRATIONS = [
    """CREATE TABLE IF NOT EXISTS music.tracks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        artist TEXT NOT NULL DEFAULT '',
        album TEXT NOT NULL DEFAULT '',
        duration REAL NOT NULL DEFAULT 0,
        file_path TEXT NOT NULL,
        cover_path TEXT,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS music.track_favorites (
        track_id INTEGER PRIMARY KEY,
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS music.play_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        track_id INTEGER NOT NULL,
        played_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS music.playlists (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS music.playlist_tracks (
        playlist_id INTEGER NOT NULL,
        track_id INTEGER NOT NULL,
        position INTEGER NOT NULL DEFAULT 0,
        added_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        PRIMARY KEY (playlist_id, track_id)
    )""",
    # 注：SQLite 的 CREATE INDEX 无法跨 ATTACH schema 限定表名，且播放记录量级极小，不建索引
]

# 仅清理曾误建到主库的工作台/音乐表。files 属于主库，绝不能 DROP。
# 必须带 main. 前缀：本连接 ATTACH 了 workspace / music，未限定名会解析到被库，
# 把 music.tracks、workspace.notes 等真实数据表 DROP 掉（随后 CREATE IF NOT EXISTS
# 又建回空表，表现为"数据静默清空"）。
MAIN_CLEANUP = [
    "DROP TABLE IF EXISTS main.notes",
    "DROP TABLE IF EXISTS main.todos",
    "DROP TABLE IF EXISTS main.bookmarks",
    "DROP TABLE IF EXISTS main.tracks",
]


def _table_exists(conn, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _migrate_legacy_tags(conn) -> None:
    """v1 旧 tags 表带 slug 列；v2 统一标签体系仅 (id, name)。"""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(tags)")]
    if not cols or "slug" not in cols:
        return
    conn.execute("ALTER TABLE tags RENAME TO tags_legacy")
    conn.execute("CREATE TABLE tags (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL)")
    conn.execute("DROP TABLE IF EXISTS taggables")
    conn.execute("""CREATE TABLE taggables (
        tag_id INTEGER NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id INTEGER NOT NULL,
        UNIQUE(tag_id, entity_type, entity_id),
        FOREIGN KEY(tag_id) REFERENCES tags(id) ON DELETE CASCADE
    )""")
    conn.execute("INSERT OR IGNORE INTO tags (id, name) SELECT id, name FROM tags_legacy")
    if _table_exists(conn, "article_tags"):
        conn.execute(
            "INSERT OR IGNORE INTO taggables (tag_id, entity_type, entity_id) "
            "SELECT tag_id, 'article', article_id FROM article_tags")
    conn.commit()
    n = conn.execute("SELECT COUNT(*) n FROM taggables").fetchone()["n"]
    print(f"[migrate] 旧标签体系已迁移：tags_legacy 归档，taggables 关联 {n} 条")


def _seed(conn) -> None:
    from app.modules.blog.service import DEFAULT_SETTINGS
    if conn.execute("SELECT COUNT(*) n FROM categories").fetchone()["n"] == 0:
        conn.executemany(
            "INSERT INTO categories (slug, name, description) VALUES (?,?,?)",
            SEED_CATEGORIES,
        )
    for key, value in DEFAULT_SETTINGS.items():
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?,?)",
            (key, value),
        )


def _ensure_track_visibility(conn) -> None:
    """v2.1：tracks.visibility 字段幂等保障。

    单独的迁移脚本在进程被硬杀时可能随未 checkpoint 的 WAL 一起丢失，
    因此在每次启动迁移中做条件 ALTER，保证字段必然存在（自愈）。
    """
    cols = {r[1] for r in conn.execute("PRAGMA music.table_info(tracks)")}
    if "visibility" not in cols:
        conn.execute(
            "ALTER TABLE music.tracks ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public'"
            " CHECK (visibility IN ('public', 'private'))"
        )


def _ensure_article_kind(conn) -> None:
    """v2.2 P1：articles.kind 字段幂等保障（article/note），启动自愈。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
    if "kind" not in cols:
        conn.execute(
            "ALTER TABLE articles ADD COLUMN kind TEXT NOT NULL DEFAULT 'article'"
            " CHECK (kind IN ('article', 'note'))"
        )


def _ensure_todo_fields(conn) -> None:
    """v2.3 P3：workspace.todos 增强字段（due 到期日 / priority 优先级），启动自愈。

    v4.6：新增 project_id —— 待办不再游离于项目之外，成为"项目 → 任务"的一环。
    跨库外键无法用 REFERENCES 约束（project 在 main 库），因此只存整数，
    由应用层在写入前校验项目是否存在。
    """
    cols = {r[1] for r in conn.execute("PRAGMA workspace.table_info(todos)")}
    if "due" not in cols:
        conn.execute("ALTER TABLE workspace.todos ADD COLUMN due TEXT NOT NULL DEFAULT ''")
    if "priority" not in cols:
        conn.execute("ALTER TABLE workspace.todos ADD COLUMN priority INTEGER NOT NULL DEFAULT 0")
    if "project_id" not in cols:
        conn.execute("ALTER TABLE workspace.todos ADD COLUMN project_id INTEGER NOT NULL DEFAULT 0")


def _ensure_todo_completed_at(conn) -> int:
    """P2.6：todos.completed_at 字段与历史回填（启动自愈，幂等）。

    背景：周报原先只能用「due 落本周且 done=1」近似完成数，提前完成的任务
    会被算到应完成的那一周，延后完成的任务会被算到更早的周。

    回填规则（只在值为空时执行，已有值不覆盖）：
    - done=1 且 completed_at='' → due；due 为空再用 created_at；
    - done=0 且有值 → 清空，保证「未完成 ⇒ 无完成时间」的不变量。

    返回本次回填的 done=1 行数，供迁移验证/报告使用；run() 不依赖返回值。
    """
    cols = {r[1] for r in conn.execute("PRAGMA workspace.table_info(todos)")}
    if "completed_at" not in cols:
        conn.execute(
            "ALTER TABLE workspace.todos ADD COLUMN completed_at TEXT NOT NULL DEFAULT ''"
        )
    cur = conn.execute(
        "UPDATE workspace.todos SET completed_at = CASE"
        " WHEN due <> '' THEN due ELSE created_at END"
        " WHERE done = 1 AND completed_at = ''"
    )
    backfilled = max(0, cur.rowcount or 0)
    conn.execute(
        "UPDATE workspace.todos SET completed_at = ''"
        " WHERE done = 0 AND completed_at <> ''"
    )
    return backfilled


def _ensure_focus_links(conn) -> None:
    """v4.6：番茄钟与待办/项目的关系字段，启动自愈。

    这是「专注去向」的数据基础：一次番茄不再只是一个时长，而是
    "我为哪个项目的哪件事投入了 25 分钟"。
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(pomodoro_sessions)")}
    if "todo_id" not in cols:
        conn.execute("ALTER TABLE pomodoro_sessions ADD COLUMN todo_id INTEGER NOT NULL DEFAULT 0")
    if "project_id" not in cols:
        conn.execute("ALTER TABLE pomodoro_sessions ADD COLUMN project_id INTEGER NOT NULL DEFAULT 0")


def _ensure_message_status(conn) -> None:
    """留言审核三态：messages.status ∈ pending|approved|spam，启动自愈。
    老数据按 visible 回填：visible=1 → approved；visible=0（博主手动隐藏过）→ 回到待审队列，
    不直接判垃圾，避免把历史内容永久藏掉。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
    if "status" not in cols:
        conn.execute("ALTER TABLE messages ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'")
        conn.execute("UPDATE messages SET status='approved' WHERE visible=1")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_status ON messages(status)")


def _ensure_file_starred(conn) -> None:
    """v2.3 P4：files.is_starred 收藏标记，启动自愈。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(files)")}
    if "is_starred" not in cols:
        conn.execute("ALTER TABLE files ADD COLUMN is_starred INTEGER NOT NULL DEFAULT 0")


def _ensure_ai_agent_schema(conn) -> None:
    """v4.5 P1：Agent 工具调用记录表，启动自愈（幂等）。

    不建外键：沿用本项目跨表纪律，会话删除时由应用层清理。
    status: pending → executing → done / failed；pending → cancelled / expired。
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS ai_tool_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            tool_call_id TEXT NOT NULL DEFAULT '',
            tool_name TEXT NOT NULL,
            args_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            requires_confirmation INTEGER NOT NULL DEFAULT 0,
            idempotency_key TEXT NOT NULL,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            error TEXT NOT NULL DEFAULT '',
            user_id INTEGER,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            executed_at TEXT NOT NULL DEFAULT ''
        )"""
    )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_tool_idem "
                 "ON ai_tool_calls(idempotency_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_tool_conv "
                 "ON ai_tool_calls(conversation_id, id DESC)")


def _ensure_plan_schema(conn) -> None:
    """v4.6 P2.4：计划阶段实体 + 待办归属字段（启动自愈，幂等）。

    归属选择：阶段表放在 workspace 库，与 todos 同库。
    理由：
    - todos 已在 workspace 库，阶段与任务 1:N，同库可做真实关联查询；
    - projects 在 main 库，跨库无法建外键，因此 project_id 只存整数，
      由应用层在写入前校验项目存在（与 todos.project_id 同一纪律）；
    - 不在 main 库建阶段表，避免"项目在 A 库、任务在 B 库、阶段在 A 库"的三方 JOIN。
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS workspace.plan_phases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            objective TEXT NOT NULL DEFAULT '',
            deliverable TEXT NOT NULL DEFAULT '',
            start_date TEXT NOT NULL DEFAULT '',
            end_date TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )"""
    )
    # 注意：CREATE INDEX 不能带 schema 前缀写在表名上，schema 要放在索引名前
    conn.execute("CREATE INDEX IF NOT EXISTS workspace.idx_plan_phase_project "
                 "ON plan_phases(project_id, sort_order)")
    cols = {r[1] for r in conn.execute("PRAGMA workspace.table_info(todos)")}
    if "phase_id" not in cols:
        conn.execute("ALTER TABLE workspace.todos ADD COLUMN phase_id INTEGER NOT NULL DEFAULT 0")
    conn.execute("CREATE INDEX IF NOT EXISTS workspace.idx_todo_phase "
                 "ON todos(phase_id)")


def _ensure_agent_v2_schema(conn) -> None:
    """v4.6 Agent 二期：调整提案 / 风险预警 / 周报 / 知识关联（启动自愈，幂等）。

    归属说明：
    - plan_adjustments、plan_alerts 与 plan_phases 同库（workspace），
      因为都要按 project_id + 阶段/任务聚合，避免跨库 JOIN；
    - weekly_reports 放 blog 库：周报要统计 pomodoro_sessions（blog）与 todos（workspace），
      以 blog 为主库可减少 ATTACH 方向；两库都已在同一连接上 ATTACH，跨库查询可用；
    - note_links 放 workspace 库，与 notes 同库，target 可指向任意域的 id（逻辑外键）。
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS workspace.plan_adjustments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            kind TEXT NOT NULL DEFAULT 'reschedule',
            title TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL DEFAULT '{}',
            diff_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'proposed',
            action_id INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            applied_at TEXT NOT NULL DEFAULT ''
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS workspace.idx_adj_project "
                 "ON plan_adjustments(project_id, status)")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS workspace.plan_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            level TEXT NOT NULL DEFAULT 'warn',
            kind TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            message TEXT NOT NULL DEFAULT '',
            evidence_json TEXT NOT NULL DEFAULT '{}',
            dedup_key TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            read_at TEXT NOT NULL DEFAULT ''
        )"""
    )
    # 部分唯一索引：dedup_key 为空的行不参与去重（允许人工写入的无键提醒）
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS workspace.idx_alert_dedup "
                 "ON plan_alerts(dedup_key) WHERE dedup_key <> ''")
    conn.execute("CREATE INDEX IF NOT EXISTS workspace.idx_alert_project "
                 "ON plan_alerts(project_id, status)")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS weekly_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            week_start TEXT NOT NULL,
            week_end TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            summary TEXT NOT NULL DEFAULT '',
            generated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )"""
    )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_weekly_range "
                 "ON weekly_reports(week_start, week_end)")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS workspace.note_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            note_id INTEGER NOT NULL,
            target_type TEXT NOT NULL,
            target_id INTEGER NOT NULL,
            weight REAL NOT NULL DEFAULT 1.0,
            origin TEXT NOT NULL DEFAULT 'auto',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )"""
    )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS workspace.idx_note_link "
                 "ON note_links(note_id, target_type, target_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS workspace.idx_note_link_target "
                 "ON note_links(target_type, target_id)")


def _ensure_ai_tool_result_full(conn) -> None:
    """P2.5 硬化：工具调用完整结果留痕（启动自愈，幂等）。

    result_json 继续只存 MAX_PREVIEW 字符的预览，保持列表接口轻量；
    result_full 存原始完整结果，只由单条查询接口按需返回。
    历史行没有完整结果可恢复，用当时的预览回填，避免字段语义出现 NULL。
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ai_tool_calls)")}
    if "result_full" not in cols:
        conn.execute("ALTER TABLE ai_tool_calls ADD COLUMN result_full TEXT NOT NULL DEFAULT ''")
        conn.execute("UPDATE ai_tool_calls SET result_full = result_json WHERE result_full = ''")


def _ensure_todo_priority_check(conn) -> None:
    """P2.5 硬化：todos.priority ∈ {0,1,2}（启动自愈，幂等）。

    取舍：SQLite 不支持 ALTER TABLE ADD CHECK，且工作库是 ATTACH 进来的
    workspace schema，重建表会牵动跨库引用（pomodoro.todo_id / 计划阶段关联），
    中断时还有丢数据风险。因此采用两个 BEFORE 触发器：
      - 只拦新写入，不改写历史行 → 迁移绝不丢数据；
      - CREATE TRIGGER IF NOT EXISTS → 重复执行无副作用；
      - 约束效果与 CHECK 等价（非法值 ABORT），HTTP/工具层校验仍是第一道防线。
    """
    guard = ("WHEN NEW.priority IS NOT NULL AND NEW.priority NOT IN (0, 1, 2) "
             "BEGIN SELECT RAISE(ABORT, 'todos.priority must be 0, 1 or 2'); END")
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS workspace.trg_todos_priority_insert "
        f"BEFORE INSERT ON todos FOR EACH ROW {guard}")
    conn.execute(
        "CREATE TRIGGER IF NOT EXISTS workspace.trg_todos_priority_update "
        f"BEFORE UPDATE OF priority ON todos FOR EACH ROW {guard}")


def _ensure_assistant_schema(conn) -> None:
    """v5.0 P3.0：主动陪伴助手三张表（启动自愈，幂等）。

    归属说明（与 `_ensure_agent_v2_schema` 同一取舍）：
    - assistant_events / assistant_settings / assistant_memories 全部放 **blog 主库**，
      因为 `user_id`（users）与周报（weekly_reports）都在主库；todos / plan_alerts
      在 workspace 库，已 ATTACH，跨库查询可用 —— 事件表本身不 JOIN，只在
      生成 payload 时由 service 层取数。

    去重：`dedup_key` 部分唯一索引（`WHERE dedup_key <> ''`），与 `idx_alert_dedup`
    同一手法。空键不参与去重，留给人工/调试写入；有键的行即使 dismiss 也仍占键，
    所以"重启不复活、dismiss 不复活"是数据库层面的保证，不依赖内存。
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS assistant_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT 'global',
            window TEXT NOT NULL DEFAULT '',
            dedup_key TEXT NOT NULL DEFAULT '',
            priority TEXT NOT NULL DEFAULT 'normal',
            payload_json TEXT NOT NULL DEFAULT '{}',
            text TEXT NOT NULL DEFAULT '',
            text_source TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'new',
            model TEXT NOT NULL DEFAULT '',
            trace TEXT NOT NULL DEFAULT '',
            model_calls INTEGER NOT NULL DEFAULT 0,
            source_type TEXT NOT NULL DEFAULT '',
            source_ref TEXT NOT NULL DEFAULT '',
            not_before TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            ready_at TEXT NOT NULL DEFAULT '',
            seen_at TEXT NOT NULL DEFAULT '',
            dismissed_at TEXT NOT NULL DEFAULT '',
            expires_at TEXT NOT NULL DEFAULT ''
        )"""
    )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_asst_event_dedup "
                 "ON assistant_events(user_id, dedup_key) WHERE dedup_key <> ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_asst_event_inbox "
                 "ON assistant_events(user_id, status, id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_asst_event_ready "
                 "ON assistant_events(user_id, ready_at)")

    # 每用户一行偏好；无行时按代码内默认值处理，**不预置行**（首次 PUT 才写）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS assistant_settings (
            user_id INTEGER PRIMARY KEY,
            proactive_enabled INTEGER NOT NULL DEFAULT 1,
            greeting_enabled INTEGER NOT NULL DEFAULT 1,
            task_reminders INTEGER NOT NULL DEFAULT 1,
            project_risk_reminders INTEGER NOT NULL DEFAULT 1,
            completion_feedback INTEGER NOT NULL DEFAULT 1,
            frequency TEXT NOT NULL DEFAULT 'normal',
            dnd_start TEXT NOT NULL DEFAULT '23:00',
            dnd_end TEXT NOT NULL DEFAULT '07:00',
            show_bubble INTEGER NOT NULL DEFAULT 1,
            reply_style TEXT NOT NULL DEFAULT 'concise',
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )"""
    )

    # 记忆（P3.0 只建表与最小读取，写入在 S5）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS assistant_memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            source TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )"""
    )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_asst_memory_key "
                 "ON assistant_memories(user_id, kind, content)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_asst_memory_user "
                 "ON assistant_memories(user_id, status)")


def _ensure_ai_message_origin(conn) -> None:
    """v5.0 P3.0：给 ai_messages 增加 origin / event_id 两列（只加列，不重建表）。

    **绝不改 `role`**：它有 CHECK 约束 (`user`/`assistant`)，改语义要重建表，
    风险远大于收益。主动消息靠 `origin='proactive'` 区分，`event_id` 与
    assistant_events 一一对应，避免同一条主动消息在对话流里重复渲染。
    历史行 origin 留空字符串（= 旧版聊天消息，未知归属），不猜测、不回填。
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ai_messages)")}
    if "origin" not in cols:
        conn.execute("ALTER TABLE ai_messages ADD COLUMN origin TEXT NOT NULL DEFAULT ''")
    if "event_id" not in cols:
        conn.execute("ALTER TABLE ai_messages ADD COLUMN event_id INTEGER NOT NULL DEFAULT 0")


def _ensure_calendar_schema(conn) -> None:
    """S3 日程：事件表 + 日索引（幂等，可重复执行）。"""
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace.calendar_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        day TEXT NOT NULL,
        start_time TEXT NOT NULL DEFAULT '',
        end_time TEXT NOT NULL DEFAULT '',
        place TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        repeat_rule TEXT NOT NULL DEFAULT 'none',
        repeat_until TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""")
    # 注：本机 SQLite 的 CREATE INDEX 不接受 ATTACH schema 限定表名（实测 near "." syntax error，
    # 与 migrate_v2 :204 music 同款处置）；日程表为个人量级，全表扫可接受，不建索引。


def _ensure_learning_schema(conn) -> None:
    """S3 学习记录：记录表（幂等，可重复执行；不建索引，同 calendar 处置）。"""
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace.learning_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        minutes INTEGER NOT NULL DEFAULT 0,
        topic TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        record_date TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""")


def _ensure_ai_persona(conn) -> None:
    """S3 增量6 智能体角色：persona 表 + ai_conversations.persona_id 列（只加列，不重建表）。"""
    conn.execute("""CREATE TABLE IF NOT EXISTS ai_personas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        system_prompt TEXT NOT NULL DEFAULT '',
        tool_allowlist TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ai_conversations)")}
    if "persona_id" not in cols:
        conn.execute("ALTER TABLE ai_conversations ADD COLUMN persona_id INTEGER NOT NULL DEFAULT 0")


def _ensure_flows_schema(conn) -> None:
    """S3 增量7 AI 工作流：流程/运行/调度三表（幂等；不建索引，同 calendar 处置）。"""
    conn.execute("""CREATE TABLE IF NOT EXISTS ai_flows (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        stop_on_error INTEGER NOT NULL DEFAULT 1,
        steps_json TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ai_flow_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        flow_id INTEGER NOT NULL,
        trigger TEXT NOT NULL DEFAULT 'manual',
        status TEXT NOT NULL DEFAULT 'ok',
        detail_json TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ai_flow_schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        flow_id INTEGER UNIQUE NOT NULL,
        interval_minutes INTEGER NOT NULL DEFAULT 60,
        enabled INTEGER NOT NULL DEFAULT 1,
        next_run_at TEXT NOT NULL DEFAULT '',
        last_run_at TEXT NOT NULL DEFAULT '',
        last_status TEXT NOT NULL DEFAULT ''
    )""")


def _run_once(conn, quiet: bool = False) -> None:
    for sql in BLOG_SCHEMA:
        conn.execute(sql)
    _migrate_legacy_tags(conn)
    for sql in MAIN_CLEANUP:
        conn.execute(sql)
    for sql in MIGRATIONS:
        conn.execute(sql)
    for sql in PROJECT_MIGRATIONS:
        conn.execute(sql)
    for sql in WORKSPACE_MIGRATIONS:
        conn.execute(sql)
    for sql in MUSIC_MIGRATIONS:
        conn.execute(sql)
    for sql in POMODORO_MIGRATIONS:
        conn.execute(sql)
    for sql in AI_MIGRATIONS:
        conn.execute(sql)
    _ensure_track_visibility(conn)
    _ensure_message_status(conn)
    _ensure_article_kind(conn)
    _ensure_todo_fields(conn)
    _ensure_todo_completed_at(conn)
    _ensure_focus_links(conn)
    _ensure_file_starred(conn)
    _ensure_ai_agent_schema(conn)
    _ensure_ai_tool_result_full(conn)
    _ensure_plan_schema(conn)
    _ensure_agent_v2_schema(conn)
    _ensure_todo_priority_check(conn)
    _ensure_assistant_schema(conn)
    _ensure_ai_message_origin(conn)
    _ensure_calendar_schema(conn)
    _ensure_learning_schema(conn)
    _ensure_ai_persona(conn)
    _ensure_flows_schema(conn)
    for sql in INDEXES:
        conn.execute(sql)
    _seed(conn)
    conn.commit()
    if not quiet:
        print("迁移完成：blog 核心表 + users/tags/taggables/files + workspace + music")


def run(quiet: bool = False) -> None:
    """幂等迁移入口，带冷启动竞态重试。

    uvicorn --workers 2 冷启动时两个进程同时跑 run()：A 已 ALTER 的列，B 的
    PRAGMA 守卫可能在 A 提交前读到旧表结构，ALTER 撞 duplicate column 直接崩
    worker（Docker 首建实测）。守卫本身幂等，整体重试即可收敛。
    """
    db.init()
    conn = db.conn()
    for attempt in range(4):
        try:
            _run_once(conn, quiet)
            return
        except sqlite3.OperationalError as exc:
            msg = str(exc)
            if attempt >= 3 or not ("duplicate column" in msg or "database is locked" in msg):
                raise
            time.sleep(1.0 * (attempt + 1))


if __name__ == "__main__":
    run()
