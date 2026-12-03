import sqlite3
from pathlib import Path

import pytest

from puolueohjelmat import compare, db, decisions, ingest, ledger, topics
from puolueohjelmat.config import PartyIndex, parties
from puolueohjelmat.sections import Extracted, Section

FIXTURE = Path(__file__).parent / "fixtures" / "decisions"
PASSAGE = "Vanhojen metsien hakkuut lopetetaan valtion mailla."
MATCHER = topics.Matcher({"luonnonsuojelu-ja-monimuotoisuus": ["luonnonsuojel", "metsi"], "verojarjestelma": ["verotu"]})


@pytest.fixture
def ours(tmp_path):
    conn = db.connect(tmp_path / "p.db")
    row = {"doc_id": "cfg:x", "source": "config", "party": "VIHR", "kind": "vaaliohjelma",
           "election": "eduskunta-2023", "year": 2023, "title": "Ohjelma", "language": "fi",
           "url": "https://example.org/o.pdf", "format": "pdf", "status": "ok",
           "split_method": "outline", "pages": 3, "chars": 100, "n_sections": 1}
    ex = Extracted([Section("Luonnonsuojelu", 1, "Suojellaan luontoa. " + PASSAGE, 2, 3)], "outline", 3)
    ingest._store(conn, row, ex)
    topics.map_sections(conn, MATCHER)
    return conn


@pytest.fixture
def dec():
    return decisions.connect(FIXTURE)


def _run(ours, dec, rows=()):
    return compare.compare(ours, PartyIndex(parties()), MATCHER, "luonnonsuojelu-ja-monimuotoisuus", ["VIHR"], dec,
                           assessments=list(rows))


def test_fixture_is_valid(dec):
    assert decisions.validate(dec, set(PartyIndex(parties()).rows), set(topics.taxonomy())) == []


def test_unassessed_by_default(ours, dec):
    res = _run(ours, dec)
    p = res["parties"][0]
    assert p["passages"][0]["pages"] == "s. 2–3"
    par = {v["decision_id"]: v for v in p["votes"]["parliament"]["votes"]}
    assert set(par) == {"parliament:1", "parliament:2"}  # parliament:3 is off-topic
    assert par["parliament:1"]["status"] == "related, direction unassessed"
    assert par["parliament:1"]["group"] == {"yes": 0, "no": 2, "abstain": 0, "absent": 0}
    assert par["parliament:2"]["status"] == "related, direction unknown"
    assert all(v["assessment"] is None for v in par.values())
    mun = {v["decision_id"]: v for v in p["votes"]["municipal"]["votes"]}
    assert mun["municipal:esimerkkila:100-5#1"]["matched_on"] == "title"
    assert mun["municipal:esimerkkila:101-2#1"]["matched_on"] == "adapter"  # its own topics column
    assert mun["municipal:esimerkkila:101-2#1"]["suspect"] is True
    assert mun["municipal:esimerkkila:100-5#1"]["group"]["absent"] is None
    text = compare.render(res)
    assert "assessed:" not in text


def test_no_decisions_input_gives_passages_only(ours):
    res = _run(ours, None)
    assert res["parties"][0]["votes"] == {} and res["parties"][0]["passages"]
    assert "programme passages only" in compare.render(res)


def _ledger(tmp_path, quote, passage=PASSAGE, decision_id="parliament:1"):
    p = tmp_path / "a.yaml"
    p.write_text(
        "assessments:\n"
        f"  - doc_id: cfg:x\n    passage: \"{passage}\"\n"
        f"    decision_id: '{decision_id}'\n    passage_side: 'no'\n"
        f"    quote: '{quote}'\n    rationale: test\n    judged_by: test\n    judged_at: 2026-11-26\n",
        encoding="utf-8",
    )
    return p


def test_ledger_row_gives_reading(ours, dec, tmp_path):
    rows, problems = ledger.validate(ours, dec, _ledger(tmp_path, 'hylkäysehdotus "ei"'))
    assert problems == [] and len(rows) == 1
    res = _run(ours, dec, rows)
    v1 = next(v for v in res["parties"][0]["votes"]["parliament"]["votes"] if v["decision_id"] == "parliament:1")
    assert v1["status"] == "assessed: with passage"  # group majority no == passage_side no


def test_ledger_rejects_unverbatim_quote_and_passage(ours, dec, tmp_path):
    _, problems = ledger.validate(ours, dec, _ledger(tmp_path, "puolue vastusti"))
    assert any("quote is not verbatim" in p for p in problems)
    _, problems = ledger.validate(ours, dec, _ledger(tmp_path, "Mietintö", "keksitty lause"))
    assert any("passage is not verbatim" in p for p in problems)


def test_ledger_rejects_vote_without_direction(ours, dec, tmp_path):
    # parliament:2 has no yes_label/no_label: a judgement there would have no basis
    rows, problems = ledger.validate(ours, dec, _ledger(tmp_path, "Pöydällepano", decision_id="parliament:2"))
    assert rows == [] and any("no meaning for yes and no" in p for p in problems)


