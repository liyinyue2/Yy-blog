"""上下文组装：系统提示 + 历史裁剪。

相比改造前的"最近 20 条原样拼接"，这里做了三件事：
- 系统提示里显式给出当前时间、工具清单与硬规则（不得编造执行结果）；
- 历史消息按条数与总字符双上限裁剪，避免小模型上下文溢出；
- 保持消息结构干净（role/content），工具消息由引擎在循环内追加。
"""
from datetime import datetime

MAX_HISTORY = 20          # 历史消息条数上限（沿用既有值）
MAX_TOTAL_CHARS = 24000   # 历史正文总字符上限（新增，防止长对话撑爆上下文）

# P3.0：回复风格三档。必须**措辞可见地不同**，否则"设置里选了也没用"。
# 只影响语气与篇幅，不影响事实纪律（下面那些硬规则对所有档位一视同仁）。
STYLE_RULES = {
    "concise": "回复风格：简洁克制。先给结论，通常 1-3 句；不寒暄、不复述问题、不加总结段。",
    "friendly": "回复风格：温和友好。可以先有一句自然的关心或确认，再给结论；"
                "但不许堆客套话，也不许为了暖场多写无关内容。",
    "playful": "回复风格：轻松一点。允许一个很轻的俏皮说法或语气词，"
               "但事实、数字、日期必须一字不差；不要玩梗、不要卖萌。",
}
DEFAULT_STYLE = "concise"

# 记忆注入上限（与 assistant.memory 保持同一口径：8 条 / 400 字）
MAX_MEMORY_ITEMS = 8
MAX_MEMORY_CHARS = 400

MEMORY_LABEL = {
    "nickname": "称呼",
    "style": "交流风格",
    "plan_pref": "做事偏好",
    "note": "其他",
}


WRITE_TOOLS = {
    "create_project", "create_todo", "create_project_with_todos",
    "create_learning_plan",
    "update_todo", "create_note", "log_pomodoro",
}


def memory_block(memories: list[dict] | None) -> str:
    """把 active 记忆拼成一段提示词事实块（≤8 条 / ≤400 字，由调用方先截断）。

    **只注入用户确认过的内容**：pending 候选一律不在这里出现 ——
    模型提的候选没经过用户点头，把它当"已知事实"回灌等于自问自答。
    """
    items = [m for m in (memories or []) if isinstance(m, dict) and (m.get("content") or "").strip()]
    if not items:
        return ""
    used = 0
    lines: list[str] = []
    for m in items[:MAX_MEMORY_ITEMS]:
        content = str(m.get("content")).strip()
        if used + len(content) > MAX_MEMORY_CHARS:
            break
        label = MEMORY_LABEL.get(str(m.get("kind") or ""), "其他")
        lines.append(f"- {label}：{content}")
        used += len(content)
    if not lines:
        return ""
    return ("用户明确确认过、可以记住的信息（只用于称呼与表达方式；"
            "不得据此推断用户性格、情绪或完成情况）：\n" + "\n".join(lines))


def build_system_prompt(tool_names: list[str], memories: list[dict] | None = None,
                        reply_style: str = DEFAULT_STYLE) -> str:
    writes = [n for n in tool_names if n in WRITE_TOOLS]
    reads = [n for n in tool_names if n not in WRITE_TOOLS]
    today = datetime.now().strftime("%Y-%m-%d %A")
    read_txt = "、".join(reads) if reads else "（无）"
    rules = [
        "你是 Y's Space 站长个人的 AI 助手，回答简洁、实用、友好，使用与用户相同的语言（默认中文）。",
        f"今天是 {today}。",
        f"只读工具：{read_txt}。涉及个人数据时必须先查询，不得编造。",
        "只有工具返回了结果，才能陈述具体数字、标题、状态；工具失败时如实说明。",
        "不要复述工具返回的原始 JSON，用自然语言概括要点。",
        "查询类工具返回分页字段（total/returned/has_more/next_offset）。"
        "当用户明确要求完整清单、或需要核对全部条目时，若 has_more 为真，"
        "必须用 next_offset 继续查询后续分页，直到 has_more 为假；"
        "不要用一页的结果冒充全部，也不要把 total 当成已查看数量。",
        "涉及学习/工作计划的问题（完成多少、当前阶段、逾期、下一阶段做什么），"
        "必须先调用 get_plan_progress 或 get_plan_details / get_phase_tasks，"
        "进度百分比、任务数、逾期数一律引用工具返回值，不得自行估算或编造。",
        "计划调整只做建议：先说明依据（逾期数、完成率、阶段起止），再给出可选方案。"
        "需要改截止日期或调整任务时，只能通过 update_todo 走用户确认流程，"
        "一次不要批量改动大量任务，也不要在未确认前声称已修改。",
        "不要声称已经写入数据库，除非用户已经确认执行。",
        "严格围绕用户明确提出的主题与方向，绝不擅自添加用户未要求的无关任务"
        "（例如用户要求网络运维学习计划，就不得加入英语学习、健身等无关项）。",
        "完成用户当前要求的计划或任务后即停止，不得继续发起额外的写入操作。",
    ]
    if writes:
        rules.append(
            "写入工具：" + "、".join(writes) +
            "。调用后只会生成待用户确认的提案，确认前不会改数据。"
            "用户要求创建一个带初始任务的项目时，优先使用 create_project_with_todos。"
        )
        rules.append(
            "当用户要求制定一个为期 N 天（如 30 天）的学习或工作计划时，使用 create_learning_plan，"
            "生成结构化分阶段计划：每个阶段包含名称、时间范围、学习目标、阶段成果和具体任务；"
            "每个任务给出合法的截止日期(YYYY-MM-DD)。一次只生成一个完整计划，不要拆成多批。"
        )
    else:
        rules.append("当前未开放写入工具。用户要求创建或修改数据时，说明暂不支持并给出建议。")

    # 风格与记忆：放在规则之后、事实之前，模型更容易把它们当"说话方式"而不是"任务"
    rules.append(STYLE_RULES.get(reply_style or DEFAULT_STYLE, STYLE_RULES[DEFAULT_STYLE]))
    block = memory_block(memories)
    if block:
        rules.append(block)
    return "\n".join(rules)


def trim_history(rows: list[dict]) -> list[dict]:
    """从最新往前取，同时满足条数与总字符上限；返回正序消息列表。

    入参可能是 sqlite3.Row（无 .get），统一用下标访问。
    """
    picked: list[dict] = []
    chars = 0
    for row in reversed(rows[-MAX_HISTORY:]):
        content = row["content"] or ""
        if picked and chars + len(content) > MAX_TOTAL_CHARS:
            break
        picked.append({"role": row["role"], "content": content})
        chars += len(content)
    picked.reverse()
    return picked


def build_messages(rows: list[dict], tool_names: list[str],
                   memories: list[dict] | None = None,
                   reply_style: str = DEFAULT_STYLE) -> list[dict]:
    return [{"role": "system",
             "content": build_system_prompt(tool_names, memories, reply_style)}] \
        + trim_history(rows)
