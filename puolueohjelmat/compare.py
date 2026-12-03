"""`compare --topic`: per party, what its programmes say on a topic next to how its groups voted
on topic-matched decisions in the decisions input.

The two halves are joined only by topic. Nothing here reads a vote as for or against a
programme line: a vote gets a direction relative to a passage only from a validated row of the
judged ledger (config/assessments.yaml). Every other vote is "related, direction unassessed",
or "direction unknown" when the record states no meaning for yes and no.
"""

from __future__ import annotations

import sqlite3

from . import decisions, ledger
from .config import TOPICS_JSON, PartyIndex
from .topics import ACTIVE, Matcher, taxonomy

CALLER_MUST = [
    (
        "Programme text never implies a vote direction: a party writing about a topic says "
        "nothing about which side of a given vote it took or should have taken."
    ),
    (
        "Decisions are matched to the topic by keywords in their title or proposal text, or by "
        "the adapter's own topics: relevance, not stance. Read each vote's yes_label/no_label "
        "and direction_evidence, and the record at source_url, before naming a position."
    ),
    (
        "Raw yes/no counts are not 'for'/'against': what yes meant is set per vote by the voting "
        "order in the record. Absent is absent, not opposed."
    ),
    (
        "A for/against reading exists only where `assessment` is set, from a validated ledger "
        "row with a verbatim quote of the decision's own text."
    ),
    "Programme year and vote date can be years apart; a 2026 programme does not bind a 2019 vote.",
]

SNIPPET = 260
ARENA_NAMES = {"parliament": "Parliament", "regional": "Regional councils", "municipal": "Municipal councils"}


def _snippet(text: str, matcher: Matcher, topic: str) -> str:
    pos = None
    for p in matcher.rules.get(topic, []):
        m = p.search(text)
        if m and (pos is None or m.start() < pos):
            pos = m.start()
    pos = pos or 0
    start = max(0, text.rfind(" ", 0, max(0, pos - 80)) + 1) if pos > 80 else 0
    s = " ".join(text[start : start + SNIPPET].split())
    return ("…" if start else "") + s + ("…" if start + SNIPPET < len(text) else "")


def _pages(a, b) -> str | None:
    if a is None:
        return None
    return f"s. {a}" if a == b or b is None else f"s. {a}–{b}"


def passages(conn: sqlite3.Connection, matcher: Matcher, topic: str, party: str) -> list[dict]:
    rows = conn.execute(
        f"""SELECT d.doc_id, d.kind, d.election, d.year, d.title, d.url, s.section_id, s.heading,
                   s.path, s.page_start, s.page_end, s.text, t.in_heading, t.body_hits, t.terms
            FROM section_topics t JOIN sections s USING (section_id) JOIN documents d USING (doc_id)
            WHERE {ACTIVE} AND t.topic = ?
              AND (d.party = ? OR (d.kind = 'hallitusohjelma' AND ',' || d.coalition || ',' LIKE ?))
            ORDER BY d.year DESC, d.doc_id, s.ord""",
        (topic, party, f"%,{party},%"),
    ).fetchall()
    return [
        {
            "doc_id": r["doc_id"], "title": r["title"], "kind": r["kind"],
            "election": r["election"], "year": r["year"], "url": r["url"],
            "via": "coalition" if r["kind"] == "hallitusohjelma" else "party",
            "section_id": r["section_id"], "heading": r["heading"], "path": r["path"],
            "pages": _pages(r["page_start"], r["page_end"]),
            "match": {"in_heading": bool(r["in_heading"]), "body_hits": r["body_hits"], "terms": r["terms"]},
            "snippet": _snippet(r["text"], matcher, topic),
        }
        for r in rows
    ]


def _majority(g: dict) -> str | None:
    """'yes' / 'no' when one side has more than half of the group's cast votes (yes + no +
    abstain), else None: abstentions count against both sides, absences are not votes."""
    y, n, a = (g.get(k) or 0 for k in ("yes", "no", "abstain"))
    cast = y + n + a
    return "yes" if 2 * y > cast else "no" if 2 * n > cast else None


def _assess(rows: list[ledger.Assessment], decision_id: str, docs: set[str], side: str | None) -> dict | None:
    for a in rows:
        if a.decision_id == decision_id and a.doc_id in docs:
            reading = ("no group majority" if side is None
                       else "with passage" if side == a.passage_side else "against passage")
            return {"doc_id": a.doc_id, "passage": a.passage, "passage_side": a.passage_side,
                    "group_side": side, "reading": reading, "quote": a.quote,
                    "rationale": a.rationale, "judged_by": a.judged_by}
    return None


def _status(direction_known: bool, assessment: dict | None) -> str:
    if assessment:
        return f"assessed: {assessment['reading']}"
    return "related, direction unassessed" if direction_known else "related, direction unknown"