def test_ledger_reads_unquoted_yes_no(tmp_path):
    p = _ledger(tmp_path, "q")
    p.write_text(p.read_text(encoding="utf-8").replace("passage_side: 'no'", "passage_side: no"), encoding="utf-8")
    rows, problems = ledger.load(p)
    assert problems == [] and rows[0].passage_side == "no"
    p.write_text(p.read_text(encoding="utf-8").replace("passage_side: no", "passage_side: yes"), encoding="utf-8")
    assert ledger.load(p)[0][0].passage_side == "yes"


def test_compare_cli_rejects_unknown_topic(tmp_path):
    from click.testing import CliRunner

    from puolueohjelmat.cli import main

    res = CliRunner().invoke(main, ["compare", "--topic", "nosuchtopic", "--db", str(tmp_path / "p.db"),
                                    "--decisions", str(tmp_path / "none")])
    assert res.exit_code == 2 and "unknown topic" in res.output and not isinstance(res.exception, KeyError)


def test_decisions_path_with_uri_characters(tmp_path):
    out = tmp_path / "votes #1?%.db"
    decisions.import_csv(FIXTURE, out)
    assert decisions.connect(out).execute("SELECT count(*) FROM decisions").fetchone()[0] == 5


def test_header_only_csv_still_checks_columns(tmp_path):
    folder = tmp_path / "csv"
    folder.mkdir()
    (folder / "decisions.csv").write_text((FIXTURE / "decisions.csv").read_text(encoding="utf-8"), encoding="utf-8")
    (folder / "group_votes.csv").write_text("decision_id,party,yes\n", encoding="utf-8")
    with pytest.raises(decisions.SchemaError, match="missing columns no, abstain, absent"):
        decisions.connect(folder)


def test_majority_counts_abstentions():
    m = compare._majority
    assert m({"yes": 3, "no": 1, "abstain": 0}) == "yes"
    assert m({"yes": 1, "no": 0, "abstain": 10}) is None
    assert m({"yes": 2, "no": 2, "abstain": 0}) is None
    assert m({"yes": 0, "no": 3, "abstain": 2, "absent": 9}) == "no"


def test_csv_import_roundtrip_and_schema_check(tmp_path):
    out = tmp_path / "d.db"
    assert decisions.import_csv(FIXTURE, out) == 5
    assert decisions.connect(out).execute("SELECT count(*) FROM group_votes").fetchone()[0] == 8
    bad = tmp_path / "bad.db"
    c = sqlite3.connect(bad)
    c.execute("CREATE TABLE decisions (decision_id TEXT)")
    c.commit()
    c.close()
    with pytest.raises(decisions.SchemaError, match="decisions.arena"):
        decisions.connect(bad)


def test_csv_tolerates_bom_and_names_bad_row(tmp_path):
    folder = tmp_path / "csv"
    folder.mkdir()
    for name in ("decisions.csv", "group_votes.csv"):
        text = (FIXTURE / name).read_text(encoding="utf-8")
        (folder / name).write_text("﻿" + text, encoding="utf-8")
    assert decisions.connect(folder).execute("SELECT count(*) FROM decisions").fetchone()[0] == 5
    lines = (FIXTURE / "decisions.csv").read_text(encoding="utf-8").splitlines()
    head, first = lines[0], lines[1]
    (folder / "decisions.csv").write_text(head + "\n" + first.replace("https://example.org/minutes/1", "") + "\n",
                                          encoding="utf-8")
    with pytest.raises(decisions.SchemaError, match=r"decisions\.csv:2"):
        decisions.connect(folder)


def test_validate_catches_bad_rows(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(decisions.SCHEMA)
    conn.execute("INSERT INTO decisions(decision_id, arena, body, date, item_title, source_url, yes_label, topics) "
                 "VALUES ('x', 'senate', 'B', '1.2.2024', 'T', 'u', 'only yes', 'nosuchtopic')")
    conn.execute("INSERT INTO group_votes(decision_id, party) VALUES ('x', 'ZZZ'), ('y', 'VIHR')")
    problems = decisions.validate(conn, set(PartyIndex(parties()).rows), set(topics.taxonomy()))
    joined = " ".join(problems)
    for needle in ("arena", "YYYY-MM-DD", "both be set", "unknown topic", "no such decision", "ZZZ"):
        assert needle in joined


def test_duplicates_only_across_sources(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    text = " ".join(f"sana{i}" for i in range(200))
    for doc_id, source, fmt in [("cfg:a", "config", "pdf"), ("pohtiva:1", "pohtiva", "html"), ("cfg:b", "config", "pdf")]:
        row = {"doc_id": doc_id, "source": source, "party": "VIHR", "kind": "yleisohjelma", "year": 2020,
               "title": doc_id, "language": "fi", "url": doc_id, "format": fmt, "status": "ok", "chars": len(text)}
        ingest._store(conn, row, Extracted([Section("H", 1, text)], "single"))
    found = {d: k for d, k, _ in ingest.mark_duplicates(conn)}
    assert found == {"pohtiva:1": "cfg:a"}  # cfg:b is a deliberate config entry, not a duplicate
