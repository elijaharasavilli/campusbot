"""Pull searchable text out of uploaded files (PDF, Word, PowerPoint, Excel, text). Never raises."""

from __future__ import annotations

import io
import logging
import re
import zipfile

log = logging.getLogger(__name__)

MAX_CHARS = 150_000  # a big seating plan (500+ students) or a whole unit of course material
MAX_PAGES = 150


def _clean(text: str) -> str:
    lines = (re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in (text or "").split("\n"))
    return "\n".join(ln for ln in lines if ln)[:MAX_CHARS]


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:  # noqa: BLE001 - a locked PDF just has no searchable text
            return ""
    parts = []
    for page in reader.pages[:MAX_PAGES]:
        try:
            parts.append(_page_text(page))
        except Exception:  # noqa: BLE001 - one bad page shouldn't lose the rest
            continue
        if sum(len(p) for p in parts) > MAX_CHARS:
            break
    return "\n".join(parts)


def _page_text(page) -> str:
    """Layout mode keeps things where they are on the page: a hall heading stays above its own table (the plain
    mode can list two halls' headings in the wrong order). Seating tables get each seat labelled."""
    try:
        text = page.extract_text(extraction_mode="layout") or ""
    except Exception:  # noqa: BLE001 - older/odd PDFs: fall back to the plain mode
        text = ""
    if not text.strip():
        return page.extract_text() or ""
    return label_seats(text)


ROLL_TOKEN = re.compile(r"\b\d{2}[A-Z]{2,}[A-Z0-9]*\d{2,4}\b")
COL_HEAD = re.compile(r"(?:(DOOR|MID|WINDOW|WALL)\s*-?\s*)?\b(ROW|COLUMN|BENCH|COL)\s*-?\s*(\d{1,2})\b", re.I)


def label_seats(text: str) -> str:
    """'  33   24JUCS135 ' under a 'ROW 5' heading -> '33 24JUCS135 [Row 5, Seat 33]'.

    Uses the column positions of the layout text, so empty cells don't shift the rows."""
    out, heads = [], []
    for line in text.splitlines():
        found = list(COL_HEAD.finditer(line))
        if len(found) >= 2:
            heads = []
            for m in found:
                side = f" ({m.group(1).lower()} side)" if m.group(1) else ""
                heads.append(((m.start() + m.end()) / 2, f"{m.group(2).title()} {m.group(3)}{side}"))
            out.append(line)
            continue
        rolls = list(ROLL_TOKEN.finditer(line)) if heads else []
        if not rolls:
            out.append(line)
            continue
        pieces, last = [], 0
        for m in rolls:
            centre = (m.start() + m.end()) / 2
            label = min(heads, key=lambda h, c=centre: abs(h[0] - c))[1]
            before = re.search(r"(\d{1,4})\s*$", line[last:m.start()])
            seat = f", Seat {before.group(1)}" if before else ""
            pieces.append(line[last:m.end()] + f" [{label}{seat}]")
            last = m.end()
        pieces.append(line[last:])
        out.append("".join(pieces))
    return "\n".join(out)


def _xml_text(xml: bytes) -> str:
    text = re.sub(rb"<(a:p|w:p|/w:p|/a:p)[ >]", b"\n<", xml)  # paragraph breaks
    text = re.sub(rb"<[^>]+>", b" ", text)
    import html

    return html.unescape(text.decode("utf-8", "replace"))


def office_text(data: bytes) -> str:
    """.docx / .pptx / .xlsx are zip files full of XML."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        wanted = [n for n in names if n == "word/document.xml"]
        wanted += sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                         key=lambda n: int(re.findall(r"\d+", n)[-1]))
        wanted += [n for n in names if n == "xl/sharedStrings.xml"]
        for n in wanted:
            out.append(_xml_text(z.read(n)))
            if sum(len(x) for x in out) > MAX_CHARS:
                break
    return "\n".join(out)


def extract(data: bytes, file_name: str = "", mime: str = "") -> str:
    name = (file_name or "").lower()
    mime = (mime or "").lower()
    try:
        if name.endswith(".pdf") or mime == "application/pdf" or data[:5] == b"%PDF-":
            return _clean(pdf_text(data))
        if name.endswith((".docx", ".pptx", ".xlsx")) or data[:2] == b"PK":
            return _clean(office_text(data))
        if name.endswith((".txt", ".csv", ".md", ".json")) or mime.startswith("text/") or mime == "application/json":
            return _clean(data.decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001 - extraction is best-effort; the file is still saved
        log.warning("could not read text from %s: %s", file_name, e)
    return ""
