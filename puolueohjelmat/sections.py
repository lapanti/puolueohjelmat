"""The shape every extractor produces: a document split into sections by its own headings."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# A section whose body is shorter than this is folded into the next one: a heading with no
# text of its own (a part title, a pull quote set in a large font) is context, not a section.
MIN_BODY = 120


@dataclass
class Section:
    heading: str
    level: int  # 1 = top; 0 = text before the first heading
    text: str
    page_start: int | None = None  # physical PDF page, 1-based; None for HTML
    page_end: int | None = None
    path: list[str] = field(default_factory=list)  # enclosing headings, outermost first


@dataclass
class Extracted:
    sections: list[Section]
    split_method: str  # outline | fontsize | html-headings | pages | single
    pages: int | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def chars(self) -> int:
        return sum(len(s.text) for s in self.sections)


_WS = re.compile(r"[ \t ]+")
_TOC_HEAD = re.compile(r"^\s*(sisällys|sisältö|sisällysluettelo|innehåll|table of contents)\b", re.IGNORECASE)


def is_toc(heading: str, text: str) -> bool:
    """A table of contents: so headed, or mostly dot leaders. It lists every chapter title, so
    tagging it would put the document on every topic it covers once more."""
    if _TOC_HEAD.match(heading or "") or _TOC_HEAD.match(text[:40]):
        return True
    leaders = len(re.findall(r"\.{5,}|(?:\. ){4,}", text))
    return leaders >= 5 and leaders * 120 > len(text)


def clean(text: str) -> str:
    text = text.replace("­", "")  # soft hyphen
    lines = [_WS.sub(" ", ln).strip() for ln in text.split("\n")]
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def fold_short(sections: list[Section], min_body: int = MIN_BODY) -> list[Section]:
    """Fold sections with almost no body into the following section; their heading and text go
    to the top of the follower's text, so nothing is lost from search. Run after
    `assign_paths`. The last section is never folded away."""
    out: list[Section] = []
    carry: list[Section] = []
    for i, s in enumerate(sections):
        last = i == len(sections) - 1
        if len(s.text) < min_body and not last:
            carry.append(s)
            continue
        if carry:
            lead = "\n\n".join(
                "\n".join(x for x in (c.heading, c.text) if x) for c in carry
            ).strip()
            s.text = (lead + "\n\n" + s.text).strip() if lead else s.text
            if carry[0].page_start is not None and s.page_start is not None:
                s.page_start = min(carry[0].page_start, s.page_start)
            carry = []
        out.append(s)
    return out


def assign_paths(sections: list[Section]) -> None:
    """Fill `path` from levels: each section's enclosing headings, outermost first."""
    stack: list[Section] = []
    for s in sections:
        while stack and stack[-1].level >= s.level:
            stack.pop()
        s.path = [p.heading for p in stack if p.heading] + s.path
        if s.level > 0:
            stack.append(s)
