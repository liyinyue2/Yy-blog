"""老计划阶段回填（幂等，默认只报告不写入）。

背景：P2.1 生成的计划只把阶段信息编码在待办标题前缀里（「适应期｜任务」），
没有独立阶段实体。P2.4 引入 workspace.plan_phases 后，老数据需要一次回填。

安全纪律：
1. 默认 dry-run，只输出匹配报告，不改任何数据；
2. 匹配必须可靠：同一项目内所有待办都以「前缀｜」形式出现，且前缀种类 ≥ 2，
   否则该项目判为"无法可靠匹配"，即使 --apply 也跳过；
3. 已有阶段的项目直接跳过，重复执行不会累加；
4. project_id 只取自待办自身的 project_id，不做任何猜测或重排。

用法：
    python -m app.scripts.backfill_plan_phases                 # 报告
    python -m app.scripts.backfill_plan_phases --apply         # 执行
    python -m app.scripts.backfill_plan_phases --project 3     # 只看/只做某个项目
    DATABASE_DIR=D:/copy python -m app.scripts.backfill_plan_phases  # 指向隔离库
"""
import argparse
from datetime import datetime

from app.core.database import db
from app.modules.plans import service as plan_service
from app.scripts.migrate_v2 import run as migrate

SEP = "｜"


def _scan(force_project: int = 0) -> list[dict]:
    conn = db.conn()
    sql = ("SELECT t.id, t.project_id, t.content, t.done, t.due, t.phase_id,"
           "       p.name AS project_name, p.created_at AS project_created"
           " FROM workspace.todos t JOIN projects p ON p.id = t.project_id"
           " WHERE t.project_id > 0")
    params: list = []
    if force_project:
        sql += " AND t.project_id = ?"
        params.append(int(force_project))
    sql += " ORDER BY t.project_id, t.id"
    rows = [dict(r) for r in conn.execute(sql, params)]

    grouped: dict[int, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["project_id"], []).append(r)

    reports = []
    for pid, todos in grouped.items():
        existing = plan_service.list_phases(pid)
        prefixes: dict[str, list[dict]] = {}
        unmatched = []
        for t in todos:
            text = t["content"] or ""
            if SEP in text:
                head = text.split(SEP, 1)[0].strip()
                if head:
                    prefixes.setdefault(head, []).append(t)
                    continue
            unmatched.append(t)
        phases = []
        for order, (name, items) in enumerate(prefixes.items()):
            dues = [i["due"] for i in items if i["due"]]
            phases.append({
                "name": name,
                "count": len(items),
                "ids": [i["id"] for i in items],
                "start_date": min(dues) if dues else "",
                "end_date": max(dues) if dues else "",
                "sort_order": order,
            })
        reasons = []
        if existing:
            reasons.append(f"已有 {len(existing)} 个阶段，跳过")
        if len(phases) < 2:
            reasons.append(f"仅识别到 {len(phases)} 个前缀分组，不足以判定为分阶段计划")
        if unmatched:
            reasons.append(f"{len(unmatched)} 条待办无阶段前缀（ID {[u['id'] for u in unmatched[:5]]}）")
        reports.append({
            "project_id": pid,
            "project_name": todos[0]["project_name"],
            "todo_count": len(todos),
            "phases": phases,
            "unmatched": [u["id"] for u in unmatched],
            "existing_phases": len(existing),
            "can_apply": not reasons,
            "reasons": reasons,
            "_todos": todos,
        })
    return reports


def _print_report(reports: list[dict]) -> None:
    print(f"{'=' * 66}\n阶段回填匹配报告（{datetime.now():%Y-%m-%d %H:%M:%S}）\n{'=' * 66}")
    if not reports:
        print("没有找到任何带项目归属的待办。")
        return
    for r in reports:
        flag = "可回填" if r["can_apply"] else "跳过"
        print(f"\n项目 #{r['project_id']} {r['project_name']}  待办 {r['todo_count']} 条 → {flag}")
        for ph in r["phases"]:
            print(f"  · {ph['name']:<8} {ph['count']:>2} 条  ID {ph['ids'][0]}–{ph['ids'][-1]}"
                  f"  日期 {ph['start_date'] or '-'} ~ {ph['end_date'] or '-'}")
        if r["phases"]:
            total = sum(p["count"] for p in r["phases"])
            print(f"  合计匹配 {total}/{r['todo_count']} 条")
        for reason in r["reasons"]:
            print(f"  ! {reason}")
    print(f"\n{'=' * 66}")
    ok = [r for r in reports if r["can_apply"]]
    print(f"可回填项目 {len(ok)} 个；跳过 {len(reports) - len(ok)} 个。"
          f"（本次未写入任何数据）")


def _apply(reports: list[dict]) -> int:
    conn = db.conn()
    done = 0
    for r in reports:
        if not r["can_apply"]:
            print(f"跳过项目 #{r['project_id']}（{r['reasons'][0]}）")
            continue
        try:
            conn.execute("BEGIN")
            phase_ids = plan_service.create_phases(
                r["project_id"],
                [{"name": p["name"], "objective": "", "deliverable": "",
                  "days": "", "start_date": p["start_date"],
                  "end_date": p["end_date"]} for p in r["phases"]],
                anchor=datetime.now().date(), commit=False)
            for ph, made_id in zip(r["phases"], phase_ids):
                for tid in ph["ids"]:
                    conn.execute("UPDATE workspace.todos SET phase_id = ? WHERE id = ?"
                                 " AND project_id = ?", (made_id, tid, r["project_id"]))
            # 写入后自检：数量必须与报告一致，否则整体回滚
            for ph, made_id in zip(r["phases"], phase_ids):
                n = conn.execute("SELECT COUNT(*) n FROM workspace.todos WHERE phase_id = ?",
                                 (made_id,)).fetchone()["n"]
                if n != ph["count"]:
                    raise RuntimeError(f"阶段 {ph['name']} 写入 {n} 条，预期 {ph['count']} 条")
            conn.commit()
            done += 1
            print(f"已回填项目 #{r['project_id']}：{len(phase_ids)} 个阶段，"
                  f"{sum(p['count'] for p in r['phases'])} 条任务")
        except Exception as exc:                       # noqa: BLE001
            conn.rollback()
            print(f"项目 #{r['project_id']} 回填失败并已回滚：{exc}")
    return done


def main() -> int:
    ap = argparse.ArgumentParser(description="老计划阶段回填（默认 dry-run）")
    ap.add_argument("--apply", action="store_true", help="真正写入（默认只报告）")
    ap.add_argument("--project", type=int, default=0, help="只处理指定项目 ID")
    args = ap.parse_args()

    db.init()
    migrate(quiet=True)      # 先确保 plan_phases / phase_id 存在（幂等）
    reports = _scan(args.project)
    _print_report(reports)
    if args.apply:
        print()
        n = _apply(reports)
        print(f"\n回填完成：{n} 个项目。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
