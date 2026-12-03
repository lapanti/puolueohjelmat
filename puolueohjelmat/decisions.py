"""The decisions input: recorded votes from any decision-making body, in one generic schema.

This project ships no scraper for votes. An adapter outside it turns a parliament's or a
council's record into the tables below; `compare` reads them read-only. The input is either an
SQLite file with both tables, or a directory holding `decisions.csv` and `group_votes.csv` with
the same columns (UTF-8, header row). README "Decisions input" documents every column.
"""

from __future__ import annotations

import csv
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .topics import Hit, Matcher

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY,       -- the adapter's stable id, e.g. "parliament:55222"
    arena TEXT NOT NULL,                -- parliament | regional | municipal
    body TEXT NOT NULL,                 -- the body that voted, e.g. "Eduskunta", "Kunnanvaltuusto"
    jurisdiction TEXT,                  -- municipality or region; NULL for a national parliament
    date TEXT NOT NULL,                 -- YYYY-MM-DD
    item_title TEXT NOT NULL,           -- the agenda item as the record titles it
    proposal_text TEXT,                 -- the proposal(s) voted on, as the record states them
    yes_label TEXT,                     -- what a yes vote supported, from the record; NULL = unknown
    no_label TEXT,                      -- what a no vote supported; NULL = unknown
    direction_evidence TEXT,            -- the record's own sentence fixing yes/no, verbatim
    topics TEXT,                        -- optional: comma-separated taxonomy slugs set by the adapter
    source_url TEXT NOT NULL,           -- the primary record (minutes, item page)
    suspect INTEGER NOT NULL DEFAULT 0  -- 1 when the adapter's own checks flagged the record
);
CREATE TABLE IF NOT EXISTS group_votes (
    decision_id TEXT NOT NULL REFERENCES decisions(decision_id),
    party TEXT NOT NULL,                -- config/parties.yaml code
    yes INTEGER NOT NULL DEFAULT 0,
    no INTEGER NOT NULL DEFAULT 0,
    abstain INTEGER NOT NULL DEFAULT 0,
    absent INTEGER,                     -- NULL when the record does not list absentees
    PRIMARY KEY (decision_id, party)
);
"""

REQUIRED = {
    "decisions": [
        "decision_id", "arena", "body", "jurisdiction", "date", "item_title", "proposal_text",
        "yes_label", "no_label", "direction_evidence", "topics", "source_url", "suspect",
    ],
    "group_votes": ["decision_id", "party", "yes", "no", "abstain", "absent"],
}
ARENAS = ("parliament", "regional", "municipal")
INT_COLS = {"suspect", "yes", "no", "abstain", "absent"}

# Hits needed in proposal_text when the item title has none. Budget items and "decisions of the
# committees" items mention most topics once or twice, so 2 is too loose.
BODY_MIN = 3


class SchemaError(RuntimeError):
    pass


def check_schema(conn: sqlite3.Connection) -> None:
    missing = []
    for table, cols in REQUIRED.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if not have:
            missing.append(f"table {table}")
            continue
        missing += [f"{table}.{c}" for c in cols if c not in have]
    if missing:
        raise SchemaError("decisions input is missing: " + ", ".join(missing) + " (README 'Decisions input')")


def _from_csv(folder: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        _load_csv(conn, folder)
    except BaseException:
        conn.close()
        raise
    return conn


def _load_csv(conn: sqlite3.Connection, folder: Path) -> None:
    conn.executescript(SCHEMA)
    for table, cols in REQUIRED.items():
        path = folder / f"{table}.csv"
        if not path.exists():
            raise SchemaError(f"{path} missing")
        with path.open(encoding="utf-8-sig", newline="") as f:  # -sig: tolerate an Excel BOM
            reader = csv.DictReader(f)
            header = reader.fieldnames or []
            rows = list(reader)
        if lack := [c for c in cols if c not in header]:
            raise SchemaError(f"{path}: missing columns {', '.join(lack)}")
        sql = f"INSERT INTO {table}({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
        for line, r in enumerate(rows, start=2):  # line 1 is the header
            try:
                conn.execute(sql, [_cell(c, r.get(c)) for c in cols])
            except (sqlite3.IntegrityError, ValueError) as e:
                raise SchemaError(f"{path}:{line}: {e}") from None


def _cell(col: str, v: str | None):
    if v is None or v == "":
        return 0 if col in INT_COLS - {"absent"} else None
    return int(v) if col in INT_COLS else v


def connect(path: Path) -> sqlite3.Connection:
    """Open a decisions input read-only: an SQLite file, or a folder of the two CSV files."""
    path = Path(path)
    if path.is_dir():
        conn = _from_csv(path)
    elif path.exists():
        # as_uri() percent-encodes `?`, `#` and `%`, which SQLite would read as URI syntax
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    else:
        raise FileNotFoundError(path)
    try:
        check_schema(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def import_csv(folder: Path, out: Path) -> int:
    """CSV folder -> SQLite file. Returns the number of decisions."""
    src = _from_csv(Path(folder))
    out = Path(out)
    if out.exists():
        out.unlink()
    dst = sqlite3.connect(out)
    try:
        dst.executescript(SCHEMA)
        for table, cols in REQUIRED.items():
            dst.executemany(
                f"INSERT INTO {table}({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [tuple(r) for r in src.execute(f"SELECT {','.join(cols)} FROM {table}")],
            )
        dst.commit()
        return dst.execute("SELECT count(*) FROM decisions").fetchone()[0]
    finally:
        dst.close()
        src.close()


def validate(conn: sqlite3.Connection, party_codes: set[str], topic_slugs: set[str]) -> list[str]:
    """Problems in a decisions input, `[]` when it is consistent."""
    problems = []
    for r in conn.execute("SELECT * FROM decisions"):
        where = f"decisions[{r['decision_id']}]"
        if r["arena"] not in ARENAS:
            problems.append(f"{where}: arena {r['arena']!r} not in {ARENAS}")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"] or ""):
            problems.append(f"{where}: date {r['date']!r} is not YYYY-MM-DD")
        if bool(r["yes_label"]) != bool(r["no_label"]):
            problems.append(f"{where}: yes_label and no_label must both be set or both empty")
        for t in filter(None, (r["topics"] or "").split(",")):
            if t.strip() not in topic_slugs:
                problems.append(f"{where}: unknown topic {t.strip()!r}")
    for r in conn.execute(
        "SELECT g.decision_id FROM group_votes g LEFT JOIN decisions d USING (decision_id) WHERE d.decision_id IS NULL"
    ):
        problems.append(f"group_votes[{r[0]}]: no such decision")
    unknown = sorted({r[0] for r in conn.execute("SELECT DISTINCT party FROM group_votes")} - party_codes)
    if unknown:
        problems.append(f"group_votes: party codes not in config/parties.yaml: {', '.join(unknown)}")
    return problems


@dataclass
class Decision:
    decision_id: str
    arena: str
    body: str
    jurisdiction: str | None
    date: str
    item_title: str
    proposal_text: str | None
    yes_label: str | None
    no_label: str | None
    direction_evidence: str | None
    source_url: str
    suspect: bool
    matched_on: str  # adapter | title | proposal
    terms: list[str]
    groups: dict[str, dict[str, int | None]] = field(default_factory=dict)

    @property
    def direction_known(self) -> bool:
        return bool(self.yes_label and self.no_label)

    def own_text(self) -> str:
        """The record's own text a ledger quote must come from."""
        return " | ".join(
            x for x in (self.item_title, self.proposal_text, self.yes_label, self.no_label,
                        self.direction_evidence) if x
        )


