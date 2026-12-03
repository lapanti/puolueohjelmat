"""Deterministic topic tagging: the taxonomy in taxonomy/topics.json, the stems in
config/topics.yaml.

One matcher serves programme sections and recorded decisions, so a topic means the same stems
on both sides of a comparison. Tagging is relevance only, never direction.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import yaml

from .config import CONFIG, TOPICS_JSON

RULES_PATH = CONFIG / "topics.yaml"


@dataclass(frozen=True)
class Hit:
    topic: str
    in_heading: bool
    body_hits: int
    terms: tuple[str, ...]


class Matcher:
    def __init__(self, rules: dict[str, list[str]]):
        self.rules = {t: [re.compile(p, re.IGNORECASE) for p in pats] for t, pats in rules.items()}

    @classmethod
    def load(cls, path: Path = RULES_PATH) -> Matcher:
        return cls(yaml.safe_load(path.read_text(encoding="utf-8"))["topics"])

    def scan(self, text: str) -> dict[str, list[str]]:
        """topic -> every matched string in `text`."""
        out: dict[str, list[str]] = {}
        for topic, pats in self.rules.items():
            found = [m.group(0).lower() for p in pats for m in p.finditer(text)]
            if found:
                out[topic] = found
        return out

    def section(self, heading: str, path: str, text: str) -> list[Hit]:
        """A section is on a topic when a stem is in its own heading, or its body has at least
        2 + len(body) // 4000 hits. The enclosing headings (`path`) count only as context and
        never tag on their own: a chapter title would otherwise tag every subsection."""
        head = self.scan(heading)
        body = self.scan(text)
        need = 2 + len(text) // 4000
        hits = []
        for topic in sorted(set(head) | set(body)):
            n = len(body.get(topic, []))
            if topic in head or n >= need:
                terms = tuple(sorted(set(head.get(topic, []) + body.get(topic, []))))
                hits.append(Hit(topic, topic in head, n, terms))
        return hits

    def item(self, title: str, body: str = "", body_min: int = 2) -> list[Hit]:
        """A vote or council item: a stem in the title, or `body_min` hits in the body."""
        head = self.scan(title or "")
        b = self.scan(body or "")
        hits = []
        for topic in sorted(set(head) | set(b)):
            n = len(b.get(topic, []))
            if topic in head or n >= body_min:
                hits.append(Hit(topic, topic in head, n, tuple(sorted(set(head.get(topic, []) + b.get(topic, []))))))
        return hits


def taxonomy(path: Path = TOPICS_JSON) -> dict[str, dict]:
    """Topic id -> {area, label, covers}."""
    return json.loads(path.read_text(encoding="utf-8"))["topics"]


def areas(path: Path = TOPICS_JSON) -> dict[str, dict]:
    """Policy area id -> {label, sector}: the ministry sector a topic belongs to."""
    return json.loads(path.read_text(encoding="utf-8"))["areas"]


def validate(rules_path: Path = RULES_PATH, topics_path: Path = TOPICS_JSON) -> list[str]:
    data = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
    problems = []
    if not topics_path.exists():
        return [f"{topics_path} missing"]
    tax = taxonomy(topics_path)
    known_areas = set(areas(topics_path))
    for slug, t in tax.items():
        if t.get("area") not in known_areas:
            problems.append(f"{slug}: unknown area {t.get('area')!r} in taxonomy/topics.json")
        if not t.get("label"):
            problems.append(f"{slug}: no label in taxonomy/topics.json")
    known = set(tax)
    rules = data.get("topics") or {}
    for slug in rules:
        if slug not in known:
            problems.append(f"topics.{slug}: not in taxonomy/topics.json")
    for slug in sorted(known - set(rules)):
        problems.append(f"{slug}: in taxonomy/topics.json but has no rules in config/topics.yaml")
    for slug, pats in rules.items():
        for p in pats:
            try:
                re.compile(p)
            except re.error as e:
                problems.append(f"topics.{slug}: bad regex {p!r}: {e}")
    return problems


def map_sections(conn: sqlite3.Connection, matcher: Matcher) -> int:
    conn.execute("DELETE FROM section_topics")
    rows = conn.execute("SELECT section_id, heading, path, text FROM sections WHERE toc = 0").fetchall()
    n = 0
    for r in rows:
        for h in matcher.section(r["heading"], r["path"], r["text"]):
            conn.execute(
                "INSERT INTO section_topics(section_id, topic, in_heading, body_hits, terms) VALUES (?,?,?,?,?)",
                (r["section_id"], h.topic, int(h.in_heading), h.body_hits, ",".join(h.terms)),
            )
            n += 1
    conn.commit()
    return n


# sections of documents that count: fetched, not a duplicate, not a table of contents
ACTIVE = "d.status = 'ok' AND d.duplicate_of IS NULL AND s.toc = 0"


def coverage(conn: sqlite3.Connection) -> dict:
    """Share of active sections (and characters) with at least one topic, per party and per topic."""
    total = conn.execute(
        f"SELECT count(*) n, sum(s.chars) c FROM sections s JOIN documents d USING(doc_id) WHERE {ACTIVE}"
    ).fetchone()
    mapped = conn.execute(
        f"SELECT count(*) n, sum(s.chars) c FROM sections s JOIN documents d USING(doc_id) WHERE {ACTIVE} "
        "AND EXISTS (SELECT 1 FROM section_topics t WHERE t.section_id = s.section_id)"
    ).fetchone()
    per_party = conn.execute(
        f"""SELECT coalesce(d.party, 'hallitus') party, count(*) n,
               sum(EXISTS (SELECT 1 FROM section_topics t WHERE t.section_id = s.section_id)) mapped
            FROM sections s JOIN documents d USING(doc_id) WHERE {ACTIVE} GROUP BY 1 ORDER BY 2 DESC"""
    ).fetchall()
    per_topic = conn.execute(
        f"""SELECT t.topic, count(*) n, sum(t.in_heading) by_heading FROM section_topics t
            JOIN sections s USING(section_id) JOIN documents d USING(doc_id) WHERE {ACTIVE}
            GROUP BY 1 ORDER BY 2 DESC"""
    ).fetchall()
    topics_per_section = conn.execute(
        f"""SELECT k, count(*) FROM (SELECT s.section_id, count(t.topic) k FROM sections s
            JOIN documents d USING(doc_id) LEFT JOIN section_topics t USING(section_id)
            WHERE {ACTIVE} GROUP BY 1) GROUP BY k ORDER BY k"""
    ).fetchall()
    return {
        "sections": total["n"],
        "mapped": mapped["n"],
        "share": (mapped["n"] / total["n"]) if total["n"] else 0.0,
        "chars_share": (mapped["c"] / total["c"]) if total["c"] else 0.0,
        "per_party": [dict(r) for r in per_party],
        "per_topic": [dict(r) for r in per_topic],
        "topics_per_section": {k: n for k, n in topics_per_section},
    }


def unmapped(conn: sqlite3.Connection, party: str | None = None, limit: int = 50) -> list[sqlite3.Row]:
    q = f"""SELECT s.section_id, d.party, d.title, s.heading, s.page_start, s.chars
            FROM sections s JOIN documents d USING(doc_id) WHERE {ACTIVE}
            AND NOT EXISTS (SELECT 1 FROM section_topics t WHERE t.section_id = s.section_id)"""
    args: list = []
    if party:
        q += " AND d.party = ?"
        args.append(party)
    q += " ORDER BY s.chars DESC LIMIT ?"
    args.append(limit)
    return conn.execute(q, args).fetchall()
