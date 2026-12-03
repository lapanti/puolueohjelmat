"""HTML -> sections, split at the page's own <h1>–<h4> headings.

Only the content root is read: the first of Pohtiva's `div.platform`, WordPress's
`.entry-content`, `<article>`, `<main>`, `<body>` that the page has. Inside it, navigation,
headers, footers, forms, scripts and elements whose class or id names a cookie banner, menu,
share bar or similar are skipped. HTML has no pages, so `page_start` stays None.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

from .sections import Extracted, Section, assign_paths, clean, fold_short

HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
BLOCK = {
    "p", "div", "li", "ul", "ol", "br", "tr", "td", "th", "table", "blockquote", "section",
    "dd", "dt", "h5", "h6", "figcaption", "pre",
}
SKIP_TAGS = {
    "script", "style", "nav", "footer", "header", "aside", "form", "noscript", "svg", "button",
    "iframe", "template", "select", "dialog",
}
SKIP_ATTR = re.compile(
    r"cookie|consent|gdpr|\bmenu|navbar|navigation|breadcrumb|share|social|newsletter|"
    r"sidebar|widget|related|comment|skip-link|screen-reader|banner|modal|popup|search",
    re.IGNORECASE,
)
VOID = {"br", "img", "hr", "meta", "link", "input", "source", "wbr", "area", "base", "col", "embed", "param", "track"}

ROOTS = [
    ("div", re.compile(r"\bplatform\b")),
    (None, re.compile(r"\bentry-content\b")),
    ("article", None),
    ("main", None),
    ("body", None),
]


ENOUGH = 1500  # a root candidate with this much text is taken; else the fullest candidate


def _roots_for(html: str) -> list[tuple[str | None, re.Pattern | None]]:
    out = []
    for tag, cls in ROOTS:
        if cls is not None:
            if re.search(r'class="[^"]*' + cls.pattern, html):
                out.append((tag, cls))
        elif re.search(rf"<{tag}[\s>]", html, re.IGNORECASE):
            out.append((tag, None))
    return out or [(None, None)]


class _Parser(HTMLParser):
    def __init__(self, root_tag: str | None, root_cls: re.Pattern | None):
        super().__init__(convert_charrefs=True)
        self.root_tag, self.root_cls = root_tag, root_cls
        self.root_depth: int | None = None  # same-tag nesting count inside the root
        self.root_name: str | None = None
        self.done = False
        self.roots: list[list[tuple[int, str]]] = []  # blocks of each root occurrence
        self.skip: list[tuple[str, int]] = []  # (tag, nesting) of skipped subtrees
        self.blocks: list[tuple[int, str]] = []  # (heading level or 0 for text, text)
        self.buf: list[str] = []
        self.heading: int | None = None
        self.title: str | None = None
        self._in_title = False

    def _flush(self) -> None:
        text = " ".join("".join(self.buf).split())
        self.buf = []
        if text:
            self.blocks.append((self.heading or 0, text))

    def _is_root(self, tag: str, attrs: dict) -> bool:
        if self.root_tag is None and self.root_cls is None:
            return tag == "body"
        if self.root_tag and tag != self.root_tag:
            return False
        if self.root_cls is not None:
            return bool(self.root_cls.search(attrs.get("class") or ""))
        return True

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        if self.done:
            return
        if self.root_depth is None:
            if self._is_root(tag, a):
                self.root_name, self.root_depth = tag, 1
            return
        if tag == self.root_name and tag not in VOID:
            self.root_depth += 1
        if self.skip:
            if tag == self.skip[-1][0] and tag not in VOID:
                self.skip[-1] = (tag, self.skip[-1][1] + 1)
            return
        marker = " ".join(filter(None, (a.get("class"), a.get("id"), a.get("role"))))
        if (tag in SKIP_TAGS or (marker and SKIP_ATTR.search(marker))) and tag not in VOID:
            self._flush()
            self.skip.append((tag, 1))
            return
        if tag in HEADINGS:
            self._flush()
            self.heading = HEADINGS[tag]
        elif tag in BLOCK:
            if self.heading is not None:
                self.buf.append(" ")
            else:
                self._flush()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if self.done or self.root_depth is None:
            return
        if self.skip:
            t, n = self.skip[-1]
            if tag == t:
                self.skip[-1] = (t, n - 1)
                if n - 1 == 0:
                    self.skip.pop()
            if tag == self.root_name:
                self.root_depth -= 1
            return
        if tag in HEADINGS and self.heading is not None:
            self._flush()
            self.heading = None
        elif tag in BLOCK and self.heading is None:
            self._flush()
        if tag == self.root_name:
            self.root_depth -= 1
            if self.root_depth == 0:
                # this occurrence is complete; a page may have several (one <article> per teaser)
                self._flush()
                self.roots.append(self.blocks)
                self.blocks, self.root_depth, self.heading, self.skip = [], None, None, []

    def handle_data(self, data):
        if self._in_title:
            self.title = (self.title or "") + data
        if self.done or self.root_depth is None or self.skip:
            return
        self.buf.append(data)


def parse_blocks(html: str) -> tuple[list[tuple[int, str]], str | None]:
    """Blocks of the content root: for the first root candidate holding ENOUGH text, its
    substantial occurrences in page order; else the fullest candidate."""
    size = lambda bl: sum(len(t) for _, t in bl)
    best: list[tuple[int, str]] = []
    title = None
    for tag, cls in _roots_for(html):
        p = _Parser(tag, cls)
        p.feed(html)
        p.close()
        p._flush()
        if p.blocks:
            p.roots.append(p.blocks)  # an unclosed root
        title = title or (" ".join(p.title.split()) if p.title else None)
        # some sites put each chapter in its own <article> (sfp.fi): keep every occurrence that
        # is substantial next to the largest, in page order; teasers stay out
        biggest = max((size(r) for r in p.roots), default=0)
        top = [b for r in p.roots if size(r) >= max(300, biggest // 10) for b in r]
        if size(top) >= ENOUGH:
            return top, title
        if size(top) > size(best):
            best = top
    return best, title


def extract(html: str) -> Extracted:
    blocks, _ = parse_blocks(html)
    sections: list[Section] = []
    cur = Section(heading="", level=0, text="")
    body: list[str] = []
    for level, text in blocks:
        if level:
            cur.text = clean("\n\n".join(body))
            if cur.text or cur.heading:
                sections.append(cur)
            cur, body = Section(heading=text, level=level, text=""), []
        else:
            body.append(text)
    cur.text = clean("\n\n".join(body))
    if cur.text or cur.heading:
        sections.append(cur)
    method = "html-headings" if any(s.level for s in sections) else "single"
    assign_paths(sections)
    sections = [s for s in fold_short(sections) if s.text]
    return Extracted(sections, method, None, [])
