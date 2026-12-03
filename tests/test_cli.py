"""The CLI end to end on a temporary database; ingest runs against a stub fetcher."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from test_harvest_ingest import BODY, StubFetcher, _page

from puolueohjelmat import cli, db, ingest, topics
from puolueohjelmat.config import Source
from puolueohjelmat.sections import Extracted, Section

FIXTURE = Path(__file__).parent / "fixtures" / "decisions"
NATURE = "Luonnonsuojelu ja vanhat metsät. Vanhojen metsien hakkuut lopetetaan valtion mailla. " * 3


def _doc(conn, doc_id, source="config", party="VIHR", status="ok", sections=(), **kw):
    row = {"doc_id": doc_id, "source": source, "party": party, "kind": "vaaliohjelma",
           "election": "eduskunta-2023", "year": 2023, "title": f"Ohjelma {doc_id}", "language": "fi",
           "url": f"https://example.org/{doc_id}", "format": "pdf", "status": status,
           "split_method": "outline", "pages": 4, "chars": 500, "n_sections": len(sections), **kw}
    ingest._store(conn, row, Extracted(list(sections), "outline", 4) if sections else None)


@pytest.fixture
def dbp(tmp_path):
    path = tmp_path / "p.db"
    conn = db.connect(path)
    _doc(conn, "cfg:a", sections=[
        Section("Luonnonsuojelu", 1, NATURE, 2, 3, ["Ohjelma"]),
        Section("Hallinnon kehittäminen", 1, "Virastojen työtapoja uudistetaan. " * 5, 4, 4),
    ])
    _doc(conn, "cfg:b", status="failed", fail_reason="http_404")
    conn.execute("INSERT INTO harvest_log VALUES ('pohtiva', '7', 'skipped', 'before 2019', 'now')")
    topics.map_sections(conn, topics.Matcher.load())
    conn.commit()
    conn.close()
    return path


def run(*args):
    res = CliRunner().invoke(cli.main, [str(a) for a in args])
    return res


def test_docs_table_failed_and_json(dbp):
    out = run("docs", "--db", dbp).output
    assert "VIHR" in out and "active 1; failed 1, ok 1; duplicates 0" in out
    failed = run("docs", "--failed", "--db", dbp).output
    assert "http_404" in failed and "cfg:a" not in failed
    rows = json.loads(run("docs", "--json", "--party", "vihr", "--db", dbp).output)
    assert rows == [{"party": "VIHR", "kind": "vaaliohjelma", "n": 1, "chars": 500, "sections": 2}]
    assert json.loads(run("docs", "--failed", "--json", "--db", dbp).output)[0]["doc_id"] == "cfg:b"


def test_fts_query():
    assert cli.fts_query("ilmasto metsä") == '"ilmasto"* "metsä"*'
    assert cli.fts_query('"; DROP') == '"DROP"*'


def test_search_show_and_bad_queries(dbp):
    out = run("search", "vanhojen metsien", "--db", dbp).output
    assert "s. 2" in out and "Luonnonsuojelu" in out and "[" in out
    hits = json.loads(run("search", "hakkuut", "--json", "--party", "VIHR", "--kind", "vaaliohjelma", "--db", dbp).output)
    assert len(hits) == 1 and hits[0]["page_start"] == 2
    sid = hits[0]["section_id"]
    assert json.loads(run("search", "hakkuut", "--json", "--party", "KOK", "--db", dbp).output) == []
    shown = run("show", sid, "--db", dbp)
    assert shown.exit_code == 0 and "pages 2–3" in shown.output and "path: Ohjelma" in shown.output
    assert "luonnonsuojelu-ja-monimuotoisuus" in shown.output.split("topics:")[1]
    missing = run("show", 99999, "--db", dbp)
    assert missing.exit_code == 1 and "no section 99999" in missing.output
    empty = run("search", "!!", "--db", dbp)
    assert empty.exit_code == 1 and "no search terms" in empty.output
    bad = run("search", "AND (", "--raw", "--db", dbp)
    assert bad.exit_code == 1 and "bad FTS5 query" in bad.output


def test_topics_commands(dbp):
    assert run("topics", "--validate").output.strip() == "config/topics.yaml: ok"
    cov = run("topics", "--db", dbp).output
    assert "sections with ≥1 topic: 1 / 2 (50.0%)" in cov and "luonnonsuojelu-ja-monimuotoisuus" in cov
    js = json.loads(run("topics", "--json", "--db", dbp).output)
    assert js["mapped"] == 1 and js["sections"] == 2
    unm = run("topics", "--unmapped", "--party", "vihr", "--db", dbp).output
    assert "Hallinnon kehittäminen" in unm and "Luonnonsuojelu" not in unm
    assert json.loads(run("topics", "--unmapped", "--json", "--db", dbp).output)[0]["heading"] == "Hallinnon kehittäminen"
    assert "tags" in run("topics", "--map", "--db", dbp).output


def test_topics_validate_reports_problems(monkeypatch):
    monkeypatch.setattr(topics, "validate", lambda: ["rule x: unknown slug"])
    res = run("topics", "--validate")
    assert res.exit_code == 1 and "unknown slug" in res.output


def test_decisions_import_validate_and_missing(tmp_path):
    out = tmp_path / "votes.db"
    res = run("decisions", "--import-csv", FIXTURE, "--decisions", out)
    assert res.exit_code == 0 and "5 decisions" in res.output and "0 problems" in res.output
    assert "parliament" in res.output and "municipal" in res.output
    missing = run("decisions", "--decisions", tmp_path / "nope.db")
    assert missing.exit_code == 1 and "no decisions input" in missing.output
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "decisions.csv").write_text("decision_id\n", encoding="utf-8")
    (bad / "group_votes.csv").write_text("decision_id\n", encoding="utf-8")
    res = run("decisions", "--import-csv", bad, "--decisions", tmp_path / "b.db")
    assert res.exit_code == 1 and "missing columns" in res.output
    res = run("decisions", "--decisions", bad)
    assert res.exit_code == 1 and "missing columns" in res.output


def test_compare_text_and_json(dbp):
    res = run("compare", "--topic", "luonnonsuojelu-ja-monimuotoisuus", "--party", "vihr", "--decisions", FIXTURE, "--db", dbp)
    assert res.exit_code == 0, res.output
    assert "# luonnonsuojelu-ja-monimuotoisuus" in res.output and "VIHR" in res.output and "direction unassessed" in res.output
    js = json.loads(run("compare", "--topic", "luonnonsuojelu-ja-monimuotoisuus", "--json", "--decisions", FIXTURE, "--db", dbp).output)
    # default parties: those with a group in the decisions input, in parties.yaml order
    assert [p["party"] for p in js["parties"]] == ["KOK", "VIHR"]
    only_text = run("compare", "--topic", "luonnonsuojelu-ja-monimuotoisuus", "--decisions", dbp.parent / "none", "--db", dbp)
    assert only_text.exit_code == 0 and "programme passages only" in only_text.output


def test_assessments_and_log(dbp):
    res = run("assessments", "--decisions", FIXTURE, "--db", dbp)
    assert res.exit_code == 0 and "0 valid rows, 0 problems" in res.output
    assert "before 2019" in run("log", "--source", "pohtiva", "--status", "skipped", "--db", dbp).output
    assert run("log", "--source", "register", "--db", dbp).output == ""


def test_dedup_command(tmp_path):
    path = tmp_path / "d.db"
    conn = db.connect(path)
    text = " ".join(f"sana{i}" for i in range(100))
    _doc(conn, "cfg:a", sections=[Section("H", 1, text)])
    _doc(conn, "pohtiva:1", source="pohtiva", format="html", sections=[Section("H", 1, text)])
    conn.commit()
    conn.close()
    assert "pohtiva:1 duplicate_of cfg:a (100% shared)" in run("dedup", "--db", path).output


def _stub_ingest(monkeypatch, tmp_path, pages, rows):
    stub = StubFetcher(tmp_path, pages)
    monkeypatch.setattr(cli, "Fetcher", lambda **kw: stub)
    monkeypatch.setattr(cli, "sources", lambda: rows)
    return stub


def test_ingest_command_stores_maps_and_prunes(tmp_path, monkeypatch):
    path = tmp_path / "p.db"
    conn = db.connect(path)
    _doc(conn, "cfg:stale", sections=[Section("Vanha", 1, BODY)])
    conn.commit()
    conn.close()
    src = Source(url="https://example.org/ok", kind="vaaliohjelma", title="Ohjelma", year=2023,
                 party="VIHR", election="eduskunta-2023")
    _stub_ingest(monkeypatch, tmp_path, {src.url: (200, _page("Luonnonsuojelu", NATURE * 10))}, [src])
    res = run("ingest", "--only", "config", "--db", path)
    assert res.exit_code == 0, res.output
    assert "removed cfg:stale (no longer listed)" in res.output and "1 ok, 0 failed" in res.output
    conn = db.connect(path)
    assert [r[0] for r in conn.execute("SELECT doc_id FROM documents")] == [ingest.config_candidates([src])[0].doc_id]
    assert conn.execute("SELECT count(*) FROM section_topics WHERE topic = 'luonnonsuojelu-ja-monimuotoisuus'").fetchone()[0] >= 1


def test_ingest_party_filter_and_failed_listing_skip_pruning(tmp_path, monkeypatch):
    path = tmp_path / "p.db"
    conn = db.connect(path)
    _doc(conn, "register:6", source="register", sections=[Section("Vanha", 1, BODY)])
    conn.commit()
    conn.close()
    _stub_ingest(monkeypatch, tmp_path, {}, [])
    res = run("ingest", "--only", "register", "--db", path)
    assert "register: a listing failed to load; nothing pruned" in res.output
    assert db.connect(path).execute("SELECT count(*) FROM documents").fetchone()[0] == 1
    res = run("ingest", "--only", "config", "--party", "kok", "--db", path)
    assert res.exit_code == 0 and "0 ok, 0 failed" in res.output and "removed" not in res.output


def test_ingest_rejects_invalid_sources(tmp_path, monkeypatch):
    bad = Source(url="https://example.org/x", kind="nonsense", title="X", party="VIHR")
    _stub_ingest(monkeypatch, tmp_path, {}, [bad])
    res = run("ingest", "--db", tmp_path / "p.db")
    assert res.exit_code == 1 and "unknown kind" in res.output
