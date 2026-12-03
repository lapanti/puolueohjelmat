"""SQLite schema. One database, data/puolueohjelmat.db, rebuilt from the raw cache by `ingest --offline`."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .config import DEFAULT_DB

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,            -- cfg:<url hash> | register:<party id> | pohtiva:<id>
    source TEXT NOT NULL,               -- config | register | pohtiva
    party TEXT,                         -- config/parties.yaml code; NULL for a hallitusohjelma
    coalition TEXT,                     -- hallitusohjelma: governing parties, comma-separated
    kind TEXT NOT NULL,                 -- config.KINDS
    election TEXT,                      -- vaaliohjelma: eduskunta-2023, kunta-2025, …
    year INTEGER,
    title TEXT NOT NULL,
    language TEXT NOT NULL,
    url TEXT NOT NULL,                  -- the primary source a reader opens
    final_url TEXT,
    format TEXT,                        -- pdf | html
    source_type TEXT,                   -- the source's own label (Pohtiva "Tyyppi"), verbatim
    status TEXT NOT NULL,               -- ok | failed
    fail_reason TEXT,
    fetched_at TEXT,
    split_method TEXT,                  -- outline | fontsize | pages | html-headings | single
    pages INTEGER,                      -- PDF page count; NULL for HTML
    chars INTEGER,
    n_sections INTEGER,
    duplicate_of TEXT REFERENCES documents(doc_id),  -- same text held under another doc_id
    notes TEXT
);
CREATE TABLE IF NOT EXISTS sections (
    section_id INTEGER PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    ord INTEGER NOT NULL,               -- position in the document, 0-based
    heading TEXT NOT NULL,
    level INTEGER NOT NULL,
    path TEXT NOT NULL,                 -- enclosing headings joined with " > "
    page_start INTEGER,                 -- physical PDF page, 1-based; NULL for HTML
    page_end INTEGER,
    text TEXT NOT NULL,
    chars INTEGER NOT NULL,
    toc INTEGER NOT NULL DEFAULT 0,     -- a table of contents (sections.is_toc): searchable, never tagged
    UNIQUE (doc_id, ord)
);
CREATE INDEX IF NOT EXISTS sections_doc ON sections(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS sections_fts USING fts5(
    heading, path, text,
    content='sections', content_rowid='section_id',
    tokenize="unicode61 remove_diacritics 0"
);
CREATE TRIGGER IF NOT EXISTS sections_ai AFTER INSERT ON sections BEGIN
    INSERT INTO sections_fts(rowid, heading, path, text) VALUES (new.section_id, new.heading, new.path, new.text);
END;
CREATE TRIGGER IF NOT EXISTS sections_ad AFTER DELETE ON sections BEGIN
    INSERT INTO sections_fts(sections_fts, rowid, heading, path, text) VALUES ('delete', old.section_id, old.heading, old.path, old.text);
END;
CREATE TABLE IF NOT EXISTS section_topics (
    section_id INTEGER NOT NULL REFERENCES sections(section_id) ON DELETE CASCADE,
    topic TEXT NOT NULL,                -- taxonomy/topics.json slug
    in_heading INTEGER NOT NULL,        -- a stem matched the heading
    body_hits INTEGER NOT NULL,
    terms TEXT NOT NULL,                -- matched strings, comma-separated, for auditing
    PRIMARY KEY (section_id, topic)
);
CREATE INDEX IF NOT EXISTS section_topics_topic ON section_topics(topic);
CREATE TABLE IF NOT EXISTS harvest_log (
    source TEXT NOT NULL,               -- config | register | pohtiva
    key TEXT NOT NULL,                  -- url, register id or Pohtiva id
    status TEXT NOT NULL,               -- ok | skipped | http_<code> | failed
    detail TEXT,
    at TEXT NOT NULL,
    PRIMARY KEY (source, key)
);
"""


def connect(path: Path = DEFAULT_DB) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn
