"""PDF -> sections, from `pdftohtml -xml` (poppler): positioned text lines with font sizes, plus
the PDF outline when the document has one.

Split order, first that works:
1. `outline`  — the document's own bookmarks. A bookmark is placed at the line on its page whose
               text matches it (spaces ignored); failing that, at the top of the page.
2. `fontsize` — lines set clearly larger than the body text, short enough to be a heading.
3. `pages`    — one section per page, when (2) finds nothing usable: a single giant section, or
               more sections than pages (a designed layout whose large type is pull quotes).
Page numbers are physical page indexes (1-based), not the numbers printed on the pages.
"""

from __future__ import annotations

import html
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from .sections import Extracted, Section, assign_paths, clean, fold_short

HEADING_RATIO = 1.25  # heading font size >= body size * this
HEADING_MAX_CHARS = 160
REPEAT_SHARE = 0.3  # a line on >= this share of pages (and >= 3 pages) is a running header
RUNNING_MAX_CHARS = 100  # ... if it is short; a repeated paragraph is content


@dataclass
class Line:
    page: int
    top: int
    height: int
    size: float
    font: str
    text: str


def pdf_to_xml(path: Path) -> str:
    out = subprocess.run(
        ["pdftohtml", "-xml", "-i", "-q", "-stdout", "-enc", "UTF-8", str(path)],
        capture_output=True,
        check=True,
        timeout=600,
    )
    return out.stdout.decode("utf-8", errors="replace")