def _match(matcher: Matcher, topic: str, r: sqlite3.Row) -> tuple[str, list[str]] | None:
    given = [t.strip() for t in (r["topics"] or "").split(",") if t.strip()]
    if given:
        return ("adapter", []) if topic in given else None
    hits: list[Hit] = [h for h in matcher.item(r["item_title"] or "", r["proposal_text"] or "", BODY_MIN) if h.topic == topic]
    if not hits:
        return None
    return ("title" if any(h.in_heading for h in hits) else "proposal",
            sorted({t for h in hits for t in h.terms}))


def topic_decisions(
    conn: sqlite3.Connection, matcher: Matcher, topic: str, since: str | None = None,
    until: str | None = None, arenas: list[str] | None = None,
    jurisdictions: list[str] | None = None,
) -> list[Decision]:
    """Every decision on `topic`: the adapter's own `topics` when it set them for that decision,
    else a stem in item_title, or BODY_MIN hits in proposal_text."""
    q, args = "SELECT * FROM decisions WHERE 1=1", []
    if since:
        q += " AND date >= ?"
        args.append(since)
    if until:
        q += " AND date <= ?"
        args.append(until)
    if arenas:
        q += f" AND arena IN ({','.join('?' * len(arenas))})"
        args += arenas
    if jurisdictions:
        q += f" AND jurisdiction IN ({','.join('?' * len(jurisdictions))})"
        args += jurisdictions
    out = []
    for r in conn.execute(q + " ORDER BY date, decision_id", args):
        m = _match(matcher, topic, r)
        if m is None:
            continue
        out.append(Decision(
            decision_id=r["decision_id"], arena=r["arena"], body=r["body"],
            jurisdiction=r["jurisdiction"], date=r["date"], item_title=r["item_title"],
            proposal_text=r["proposal_text"], yes_label=r["yes_label"], no_label=r["no_label"],
            direction_evidence=r["direction_evidence"], source_url=r["source_url"],
            suspect=bool(r["suspect"]), matched_on=m[0], terms=m[1],
        ))
    by_id = {d.decision_id: d for d in out}
    ids = list(by_id)
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        for g in conn.execute(
            f"SELECT * FROM group_votes WHERE decision_id IN ({','.join('?' * len(chunk))})", chunk
        ):
            by_id[g["decision_id"]].groups[g["party"]] = {
                "yes": g["yes"], "no": g["no"], "abstain": g["abstain"], "absent": g["absent"],
            }
    return out


def get(conn: sqlite3.Connection, decision_id: str) -> Decision | None:
    r = conn.execute("SELECT * FROM decisions WHERE decision_id = ?", (decision_id,)).fetchone()
    if r is None:
        return None
    return Decision(
        decision_id=r["decision_id"], arena=r["arena"], body=r["body"], jurisdiction=r["jurisdiction"],
        date=r["date"], item_title=r["item_title"], proposal_text=r["proposal_text"],
        yes_label=r["yes_label"], no_label=r["no_label"], direction_evidence=r["direction_evidence"],
        source_url=r["source_url"], suspect=bool(r["suspect"]), matched_on="", terms=[],
    )
