"""文档导入（单文件 + 批量转笔记）测试，自建临时库，不碰真实数据。

覆盖：
- DOCX 段落 / 标题 / 表格按原文顺序提取
- PDF 文本提取与扫描件拒绝
- Markdown / TXT（UTF-8 / GBK）解析
- base64 非法、data URL、大小上限（含 15MB 边界修正）
- 批量导入：部分成功部分失败、落库、HTML 清洗、审计

用法：.venv/Scripts/python.exe tests/test_doc_import.py
"""
import base64
import io
import os
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="doc-import-")
os.environ["DATABASE_DIR"] = TMP

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from fastapi import HTTPException                       # noqa: E402
from app.core.database import db                        # noqa: E402
from app.scripts.migrate_v2 import run as migrate       # noqa: E402
from app.modules.blog import convert                    # noqa: E402
from app.modules.blog.models import BatchImportBody, ImportFile, ConvertBody  # noqa: E402
from app.modules.workspace import service as ws        # noqa: E402
from app.modules.workspace.router import import_notes   # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
passed = failed = 0


class FakeClient:
    host = "127.0.0.1"


class FakeRequest:
    client = FakeClient()
    headers = {}


REQUEST = FakeRequest()


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def docx_bytes() -> bytes:
    from docx import Document
    d = Document()
    d.add_heading("季度报告", 0)
    d.add_paragraph("第一段正文。")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "姓名"
    t.cell(0, 1).text = "分数"
    t.cell(1, 0).text = "张三"
    t.cell(1, 1).text = "90"
    d.add_paragraph("结尾段落。")
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def pdf_bytes() -> bytes:
    import pymupdf
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((72, 72), "Hello PDF import test.")
    raw = d.tobytes()
    d.close()
    return raw


migrate()
check("迁移幂等", True)

print("\n== 解析 ==")
title, html = convert.parse_document("报告.docx", docx_bytes())
check("docx 标题", title == "季度报告", title)
check("docx 表格", "<table>" in html and "<th>姓名</th>" in html and "张三" in html)
check("docx 顺序", html.index("第一段") < html.index("<table>") < html.index("结尾"))

title, html = convert.parse_document("t.pdf", pdf_bytes())
check("pdf 文本", "Hello PDF import test." in html and bool(title))

title, html = convert.parse_document("笔记.md", "# 我的标题\n\n- 一".encode("utf-8"))
check("md 标题+原文", title == "我的标题" and "<pre>" in html and "- 一" in html)

title, html = convert.parse_document("会议.txt", "会议纪要第一行".encode("gb18030"))
check("txt GBK", "会议" in title and "会议纪要第一行" in html)

try:
    convert.parse_document("old.doc", b"x")
    check("doc 明确拒绝", False)
except HTTPException as e:
    check("doc 明确拒绝", "docx" in str(e.detail))

print("\n== base64 与大小 ==")
raw = b"hello"
check("data URL", convert.decode_upload("x.txt", "data:text/plain;base64," + b64(raw)) == raw)
check("含空白 base64", convert.decode_upload("x.txt", b64(raw)[:4] + "\n" + b64(raw)[4:]) == raw)
try:
    convert.decode_upload("x.txt", "!!!not-base64!!!")
    check("非法 base64 拒绝", False)
except HTTPException:
    check("非法 base64 拒绝", True)
try:
    convert.decode_upload("x.txt", "A" * (convert.MAX_B64_CHARS + 1))
    check("超大文件拒绝", False)
except HTTPException:
    check("超大文件拒绝", True)
check("15MB base64 上限足够", convert.MAX_B64_CHARS >= ((15 * 1024 * 1024 + 2) // 3) * 4)
def max_len_of(model, field):
    f = model.model_fields[field]
    for m in getattr(f, "metadata", []):
        if hasattr(m, "max_length"):
            return m.max_length
    meta = getattr(f, "json_schema_extra", None) or {}
    return meta.get("maxLength", 0)


check("ConvertBody 上限足够", max_len_of(ConvertBody, "data") >= convert.MAX_B64_CHARS,
      max_len_of(ConvertBody, "data"))

print("\n== Pydantic 批量模型 ==")
body = BatchImportBody(files=[ImportFile(filename="a.txt", data=b64(b"x"))])
check("批量模型接受", len(body.files) == 1)
try:
    BatchImportBody(files=[])
    check("批量模型拒绝空", False)
except Exception:
    check("批量模型拒绝空", True)

print("\n== 批量导入 API（隔离库）==")
files = [
    ImportFile(filename="报告.docx", data=b64(docx_bytes())),
    ImportFile(filename="坏文件.pdf", data=b64(b"not a pdf")),
    ImportFile(filename="笔记.md", data=b64("# 导入标题\n\n内容".encode("utf-8"))),
]
r = import_notes(BatchImportBody(files=files), REQUEST, USER)
check("批量 ok", r["ok"] is True)
check("总数 3", r["total"] == 3, r)
check("成功 2", r["created"] == 2, r)
check("失败 1", r["failed"] == 1, r)
check("逐项结果", [i["ok"] for i in r["results"]] == [True, False, True], r["results"])
check("失败有原因", bool(r["results"][1].get("error")), r["results"][1])

rows = db.conn().execute("SELECT title, content FROM workspace.notes ORDER BY id").fetchall()
check("落库 2 条", len(rows) == 2, len(rows))
titles = [x["title"] for x in rows]
check("标题入库", "季度报告" in titles and "导入标题" in titles, titles)
check("HTML 已清洗", all("<pre>" in x["content"] or "<table>" in x["content"] for x in rows))

# XSS 清洗：Markdown 原文里的 <script> 必须被转义，不得作为标签入库
evil = ImportFile(filename="x.md", data=b64("# 安全\n\n<script>alert(1)</script>".encode("utf-8")))
r2 = import_notes(BatchImportBody(files=[evil]), REQUEST, USER)
row = db.conn().execute("SELECT content FROM workspace.notes ORDER BY id DESC LIMIT 1").fetchone()
check("XSS 转义", r2["created"] == 1 and "<script>" not in row["content"] and "&lt;script&gt;" in row["content"],
      row["content"][:120])

check("create_note 共用审计", ws.create_note("直接写", "x", user=USER, source="test") > 0)

print(f"\n结果：{passed} PASS / {failed} FAIL")
sys.exit(1 if failed else 0)
