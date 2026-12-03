"""The judged ledger (config/assessments.yaml): the only place a recorded vote is placed for or
against a programme passage.

A row pairs one verbatim programme passage with one decision and says which side of that vote
the passage supports, citing a verbatim quote of the decision's own text (item title, proposal
text, yes/no labels, direction evidence). Validation fails when the passage is not in the stored
section, when the quote is not in the decision's text, or when a field is missing, so a rebuild
or a changed decisions input invalidates the row instead of leaving a stale judgement.

    assessments:
      - doc_id: cfg:1a2b…               # documents.doc_id
        passage: "verbatim sentence from the programme"
        decision_id: "parliament:55222" # decisions.decision_id
        passage_side: "no"              # the side of the vote the passage supports: yes | no
        quote: "verbatim from the decision's own text"
        rationale: "why that side is the passage's"
        judged_by: "name"
        judged_at: 2026-11-26
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import decisions
from .config import CONFIG

LEDGER_PATH = CONFIG / "assessments.yaml"
FIELDS = ("doc_id", "passage", "decision_id", "passage_side", "quote", "rationale", "judged_by", "judged_at")


@dataclass(frozen=True)
class Assessment:
    doc_id: str
    passage: str
    decision_id: str
    passage_side: str  # yes | no
    quote: str
    rationale: str
    judged_by: str
    judged_at: str


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def load(path: Path = LEDGER_PATH) -> tuple[list[Assessment], list[str]]:
    if not path.exists():
        return [], []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rows, problems = [], []
    for i, r in enumerate(data.get("assessments") or []):
        if not isinstance(r, dict):
            problems.append(f"assessments[{i}]: not a mapping")
            continue
        # YAML 1.1 reads unquoted yes/no as booleans; take them back as the words they were
        if isinstance(r.get("passage_side"), bool):
            r = {**r, "passage_side": "yes" if r["passage_side"] else "no"}
        missing = [f for f in FIELDS if not r.get(f)]
        if missing:
            problems.append(f"assessments[{i}]: missing {', '.join(missing)}")
            continue
        side = str(r["passage_side"]).lower()
        if side not in ("yes", "no"):
            problems.append(f"assessments[{i}]: passage_side must be yes or no")
            continue
        rows.append(Assessment(r["doc_id"], r["passage"], str(r["decision_id"]), side, r["quote"],
                               r["rationale"], r["judged_by"], str(r["judged_at"])))
    return rows, problems


def validate(
    conn: sqlite3.Connection, dec: sqlite3.Connection | None, path: Path = LEDGER_PATH,
) -> tuple[list[Assessment], list[str]]:
    rows, problems = load(path)
    valid = []
    for a in rows:
        where = f"{a.doc_id} / {a.decision_id}"
        texts = [r[0] for r in conn.execute("SELECT text FROM sections WHERE doc_id = ?", (a.doc_id,))]
        if not texts:
            problems.append(f"{where}: document not in the database")
            continue
        if not any(_ws(a.passage) in _ws(t) for t in texts):
            problems.append(f"{where}: passage is not verbatim in the document")
            continue
        d = decisions.get(dec, a.decision_id) if dec is not None else None
        if d is None:
            problems.append(f"{where}: decision not found in the decisions input")
            continue
        if not d.direction_known:
            problems.append(f"{where}: the record gives no meaning for yes and no (yes_label/no_label)")
            continue
        if _ws(a.quote) not in _ws(d.own_text()):
            problems.append(f"{where}: quote is not verbatim in the decision's own text")
            continue
        valid.append(a)
    return valid, problems
