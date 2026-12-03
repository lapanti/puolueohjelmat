"""Fetch, extract and store documents: config entries, then the two harvesters, then dedup."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import subprocess
from datetime import UTC, datetime

from . import extract_html, extract_pdf
from .config import Source
from .harvest import Candidate
from .http import Fetcher, url_key
from .sections import Extracted, is_toc


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def make_logger(conn: sqlite3.Connection):
    def log(source: str, key: str, status: str, detail: str | None) -> None:
        conn.execute(
            "INSERT INTO harvest_log(source, key, status, detail, at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(source, key) DO UPDATE SET status=excluded.status, "
            "detail=excluded.detail, at=excluded.at",
            (source, key, status, detail, now()),
        )

    return log


def config_candidates(rows: list[Source]) -> list[Candidate]:
    return [
        Candidate(
            doc_id=f"cfg:{url_key(s.url)}",
            source="config",
            url=s.url,
            kind=s.kind,
            title=s.title,
            party=s.party,
            year=s.year,
            language=s.language,
            election=s.election,
            min_chars=s.min_chars,
            coalition=s.coalition,
        )
        for s in rows
    ]


def _pdf_year(path) -> int | None:
    try:
        out = subprocess.run(["pdfinfo", str(path)], capture_output=True, timeout=60, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):  # a non-zero exit may still print CreationDate
        return None
    m = re.search(rb"CreationDate:\s+.*?\b((?:19|20)\d\d)\b", out)
    return int(m.group(1)) if m else None


def extract_response(resp) -> tuple[str, Extracted]:
    if resp.path.suffix == ".pdf":
        return "pdf", extract_pdf.extract(resp.path)
    return "html", extract_html.extract(resp.text())


def ingest_one(conn: sqlite3.Connection, fetcher: Fetcher, c: Candidate, log) -> str:
    """Fetch and store one document. Returns its status: ok | failed."""
    resp = fetcher.get(c.url)
    base = {
        "doc_id": c.doc_id, "source": c.source, "party": c.party,
        "coalition": ",".join(c.coalition) or None, "kind": c.kind, "election": c.election,
        "year": c.year, "title": c.title, "language": c.language, "url": c.url,
        "final_url": resp.final_url, "source_type": c.source_type, "fetched_at": resp.fetched_at,
    }
    notes = list(c.notes)
    if not resp.ok:
        reason = f"http_{resp.status}" if resp.status else resp.content_type
        _store(conn, {**base, "status": "failed", "fail_reason": reason, "notes": None}, None)
        log(c.source, c.url, reason, c.title)
        return "failed"
    fmt, ex = extract_response(resp)
    if fmt == "pdf" and c.year is None:
        year = _pdf_year(resp.path)
        if year:
            base["year"] = year
            notes.append("year from PDF CreationDate")
    notes += ex.notes
    row = {
        **base, "format": fmt, "split_method": ex.split_method, "pages": ex.pages,
        "chars": ex.chars, "n_sections": len(ex.sections),
    }
    if ex.chars < c.min_chars:
        reason = f"text {ex.chars} chars < min_chars {c.min_chars} (landing page?)"
        _store(conn, {**row, "status": "failed", "fail_reason": reason, "notes": "; ".join(notes) or None}, None)
        log(c.source, c.url, "failed", reason)
        return "failed"
    _store(conn, {**row, "status": "ok", "fail_reason": None, "notes": "; ".join(notes) or None}, ex)
    log(c.source, c.url, "ok", f"{len(ex.sections)} sections, {ex.split_method}")
    return "ok"


_COLS = ["doc_id", "source", "party", "coalition", "kind", "election", "year", "title", "language", "url", "final_url", "format", "source_type", "status", "fail_reason", "fetched_at", "split_method", "pages", "chars", "n_sections", "notes"]


def _store(conn: sqlite3.Connection, row: dict, ex: Extracted | None) -> None:
    conn.execute("DELETE FROM sections WHERE doc_id = ?", (row["doc_id"],))
    vals = [row.get(k) for k in _COLS]
    conn.execute(
        f"INSERT INTO documents({','.join(_COLS)}) VALUES ({','.join('?' * len(_COLS))}) "
        f"ON CONFLICT(doc_id) DO UPDATE SET "
        + ", ".join(f"{k}=excluded.{k}" for k in _COLS[1:])
        + ", duplicate_of=NULL",
        vals,
    )
    if ex is None:
        return
    conn.executemany(
        "INSERT INTO sections(doc_id, ord, heading, level, path, page_start, page_end, text, chars, toc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            (row["doc_id"], i, s.heading, s.level, " > ".join(s.path), s.page_start, s.page_end,
             s.text, len(s.text), int(is_toc(s.heading, s.text)))
            for i, s in enumerate(ex.sections)
        ],
    )


# --- duplicates ------------------------------------------------------------------------------

# 3-word shingles: PDF line joins and layout order break longer ones. Calibrated 2026-11-26: a
# party PDF and its Pohtiva transcription share 0.72–0.79 of them (KESK, KOK, RKP, SDP 2023),
# different documents of one party ≤ 0.21 (KESK 2023 programme vs its summary).
SHINGLE = 3
DUP_CONTAINMENT = 0.6  # share of the smaller document's shingles found in the larger one
_PRECEDENCE = {("config", "pdf"): 0, ("register", "pdf"): 1, ("pohtiva", "html"): 2, ("config", "html"): 3}


def shingles(text: str) -> set[int]:
    words = re.findall(r"\w+", text.lower())
    return {
        int.from_bytes(hashlib.blake2b(" ".join(words[i : i + SHINGLE]).encode(), digest_size=8).digest())
        for i in range(max(0, len(words) - SHINGLE + 1))
    }


def mark_duplicates(conn: sqlite3.Connection) -> list[tuple[str, str, float]]:
    """Mark a document `duplicate_of` another of the same party, from another source, holding
    the same text.

    The kept one is a PDF from the party's site before a register PDF before Pohtiva HTML before
    a party web page (PDFs carry page numbers), then the longer text. Returns (dup, kept, share).
    """
    conn.execute("UPDATE documents SET duplicate_of = NULL")
    docs = conn.execute(
        "SELECT doc_id, source, format, party, coalesce(coalition,'') co, chars FROM documents "
        "WHERE status = 'ok'"
    ).fetchall()
    sh = {}
    for d in docs:
        text = " ".join(r[0] for r in conn.execute("SELECT text FROM sections WHERE doc_id=? ORDER BY ord", (d["doc_id"],)))
        sh[d["doc_id"]] = shingles(text)
    rank = lambda d: (_PRECEDENCE.get((d["source"], d["format"]), 9), -d["chars"], d["doc_id"])
    found = []
    groups: dict[tuple, list] = {}
    for d in docs:
        groups.setdefault((d["party"], d["co"]), []).append(d)
    for members in groups.values():
        members.sort(key=rank)
        dup_of: dict[str, str] = {}
        for i, a in enumerate(members):
            if a["doc_id"] in dup_of:
                continue
            for b in members[i + 1 :]:
                # only across sources: within one source every document was listed on purpose,
                # and revisions (Rinne -> Marin programme) share most of their text
                if b["doc_id"] in dup_of or b["source"] == a["source"]:
                    continue
                A, B = sh[a["doc_id"]], sh[b["doc_id"]]
                small = min(len(A), len(B))
                if not small:
                    continue
                share = len(A & B) / small
                if share >= DUP_CONTAINMENT:
                    dup_of[b["doc_id"]] = a["doc_id"]
                    found.append((b["doc_id"], a["doc_id"], round(share, 3)))
        for dup, kept in dup_of.items():
            conn.execute("UPDATE documents SET duplicate_of=? WHERE doc_id=?", (kept, dup))
    return found


def ingest(conn: sqlite3.Connection, fetcher: Fetcher, cands: list[Candidate], log, echo=print) -> dict:
    counts = {"ok": 0, "failed": 0}
    for i, c in enumerate(cands, 1):
        status = ingest_one(conn, fetcher, c, log)
        counts[status] += 1
        echo(f"[{i}/{len(cands)}] {status:6} {c.party or '-':5} {c.kind:18} {c.title[:70]}")
        conn.commit()
    return counts