def compare(
    conn: sqlite3.Connection, index: PartyIndex, matcher: Matcher, topic: str,
    parties: list[str], dec: sqlite3.Connection | None, since: str | None = None,
    until: str | None = None, arenas: list[str] | None = None,
    jurisdictions: list[str] | None = None, assessments: list[ledger.Assessment] | None = None,
) -> dict:
    tax = taxonomy() if TOPICS_JSON.exists() else {}
    if topic not in matcher.rules:
        raise KeyError(f"unknown topic {topic!r}")
    assessments = assessments or []
    found = decisions.topic_decisions(dec, matcher, topic, since, until, arenas, jurisdictions) if dec is not None else []
    out = []
    for code in parties:
        p = index.get(code)
        ps = passages(conn, matcher, topic, p.code)
        docs = {x["doc_id"] for x in ps}
        by_arena: dict[str, list[dict]] = {}
        for d in found:
            g = d.groups.get(p.code)
            if not g or not ((g["yes"] or 0) + (g["no"] or 0) + (g["abstain"] or 0)):
                continue
            a = _assess(assessments, d.decision_id, docs, _majority(g))
            by_arena.setdefault(d.arena, []).append({
                "decision_id": d.decision_id, "arena": d.arena, "body": d.body,
                "jurisdiction": d.jurisdiction, "date": d.date, "item_title": d.item_title,
                "yes_label": d.yes_label, "no_label": d.no_label,
                "direction_evidence": d.direction_evidence, "direction_known": d.direction_known,
                "group": g, "suspect": d.suspect,
                "source_url": d.source_url, "matched_on": d.matched_on, "terms": d.terms,
                "assessment": a, "status": _status(d.direction_known, a),
            })
        out.append({
            "party": p.code, "name": p.name, "passages": ps,
            "votes": {
                arena: {
                    "votes": rows, "n": len(rows),
                    "with_direction": sum(1 for r in rows if r["direction_known"]),
                    "suspect": sum(1 for r in rows if r["suspect"]),
                    "assessed": sum(1 for r in rows if r["assessment"]),
                    "jurisdictions": sorted({r["jurisdiction"] for r in rows if r["jurisdiction"]}),
                }
                for arena, rows in sorted(by_arena.items(), key=lambda kv: decisions.ARENAS.index(kv[0]) if kv[0] in decisions.ARENAS else 9)
            },
        })
    return {
        "topic": topic,
        "topic_name": tax.get(topic, {}).get("label"),
        "topic_area": tax.get(topic, {}).get("area"),
        "since": since,
        "until": until,
        "decisions_input": dec is not None,
        "topic_decisions": {a: sum(1 for d in found if d.arena == a) for a in sorted({d.arena for d in found})},
        "parties": out,
        "_meta": {
            "caller_must": CALLER_MUST,
            "matching": "adapter topics, else config/topics.yaml stems in item_title, or "
                        f"{decisions.BODY_MIN} hits in proposal_text",
            "ledger_rows_used": len(assessments),
        },
    }


def _trim(s: str | None, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def render(res: dict, passages_n: int = 5, votes_n: int = 8) -> str:
    L = [f"# {res['topic']} — {res['topic_name']}"]
    span = f"{res['since'] or 'all'} … {res['until'] or 'now'}"
    if res["decisions_input"]:
        counts = ", ".join(f"{a} {n}" for a, n in res["topic_decisions"].items()) or "none"
        L.append(f"decisions on topic ({span}): {counts}")
    else:
        L.append("no decisions input (--decisions PATH): programme passages only")
    for p in res["parties"]:
        L += ["", f"## {p['party']} — {p['name']}", ""]
        ps = p["passages"]
        L.append(f"Programme passages: {len(ps)} sections in {len({x['doc_id'] for x in ps})} documents")
        for x in ps[:passages_n]:
            where = ", ".join(filter(None, [x["pages"], f"§ {x['heading']}" if x["heading"] else None]))
            via = " [hallitusohjelma]" if x["via"] == "coalition" else ""
            L.append(f"- {x['year']} {x['title']}{via} ({where})")
            L.append(f"    “{_trim(x['snippet'], 240)}”")
            L.append(f"    {x['url']}")
        if len(ps) > passages_n:
            L.append(f"  … {len(ps) - passages_n} more (--passages N, or --json)")
        for arena, v in p["votes"].items():
            where = f" ({', '.join(v['jurisdictions'])})" if v["jurisdictions"] else ""
            L += ["", (f"{ARENA_NAMES.get(arena, arena)}{where}: {v['n']} topic votes with the "
                       f"group voting, {v['with_direction']} with yes/no meaning from the record, "
                       f"{v['suspect']} ⚠ suspect, {v['assessed']} assessed")]
            for r in sorted(v["votes"], key=lambda r: r["date"], reverse=True)[:votes_n]:
                g = r["group"]
                place = " / ".join(filter(None, [r["jurisdiction"], r["body"]]))
                L.append(f"- {r['date']} {place}: {_trim(r['item_title'], 90)}" + (" ⚠" if r["suspect"] else ""))
                L.append(f"    yes = {_trim(r['yes_label'], 60) or '?'} / no = {_trim(r['no_label'], 60) or '?'}")
                absent = "" if g["absent"] is None else f", absent {g['absent']}"
                terms = f" ({', '.join(r['terms'][:4])})" if r["terms"] else ""
                L.append(f"    group: yes {g['yes']}, no {g['no']}, abstain {g['abstain']}{absent} — "
                         f"{r['status']}; matched on {r['matched_on']}{terms}")
                L.append(f"    {r['source_url']}")
    L += ["", "Before drawing any conclusion:"] + [f"- {c}" for c in res["_meta"]["caller_must"]]
    return "\n".join(L)
