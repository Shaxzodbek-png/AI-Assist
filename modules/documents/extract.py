# Fayldan matn ajratish. Har bo'lak "qayerdanligi" bilan: sahifa / slayd / varaq+qator / qator.
# Hech qanday makro yoki kod ishga tushirilmaydi - kutubxonalar faqat o'qiydi.
import csv
import io
import os

MAX_CHARS = 2_000_000     # bundan ko'p matn o'qilmaydi
MAX_ROWS = 5000           # jadval varag'i / CSV uchun
ROWS_PER_SEGMENT = 40
SCANNED_MIN_CHARS = 30    # sahifada bundan kam matn - skaner qilingan deb hisoblanadi

KINDS = {".pdf": "pdf", ".docx": "docx", ".pptx": "pptx", ".xlsx": "xlsx", ".xlsm": "xlsx",
         ".csv": "csv", ".txt": "txt", ".md": "txt", ".log": "txt",
         ".jpg": "image", ".jpeg": "image", ".png": "image", ".webp": "image"}


def kind_of(filename):
    return KINDS.get(os.path.splitext(filename or "")[1].lower())


def _seg(text, loc):
    return {"text": text.strip(), "loc": loc}


def _decode(raw):
    for enc in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _limit(segments):
    out, total = [], 0
    for s in segments:
        if not s["text"]:
            continue
        if total + len(s["text"]) > MAX_CHARS:
            out.append(_seg(s["text"][:MAX_CHARS - total], s["loc"] + " (qisqartirildi)"))
            break
        out.append(s)
        total += len(s["text"])
    return out


def extract_pdf(path):
    """(segmentlar, sahifalar soni, skaner sahifalar ro'yxati)."""
    segments, scanned, pages = [], [], 0
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            pages = len(pdf.pages)
            for i, page in enumerate(pdf.pages, 1):
                text = page.extract_text() or ""
                for table in page.extract_tables() or []:
                    rows = [" | ".join(c or "" for c in row) for row in table if any(row)]
                    if rows:
                        text += "\n[jadval]\n" + "\n".join(rows)
                if len(text.strip()) < SCANNED_MIN_CHARS:
                    scanned.append(i)
                else:
                    segments.append(_seg(text, f"sahifa {i}"))
    except Exception:  # pdfplumber o'qiy olmasa - pypdf
        from pypdf import PdfReader
        reader = PdfReader(path)
        pages, segments, scanned = len(reader.pages), [], []
        for i, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            if len(text.strip()) < SCANNED_MIN_CHARS:
                scanned.append(i)
            else:
                segments.append(_seg(text, f"sahifa {i}"))
    return segments, pages, scanned


def extract_docx(path):
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    doc = Document(path)
    segments, buf, n = [], [], 0
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            t = Paragraph(child, doc).text
            if t.strip():
                n += 1
                buf.append(t)
        elif tag == "tbl":
            rows = [" | ".join(c.text.strip() for c in r.cells) for r in Table(child, doc).rows]
            buf.append("[jadval]\n" + "\n".join(rows))
        if sum(len(b) for b in buf) > 3000:
            segments.append(_seg("\n".join(buf), f"paragraf {max(1, n - len(buf) + 1)}-{n}"))
            buf = []
    if buf:
        segments.append(_seg("\n".join(buf), f"paragraf {max(1, n - len(buf) + 1)}-{n}"))
    return segments, None


def extract_pptx(path):
    from pptx import Presentation
    prs = Presentation(path)
    segments = []
    for i, slide in enumerate(prs.slides, 1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                parts.append("[jadval]\n" + "\n".join(" | ".join(c.text for c in r.cells) for r in shape.table.rows))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            parts.append("[izoh] " + slide.notes_slide.notes_text_frame.text)
        if parts:
            segments.append(_seg("\n".join(parts), f"slayd {i}"))
    return segments, len(prs.slides)


def _rows_to_segments(rows, loc_prefix):
    segments, batch, start = [], [], 1
    for n, row in enumerate(rows, 1):
        if n > MAX_ROWS:
            segments.append(_seg(f"... {MAX_ROWS} qatordan keyingisi o'qilmadi", f"{loc_prefix}qator {n}+"))
            break
        cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
        if cells:
            batch.append(" | ".join(cells))
        if len(batch) >= ROWS_PER_SEGMENT:
            segments.append(_seg("\n".join(batch), f"{loc_prefix}qator {start}-{n}"))
            batch, start = [], n + 1
    if batch:
        segments.append(_seg("\n".join(batch), f"{loc_prefix}qator {start}-{n}"))
    return segments


def extract_xlsx(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)  # formula emas, qiymat
    segments = []
    try:
        for ws in wb.worksheets:
            segments += _rows_to_segments(ws.iter_rows(values_only=True), f"varaq '{ws.title}', ")
    finally:
        wb.close()
    return segments, len(wb.sheetnames)


def extract_csv(path):
    with open(path, "rb") as f:
        text = _decode(f.read(MAX_CHARS * 2))
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return _rows_to_segments(csv.reader(io.StringIO(text), dialect), ""), None


def extract_txt(path):
    with open(path, "rb") as f:
        lines = _decode(f.read(MAX_CHARS * 2)).splitlines()
    segments = []
    for i in range(0, len(lines), ROWS_PER_SEGMENT):
        part = "\n".join(lines[i:i + ROWS_PER_SEGMENT])
        if part.strip():
            segments.append(_seg(part, f"qator {i + 1}-{min(i + ROWS_PER_SEGMENT, len(lines))}"))
    return segments, None


def extract(path, kind):
    """{"segments": [...], "pages": int|None, "scanned_pages": [...]}"""
    if kind == "pdf":
        segs, pages, scanned = extract_pdf(path)
        return {"segments": _limit(segs), "pages": pages, "scanned_pages": scanned}
    fn = {"docx": extract_docx, "pptx": extract_pptx, "xlsx": extract_xlsx,
          "csv": extract_csv, "txt": extract_txt}[kind]
    segs, pages = fn(path)
    return {"segments": _limit(segs), "pages": pages, "scanned_pages": []}
