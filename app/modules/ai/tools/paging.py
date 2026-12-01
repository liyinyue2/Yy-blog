"""只读工具的统一分页信封。

字段契约（工具 → 模型 → 审计 三处共用同一套语义）：

    total        符合条件的总条数（与 limit/offset 无关）
    returned     本次实际返回条数，**恒等于 len(items)**
    items        本次数据
    limit/offset 本次请求的窗口
    has_more     是否还有下一页
    next_offset  下一页的 offset；无下一页时为 null
    next_cursor  下一页的游标（当前页最后一条的 id）；无下一页时为 null
                 传 after_id=next_cursor 走游标分页，规避并发写入导致的 offset 漂移

设计约束：
- 分页由工具层的 limit/offset 决定，执行器只做"字符预算"内的缩量，
  且缩量后必须同步 returned / has_more / next_offset，绝不出现
  `total=16, returned=16, items=10` 这类自相矛盾的返回。
- 排序键必须包含唯一列（如 id），否则翻页会漏行/重复。
"""

PAGE_LIMIT_MAX = 50        # 单次最多返回条数（与工具 Schema 的 le 保持一致）
PAGE_LIMIT_DEFAULT = 20    # 普通查询的默认条数


def clamp_page(limit, offset, maximum: int = PAGE_LIMIT_MAX,
               default: int = PAGE_LIMIT_DEFAULT) -> tuple[int, int]:
    """把外部传入的 limit/offset 收敛到合法区间，非法值回落默认。"""
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = default
    try:
        offset = int(offset)
    except (TypeError, ValueError):
        offset = 0
    return max(1, min(limit, maximum)), max(0, offset)


def envelope(items, total, limit: int, offset: int) -> dict:
    """构造分页信封；保证 returned == len(items)，且计数自洽。"""
    items = list(items or [])
    returned = len(items)
    offset = max(0, int(offset or 0))
    try:
        total = int(total)
    except (TypeError, ValueError):
        total = offset + returned
    # 防御：total 小于"已翻过的 + 本页"时，说明统计口径有误，以实际可达量为准
    total = max(total, offset + returned)
    has_more = offset + returned < total
    # 游标取当前页最后一条的 id。游标模式下 service 把 offset 置为"已跳过条数"，
    # 因此执行器 _fit 二次调用 envelope 时仍能算出一致的 has_more / next_cursor。
    last = items[-1] if items else None
    next_cursor = (last.get("id") if isinstance(last, dict) else None) if has_more else None
    return {
        "total": total,
        "returned": returned,
        "items": items,
        "limit": int(limit),
        "offset": offset,
        "has_more": has_more,
        "next_offset": (offset + returned) if has_more else None,
        "next_cursor": next_cursor,
    }


def next_page_hint(page: dict, unit: str = "条") -> str:
    """给模型的一句可执行提示：还有多少、下一页怎么传参。"""
    if not page.get("has_more"):
        return ""
    remain = page["total"] - page["offset"] - page["returned"]
    if page.get("after_id") and page.get("next_cursor") is not None:
        return (f"还有 {remain} {unit}未返回；如需完整清单，"
                f"用 after_id={page['next_cursor']} 继续查询（limit 不变）")
    return (f"还有 {remain} {unit}未返回；如需完整清单，用 offset={page['next_offset']} "
            f"继续查询（limit 不变）")