def _strip_markup(raw: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", raw))


_TEXT_RE = re.compile(r'<text top="(-?\d+)" left="-?\d+" width="\d+" height="(\d+)" font="(\d+)">(.*?)</text>', re.DOTALL)
_PAGE_RE = re.compile(r'<page number="(\d+)"[^>]*>(.*?)</page>', re.DOTALL)
_FONT_RE = re.compile(r'<fontspec id="(\d+)" size="(-?[\d.]+)"')


def parse_xml(xml: str) -> tuple[list[Line], int, list[tuple[int, int, str]]]:
    """Lines in content order, page count, outline as (level, page, title)."""
    fonts: dict[str, float] = {}
    lines: list[Line] = []
    pages = 0
    for m in _PAGE_RE.finditer(xml):
        page = int(m.group(1))
        pages = max(pages, page)
        body = m.group(2)
        for fid, size in _FONT_RE.findall(body):
            fonts[fid] = float(size)
        for top, height, font, raw in _TEXT_RE.findall(body):
            text = _strip_markup(raw)
            if not text.strip():
                continue
            lines.append(Line(page, int(top), int(height), fonts.get(font, 0.0), font, text))
    outline: list[tuple[int, int, str]] = []
    start = xml.find("<outline")
    if start != -1:
        end = xml.rfind("</outline>")
        try:
            root = ET.fromstring(xml[start : end + len("</outline>")])
        except ET.ParseError:
            root = None
        if root is not None:
            _walk_outline(root, 1, outline)
    return lines, pages, outline


def _walk_outline(node: ET.Element, level: int, out: list) -> None:
    for child in node:
        if child.tag == "item":
            page = child.get("page")
            title = " ".join("".join(child.itertext()).split())
            if page and page.isdigit() and title:
                out.append((level, int(page), title))
        elif child.tag == "outline":
            _walk_outline(child, level + 1, out)


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def drop_running(lines: list[Line], pages: int) -> list[Line]:
    """Remove page numbers and running headers/footers (same text, digits ignored, on many pages)."""
    key = lambda ln: re.sub(r"\d+", "#", _norm(ln.text))
    per_page: dict[str, set[int]] = {}
    for ln in lines:
        per_page.setdefault(key(ln), set()).add(ln.page)
    limit = max(3, int(pages * REPEAT_SHARE))
    repeated = {k for k, ps in per_page.items() if len(ps) >= limit and pages >= 3}
    return [
        ln
        for ln in lines
        if not re.fullmatch(r"\s*\d{1,4}\s*", ln.text)
        and not (len(ln.text) <= RUNNING_MAX_CHARS and key(ln) in repeated)
    ]


def body_size(lines: list[Line]) -> float:
    c: Counter[float] = Counter()
    for ln in lines:
        c[ln.size] += len(ln.text)
    return c.most_common(1)[0][0] if c else 0.0


def _join(lines: list[Line]) -> str:
    """Lines -> text: a paragraph break where the vertical gap is large or the page changes."""
    parts: list[str] = []
    prev: Line | None = None
    for ln in lines:
        if prev is not None:
            gap = ln.top - prev.top
            new_par = ln.page != prev.page or gap > 1.8 * max(prev.height, 1) or gap < 0
            parts.append("\n\n" if new_par else " ")
        parts.append(ln.text.strip())
        prev = ln
    return clean("".join(parts))


def _sections_from_marks(
    lines: list[Line], marks: list[tuple[int, int, str]]
) -> list[Section]:
    """marks: (line index, level, heading); lines before the first mark become a level-0 section."""
    marks = sorted(marks, key=lambda m: m[0])
    out: list[Section] = []
    bounds = [(0, 0, "")] + marks if not marks or marks[0][0] > 0 else marks
    for i, (start, level, heading) in enumerate(bounds):
        end = bounds[i + 1][0] if i + 1 < len(bounds) else len(lines)
        chunk = lines[start:end]
        if not chunk and not heading:
            continue
        body = chunk
        if heading and chunk:
            # drop the heading's own lines from the body
            n = 0
            acc = ""
            target = _norm(heading)
            while n < len(chunk) and len(acc) < len(target) and target.startswith(acc + _norm(chunk[n].text)):
                acc += _norm(chunk[n].text)
                n += 1
            body = chunk[n:]
        pages = [ln.page for ln in chunk]
        out.append(
            Section(
                heading=heading,
                level=level,
                text=_join(body),
                page_start=min(pages) if pages else None,
                page_end=max(pages) if pages else None,
            )
        )
    return out


def split_outline(lines: list[Line], outline: list[tuple[int, int, str]]) -> list[Section]:
    first_on_page: dict[int, int] = {}
    for i, ln in enumerate(lines):
        first_on_page.setdefault(ln.page, i)
    marks = []
    used: set[int] = set()
    for level, page, title in outline:
        target = _norm(title)
        idx = None
        for i in range(first_on_page.get(page, len(lines)), len(lines)):
            if lines[i].page != page:
                break
            # the heading may wrap over several lines: join until the target is covered
            acc, j = "", i
            while j < len(lines) and lines[j].page == page and len(acc) < len(target):
                acc += _norm(lines[j].text)
                j += 1
            if acc.startswith(target[: max(8, len(target) // 2)]) and i not in used:
                idx = i
                # the page's own spelling: bookmarks often lose the spaces at line breaks
                page_text = " ".join(ln.text.strip() for ln in lines[i:j])
                if _norm(page_text) == target:
                    title = page_text
                break
        heading = title
        if idx is None:
            # no matching line: the bookmark points at the page; start the section there
            idx = first_on_page.get(page)
            if idx is None:
                nxt = [p for p in first_on_page if p > page]
                idx = first_on_page[min(nxt)] if nxt else len(lines)
        if idx in used:
            continue
        used.add(idx)
        marks.append((idx, level, heading))
    return _sections_from_marks(lines, marks)


def split_fontsize(lines: list[Line]) -> list[Section]:
    base = body_size(lines)
    if not base:
        return []
    cand = [
        i
        for i, ln in enumerate(lines)
        if ln.size >= base * HEADING_RATIO
        and 2 < len(ln.text.strip()) <= HEADING_MAX_CHARS
        and re.search(r"[A-Za-zÅÄÖåäö]{3}", ln.text)
    ]
    # merge wrapped heading lines (same font, same page, consecutive)
    groups: list[list[int]] = []
    for i in cand:
        if groups:
            j = groups[-1][-1]
            a, b = lines[j], lines[i]
            if i == j + 1 and a.font == b.font and a.page == b.page and 0 <= b.top - a.top <= 2 * a.height:
                groups[-1].append(i)
                continue
        groups.append([i])
    sizes = sorted({round(lines[g[0]].size) for g in groups}, reverse=True)
    level_of = {s: min(i + 1, 3) for i, s in enumerate(sizes)}
    marks = [
        (g[0], level_of[round(lines[g[0]].size)], " ".join(lines[k].text.strip() for k in g))
        for g in groups
    ]
    return _sections_from_marks(lines, marks)


def split_pages(lines: list[Line]) -> list[Section]:
    by_page: dict[int, list[Line]] = {}
    for ln in lines:
        by_page.setdefault(ln.page, []).append(ln)
    return [
        Section(heading=f"s. {p}", level=1, text=_join(ls), page_start=p, page_end=p)
        for p, ls in sorted(by_page.items())
    ]


def _finish(sections: list[Section]) -> list[Section]:
    for s in sections:
        s.heading = " ".join(s.heading.split())
    assign_paths(sections)
    return [s for s in fold_short(sections) if s.text]


def extract_xml(xml: str) -> Extracted:
    lines, pages, outline = parse_xml(xml)
    lines = drop_running(lines, pages)
    notes = []
    if not lines:
        return Extracted([], "single", pages, ["no text layer (scanned PDF?)"])
    if len(outline) >= 3:
        secs = _finish(split_outline(lines, outline))
        if len(secs) >= 2:
            return Extracted(secs, "outline", pages, notes)
        notes.append("outline unusable")
    secs = _finish(split_fontsize(lines))
    if len(secs) >= 2 and len(secs) <= max(3 * pages, 6):
        return Extracted(secs, "fontsize", pages, notes)
    notes.append(f"fontsize split gave {len(secs)} sections for {pages} pages")
    if pages == 1:
        return Extracted([Section("", 0, _join(lines), 1, 1)], "single", pages, notes)
    return Extracted(_finish(split_pages(lines)), "pages", pages, notes)


def extract(path: Path) -> Extracted:
    return extract_xml(pdf_to_xml(path))
