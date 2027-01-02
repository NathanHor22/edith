"""Read-only agenda adapters. Imported content is always previewed before use."""
import base64
import csv
import io
import json
import os
import re
import subprocess
import shutil
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from zipfile import ZipFile

import httpx

LIMIT = 4 * 1024 * 1024


class Description(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.script = None
        self.meta = ""
        self.event = {}

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "meta" and attr.get("property", attr.get("name")) in ("og:description", "description"):
            self.meta = attr.get("content") or ""
        if tag in ("br", "p", "li", "div", "h2", "h3", "tr"):
            self.lines.append("\n")
        if tag in ("script", "style"):
            self.script = attr.get("type", "ignore") if tag == "script" else "ignore"

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.script = None

    def handle_data(self, data):
        if self.script == "application/ld+json":
            try:
                obj = json.loads(data)
                if isinstance(obj, dict) and obj.get("@type") == "Event":
                    self.event = obj
                    if isinstance(obj.get("description"), str) and obj["description"]:
                        self.meta = obj["description"]
            except ValueError:
                pass
        elif self.script is None:
            self.lines.append(data)


def _clean(text):
    return text.replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")


def _fetch_luma(value):
    # API credentials only go to the fixed API origin, never to public links.
    managed = re.fullmatch(r"evt-[a-zA-Z0-9_-]{1,96}", value)
    url = "https://public-api.luma.com/v1/events/get?event_id=" + value if managed else value
    headers = {}
    if managed:
        headers["x-luma-api-key"] = os.environ["LUMA_API_KEY"]
    with httpx.Client(timeout=5, follow_redirects=False) as client:
        for _ in range(3):
            parsed = urlsplit(url)
            if not managed and (parsed.scheme != "https" or parsed.netloc not in {"lu.ma", "luma.com"}
                                or not re.fullmatch("/[a-zA-Z0-9_-]+/?", parsed.path)):
                raise ValueError("Use a Luma event link")
            with client.stream("GET", url, headers=headers) as response:
                if not managed and response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                buf = bytearray()
                for chunk in response.iter_bytes(65536):
                    buf.extend(chunk)
                    if len(buf) > LIMIT:
                        raise ValueError("Page too large")
                if managed:
                    obj = json.loads(buf)
                    return _clean(obj.get("event", obj)["description"]), {}
                page = Description()
                page.feed(buf.decode("utf-8", errors="replace"))
                candidates = [_clean(page.meta), _clean("".join(page.lines))]
                text = max(candidates, key=lambda s: sum(bool(LINE.match(t.strip())) for t in s.splitlines()))
                return text, page.event
    raise ValueError("Paste the programme from the event page")


def luma(value):
    return _fetch_luma(value)[0]


def luma_preview(value, known):
    """Only a review draft. Never infer a speaker or invent a running order."""
    text, event = _fetch_luma(value)
    timed = any(LINE.match(line.strip()) for line in text.splitlines())
    draft = preview(text, known) if timed else None
    if not event.get("startDate") or not event.get("endDate"):
        if draft:
            return draft
        raise ValueError("Missing event hours")
    start, end = (datetime.fromisoformat(event[k]) for k in ("startDate", "endDate"))
    if (not start.tzinfo or not end.tzinfo or start.date() != end.date()
            or start.utcoffset() != end.utcoffset() or end <= start
            or start.utcoffset().total_seconds() % 900):
        raise ValueError("Paste the timed sessions for a single day and timezone")
    offset = int(start.utcoffset().total_seconds() // 60)
    if not -720 <= offset <= 840:
        raise ValueError("Check event timezone")
    if not draft:
        title = " ".join(str(event.get("name") or "Event").replace("|", " ").split())[:120]
        draft = preview(f"{start:%H:%M}-{end:%H:%M} {title} | | Main | | talk", known)
    draft["luma"] = dict(day=start.date().isoformat(), offset=offset, single=not timed,
                         hours=f"{start:%H:%M}–{end:%H:%M}")
    return draft


def extract(name, data):
    b = base64.b64decode(data, validate=True)
    if not b or len(b) > LIMIT:
        raise ValueError("Use a document under 4 MB")
    ext = name.lower().split(".")[-1]
    stream = io.BytesIO(b)
    if ext in ("docx", "xlsx"):
        with ZipFile(stream) as archive:
            if len(archive.filelist) > 1000 or sum(f.file_size for f in archive.filelist) > 32 * LIMIT:
                raise ValueError("Document too large")
        stream.seek(0)
    if ext == "pdf":
        from pypdf import PdfReader
        pdf = PdfReader(stream)
        if len(pdf.pages) > 32:
            raise ValueError("Use the agenda pages only")
        return "\n".join(p.extract_text() or "" for p in pdf.pages)
    if ext == "docx":
        from docx import Document
        doc = Document(stream)
        rows = [" | ".join(cell.text for cell in row.cells) for table in doc.tables for row in table.rows]
        return "\n".join([p.text for p in doc.paragraphs] + rows)
    if ext == "xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            return "\n".join(" | ".join(str(c) if c is not None else "" for c in row).rstrip(" |")
                             for row in wb.active.iter_rows(max_row=200, max_col=6, values_only=True))
        finally:
            wb.close()
    if ext in ("png", "jpg", "jpeg") and shutil.which("tesseract"):
        return subprocess.run(["tesseract", "stdin", "stdout"], input=b, capture_output=True,
                              timeout=10, check=True).stdout.decode("utf8")
    if ext == "csv":
        rows = list(csv.reader(io.StringIO(b.decode("utf-8-sig"))))
        if rows and rows[0][:4] == ["start", "minutes", "title", "room"]:
            from datetime import timedelta
            lines = []
            for start, minutes, title, room, *_ in rows[1:]:
                s = datetime.fromisoformat(start)
                e = s + timedelta(minutes=int(minutes))
                lines.append(f"{s:%H:%M}-{e:%H:%M} {title} | | {room}")
            return "\n".join(lines)
        return "\n".join(" | ".join(row) for row in rows)
    if ext == "txt":
        return b.decode("utf-8-sig")
    raise ValueError("Unsupported document or OCR unavailable")


TIME = r"(?:\d{1,2}[:.]\d{2}(?::00)?(?:\s*[ap]m)?|\d{1,2}\s*[ap]m)"
LINE = re.compile(rf"^[\s•*-]*({TIME})(?:\s*(?:-|–|—|to|\|)\s*({TIME}))?\s*(?:[|\-–—:]\s*|\s+)(.+)$", re.I)


def minutes(text):
    raw = text.lower().replace(" ", "").replace(".", ":")
    suffix = raw[-2:] if raw.endswith(("am", "pm")) else ""
    fields = raw.removesuffix(suffix).split(":")
    h, m = int(fields[0]), int(fields[1]) if len(fields) > 1 else 0
    if m >= 60 or h > 23 or (suffix and not 1 <= h <= 12):
        raise ValueError("Invalid time")
    return ((h % 12 + 12 * (suffix == "pm")) if suffix else h) * 60 + m


def preview(text, known):
    """Text grammar: time[-end] title | speaker | room | badge code | type."""
    rows, omitted = [], 0
    if len(text) > 150000:
        raise ValueError("Paste only the timed sessions")
    for line in _clean(text).splitlines():
        m = LINE.match(line.strip())
        if not m:
            omitted += bool(line.strip())
            continue
        start, end, content = m.groups()
        parts = [s.strip() for s in content.split("|")]
        if len(parts) == 1 and " - " in content:
            speaker, title = content.split(" - ", 1)
            parts = [title.strip(), speaker.strip()]
        title, speaker, room, code, kind = (parts + [""]*4)[:5]
        if not title or len(parts) > 5:
            raise ValueError("Check session columns")
        if not kind:
            kind = ("fixed" if re.search(r"\b(lunch|closing)\b", title, re.I) else
                    "break" if re.search(r"\b(break|registration|networking|mixer)\b", title, re.I) else
                    "qa" if re.search(r"\bq\s*&\s*a\b", title, re.I) else "talk")
        if not code and speaker:
            matches = [k for k, value in known.items() if value.casefold() == speaker.casefold()]
            if len(matches) == 1:
                code = matches[0]
        rows.append(dict(start=minutes(start), end=minutes(end) if end else None,
                         title=title[:120], room=(room or "Main")[:45], speaker=speaker[:80],
                         code=code.upper(), kind=kind.lower()))
    if not 1 <= len(rows) <= 24:
        raise ValueError("Supply one day with 1 to 24 timed sessions")
    estimated = rows[-1]["end"] is None
    for i, row in enumerate(rows):
        limit = rows[i+1]["start"] if i+1 < len(rows) else 1439
        if row["end"] is None:
            row["end"] = min(limit, row["start"] + 30) if i+1 == len(rows) else limit
        if not row["start"] < row["end"] <= limit or row["kind"] not in ("talk", "break", "fixed", "qa"):
            raise ValueError("Check overlaps, time order and session types")
        if row["code"] and row["code"] not in known:
            raise ValueError("Check the speaker badge code")
    return dict(rows=rows, omitted=omitted, estimated=estimated)
