"""Word / PDF / Markdown / TXT 转文章：从 v1.0 移植并扩展（含 zip 炸弹预检与错误泛化）。

支持的输入：
- .docx    Word 2007+（段落 / 标题 / 粗斜体 / 列表 / 表格）
- .pdf     文本型 PDF（扫描件无文本层时明确拒绝）
- .md/.markdown / .txt   纯文本、Markdown 原文保留为 <pre>，不丢格式
- .doc     旧版二进制 Word：无可用解析后端时给出明确引导（不静默失败）

约定：解析器返回 (title, html)；所有 HTML 由调用方经 sanitize_html 白名单清洗。
"""
import base64
import binascii
import html as html_mod
import io
import re

from fastapi import HTTPException

MAX_UPLOAD = 15 * 1024 * 1024             # 单文件 15MB 原始字节
MAX_B64_CHARS = ((MAX_UPLOAD + 2) // 3) * 4 + 1024  # base64 膨胀后上限（含空白）
MAX_DOCX_UNCOMPRESSED = 64 * 1024 * 1024  # docx 解压后总大小上限
MAX_TEXT_CHARS = 300_000                  # 文本类文件入库前字符上限


def _inline_runs(paragraph):
    """把 docx 段落的 run 转成带 <strong>/<em> 的行内 HTML。"""
    parts = []
    for run in paragraph.runs:
        text = html_mod.escape(run.text or "")
        if not text:
            continue
        if run.bold:
            text = f"<strong>{text}</strong>"
        if run.italic:
            text = f"<em>{text}</em>"
        parts.append(text)
    return "".join(parts) or html_mod.escape(paragraph.text or "")


def _cell_text(cell) -> str:
    """单元格内所有段落拼成行内文本；嵌套表格取纯文本。"""
    parts = []
    for para in cell.paragraphs:
        t = _inline_runs(para).strip()
        if t:
            parts.append(t)
    if not parts and getattr(cell, "tables", None):
        parts.append(html_mod.escape(cell.text or ""))
    return " ".join(parts)


def convert_docx(raw: bytes) -> tuple[str, str]:
    import zipfile

    with zipfile.ZipFile(io.BytesIO(raw)) as zf:  # 解析前预检：拒绝解压炸弹
        total = sum(info.file_size for info in zf.infolist())
        if total > MAX_DOCX_UNCOMPRESSED:
            raise ValueError(f"文档解压后过大（{total // 1048576}MB），疑似损坏或恶意构造")
    from docx import Document

    doc = Document(io.BytesIO(raw))
    title = (doc.core_properties.title or "").strip()
    blocks = []
    list_buffer = []  # (type, items)
    first_heading = ""

    def flush_list():
        nonlocal list_buffer
        if list_buffer:
            tag = "ol" if list_buffer[0][0] == "ol" else "ul"
            items = "".join(f"<li>{item}</li>" for _, item in list_buffer)
            blocks.append(f"<{tag}>{items}</{tag}>")
            list_buffer = []

    def handle_para(para):
        nonlocal title, first_heading
        text = para.text.strip()
        style = (para.style.name or "").lower() if para.style is not None else ""
        if not text:
            flush_list()
            return
        if style.startswith("title"):
            if not title:
                title = text
        elif style.startswith("heading 1"):
            flush_list()
            if not title:
                title = text
            if not first_heading:
                first_heading = text
            blocks.append(f"<h2>{html_mod.escape(text)}</h2>")
        elif style.startswith("heading 2"):
            flush_list()
            blocks.append(f"<h3>{html_mod.escape(text)}</h3>")
        elif style.startswith("heading"):
            flush_list()
            blocks.append(f"<h4>{html_mod.escape(text)}</h4>")
        elif "list number" in style:
            list_buffer.append(("ol", _inline_runs(para)))
        elif "list" in style:
            list_buffer.append(("ul", _inline_runs(para)))
        else:
            flush_list()
            blocks.append(f"<p>{_inline_runs(para)}</p>")

    def handle_table(table):
        rows = list(table.rows)
        if not rows:
            return
        # 首行若整行非空，视为表头（常见 Word 约定）
        head = rows[0]
        has_header = all(c.text.strip() for c in head.cells)
        def render_row(row, tag):
            cells = "".join(f"<{tag}>{_cell_text(c)}</{tag}>" for c in row.cells)
            return f"<tr>{cells}</tr>"
        body_rows = rows[1:] if has_header else rows
        parts = [render_row(head, "th")] if has_header else []
        parts += [render_row(r, "td") for r in body_rows]
        blocks.append("<table>" + "".join(parts) + "</table>")

    # 按文档真实顺序遍历段落与表格，避免表格被挪到文末
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag.endswith("}p"):
            handle_para(Paragraph(child, doc))
        elif child.tag.endswith("}tbl"):
            flush_list()
            handle_table(Table(child, doc))
    flush_list()
    if not title:
        title = first_heading
    if not blocks:
        raise HTTPException(status_code=400, detail="该 Word 文档没有可提取的文本内容")
    return title, "\n".join(blocks)


def convert_pdf(raw: bytes) -> tuple[str, str]:
    import pymupdf

    doc = pymupdf.open(stream=raw, filetype="pdf")
    title = (doc.metadata or {}).get("title") or ""
    paragraphs = []
    for page in doc:
        lines = [ln.strip() for ln in page.get_text("text").splitlines()]
        buf = []
        for ln in lines:
            if not ln:
                if buf:
                    paragraphs.append(" ".join(buf))
                    buf = []
                continue
            buf.append(ln)
            # 段落通常以句末标点收尾，遇到即断段
            if re.search(r"[。！？.!?]$", ln):
                paragraphs.append(" ".join(buf))
                buf = []
        if buf:
            paragraphs.append(" ".join(buf))
    doc.close()
    paragraphs = [p for p in paragraphs if p.strip()]
    if not paragraphs:
        raise HTTPException(status_code=400, detail="无法从该 PDF 中提取到文本内容（可能是扫描件或文件损坏）")
    if not title:
        title = paragraphs[0][:60]
    content = "\n".join(f"<p>{html_mod.escape(p)}</p>" for p in paragraphs)
    return title.strip(), content


def convert_text(raw: bytes, filename: str) -> tuple[str, str]:
    """Markdown / TXT：原文保留为 <pre>，标题取首个 # 或首行。"""
    text = None
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    if text is None:
        raise HTTPException(status_code=400, detail="文本编码无法识别（支持 UTF-8 / GBK / UTF-16）")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_TEXT_CHARS:
        raise HTTPException(status_code=400, detail=f"文本超过 {MAX_TEXT_CHARS // 10000} 万字上限")
    if not text:
        raise HTTPException(status_code=400, detail="文件内容为空")
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    title = ""
    if filename.lower().endswith((".md", ".markdown")):
        m = re.search(r"^#\s+(.+)$", text, re.M)
        if m:
            title = m.group(1).strip()
    if not title:
        title = re.sub(r"^#+\s*", "", first)[:60]
    content = f"<pre>{html_mod.escape(text)}</pre>"
    return title.strip() or "未命名笔记", content


def decode_upload(filename: str, b64: str) -> bytes:
    """解码 base64 请求体并做大小/类型预检；不合法直接抛 400。"""
    if not filename or not b64:
        raise HTTPException(status_code=400, detail="缺少文件名或文件内容")
    # 兼容 data URL: data:application/pdf;base64,XXXX
    if b64.startswith("data:"):
        if "," not in b64:
            raise HTTPException(status_code=400, detail="文件内容格式不正确")
        b64 = b64.split(",", 1)[1]
    compact = re.sub(r"\s+", "", b64)
    if len(compact) > MAX_B64_CHARS:
        raise HTTPException(status_code=400, detail="文件超过 15MB 限制")
    try:
        raw = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="文件内容解码失败（不是有效的 base64）")
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(status_code=400, detail="文件超过 15MB 限制")
    return raw


def parse_document(filename: str, raw: bytes) -> tuple[str, str]:
    """按扩展名分派解析器；错误信息泛化，细节进审计日志由调用方处理。"""
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "docx":
        return convert_docx(raw)
    if ext == "pdf":
        return convert_pdf(raw)
    if ext in ("md", "markdown", "txt"):
        return convert_text(raw, filename)
    if ext == "doc":
        raise HTTPException(status_code=400, detail="暂不支持旧版 .doc，请在 Word 中另存为 .docx 后再导入")
    raise HTTPException(status_code=400, detail="仅支持 .docx / .pdf / .md / .txt 文件")
