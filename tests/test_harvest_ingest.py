"""Harvesters and ingest against a stub fetcher serving canned pages: no network, no data/."""

import json

import pytest

from puolueohjelmat import db, harvest, ingest
from puolueohjelmat.config import Party, PartyIndex, Source
from puolueohjelmat.http import Response

BODY = "Tämä on ohjelman leipätekstiä, joka kertoo tavoitteista ja keinoista. " * 40


def _row(code, pid, title, year, typ, lang):
    return (
        f'<tr><td><a href="https://www.fsd.tuni.fi/pohtiva/ohjelmalistat/{code}/{pid}">{title}</a>'
        f"</td><td>Puolue</td><td>{year}</td><td>{typ}</td><td>{lang}</td>"
    )


class StubFetcher:
    """Serves {url: (status, body)}; every other URL is a 404."""

    def __init__(self, tmp_path, pages):
        self.dir = tmp_path
        self.pages = pages
        self.asked = []

    def get(self, url):
        self.asked.append(url)
        status, body = self.pages.get(url, (404, None))
        path = None
        if body is not None:
            path = self.dir / f"{len(self.asked)}{'.pdf' if url.endswith('.pdf') else '.html'}"
            path.write_bytes(body.encode() if isinstance(body, str) else body)
        return Response(url, url, status, "text/html", path, "2026-11-26T00:00:00+00:00", True)


@pytest.fixture
def index():
    return PartyIndex([
        Party("VIHR", "Vihreä liitto", pohtiva="VIHR", register_id=6),
        Party("KOK", "Kansallinen Kokoomus", pohtiva="KOK", register_id=3),
    ])


@pytest.fixture
def logged():
    rows = []
    return rows, lambda *a: rows.append(a)


def test_pohtiva_elections_merge_kunta_and_alue(tmp_path, logged):
    rows, log = logged
    pages = {f"{harvest.POHTIVA}/vaalit/{n}": (200, "") for n in harvest.POHTIVA_ELECTIONS}
    link = "ohjelmalistat/VIHR/{}"
    pages[f"{harvest.POHTIVA}/vaalit/8"] = (200, link.format(10) + link.format(11) + link.format(12))
    pages[f"{harvest.POHTIVA}/vaalit/9"] = (200, link.format(10))  # kunta + alue 2025
    pages[f"{harvest.POHTIVA}/vaalit/6"] = (200, link.format(12))  # two elections: left to the title
    pages[f"{harvest.POHTIVA}/vaalit/7"] = (503, None)
    out = harvest.pohtiva_elections(StubFetcher(tmp_path, pages), log)
    assert out == {10: "kunta-alue-2025", 11: "kunta-2025"}
    assert rows == [("pohtiva", f"{harvest.POHTIVA}/vaalit/7", "http_503", "euro-2024")]


def test_pohtiva_candidates(tmp_path, index, logged):
    rows, log = logged
    pages = {f"{harvest.POHTIVA}/vaalit/{n}": (200, "") for n in harvest.POHTIVA_ELECTIONS}
    pages[f"{harvest.POHTIVA}/vaalit/6"] = (200, "ohjelmalistat/VIHR/20")
    listing = "".join([
        _row("VIHR", 20, "Eduskuntavaaliohjelma", 2022, "vaaliohjelma", "FI"),
        _row("VIHR", 21, "Kuntavaaliohjelma 2021", 2021, "vaaliohjelma", "FI"),
        _row("VIHR", 22, "Periaateohjelma", 2006, "yleisohjelma", "FI"),
        _row("VIHR", 23, "Tiedote", 2023, "muu", "FI"),
        _row("OTHER", 24, "Toisen puolueen", 2023, "yleisohjelma", "FI"),  # not this party's
    ])
    pages[f"{harvest.POHTIVA}/ohjelmalistat/VIHR"] = (200, listing)
    pages[f"{harvest.POHTIVA}/ohjelmalistat/KOK"] = (500, None)
    cands = {c.doc_id: c for c in harvest.pohtiva_candidates(StubFetcher(tmp_path, pages), index, 2021, log)}
    assert set(cands) == {"pohtiva:20", "pohtiva:21", "pohtiva:22"}
    assert cands["pohtiva:20"].election == "eduskunta-2023"  # from the election page, not its year
    assert cands["pohtiva:21"].election == "kunta-2021"  # from the title
    assert cands["pohtiva:22"].election is None and cands["pohtiva:22"].kind == "yleisohjelma"
    assert cands["pohtiva:20"].url.endswith("/ohjelmalistat/VIHR/20") and cands["pohtiva:20"].party == "VIHR"
    statuses = {(r[0], r[2]) for r in rows}
    assert ("pohtiva", "http_500") in statuses and ("pohtiva", "skipped") in statuses


def test_register_candidates(tmp_path, index, logged):
    rows, log = logged
    listing = json.dumps([{"id": 6, "name": "Vihreä liitto"}, {"id": 99, "name": "Uusi puolue"}])
    f = StubFetcher(tmp_path, {f"{harvest.REGISTER}/publicapi/party/registered": (200, listing)})
    cands = harvest.register_candidates(f, index, log)
    assert [c.doc_id for c in cands] == ["register:6"]
    assert cands[0].url == f"{harvest.REGISTER}/publicapi/attachment/6/4/platform.pdf"
    assert cands[0].title.startswith("Vihreä liitto") and cands[0].party == "VIHR"
    assert rows[0][:3] == ("register", "99", "skipped")


def test_register_listing_failure_returns_nothing(tmp_path, index, logged):
    rows, log = logged
    assert harvest.register_candidates(StubFetcher(tmp_path, {}), index, log) == []
    assert rows == [("register", "registered", "http_404", None)]


# --- ingest ---------------------------------------------------------------------------------


def _cand(url, **kw):
    s = Source(url=url, kind="vaaliohjelma", title="Ohjelma", year=2023, party="VIHR",
               election="eduskunta-2023", **kw)
    return ingest.config_candidates([s])[0]


def _page(heading="Ilmasto", body=BODY):
    return f"<html><body><article><h2>{heading}</h2><p>{body}</p><h2>Talous</h2><p>{body}</p></article></body></html>"


def test_config_candidates_carry_fields():
    c = _cand("https://example.org/a", min_chars=50, coalition=())
    assert c.doc_id.startswith("cfg:") and c.source == "config" and c.min_chars == 50
    assert c.election == "eduskunta-2023" and c.coalition == ()


def test_ingest_ok_failed_and_short(tmp_path):
    conn = db.connect(tmp_path / "p.db")
    log_rows = []
    pages = {
        "https://example.org/ok": (200, _page()),
        "https://example.org/short": (200, _page(body="Lyhyt.")),
    }
    f = StubFetcher(tmp_path, pages)
    cands = [_cand("https://example.org/ok"), _cand("https://example.org/short"), _cand("https://example.org/gone")]
    echoed = []
    counts = ingest.ingest(conn, f, cands, lambda *a: log_rows.append(a), echo=echoed.append)
    assert counts == {"ok": 1, "failed": 2} and len(echoed) == 3
    docs = {r["url"]: r for r in conn.execute("SELECT * FROM documents")}
    ok = docs["https://example.org/ok"]
    assert ok["status"] == "ok" and ok["format"] == "html" and ok["n_sections"] == 2
    assert [r[0] for r in conn.execute("SELECT heading FROM sections WHERE doc_id=? ORDER BY ord", (ok["doc_id"],))] == ["Ilmasto", "Talous"]
    assert "min_chars" in docs["https://example.org/short"]["fail_reason"]
    assert docs["https://example.org/gone"]["fail_reason"] == "http_404"
    assert conn.execute("SELECT count(*) FROM sections WHERE doc_id != ?", (ok["doc_id"],)).fetchone()[0] == 0


def test_reingest_replaces_sections_and_clears_duplicate_mark(tmp_path):
    conn = db.connect(tmp_path / "p.db")
    f = StubFetcher(tmp_path, {"https://example.org/ok": (200, _page())})
    c = _cand("https://example.org/ok")
    ingest.ingest_one(conn, f, c, lambda *a: None)
    conn.execute("UPDATE documents SET duplicate_of = doc_id")
    f.pages["https://example.org/ok"] = (200, _page(heading="Uusi"))
    ingest.ingest_one(conn, f, c, lambda *a: None)
    assert [r[0] for r in conn.execute("SELECT heading FROM sections ORDER BY ord")] == ["Uusi", "Talous"]
    assert conn.execute("SELECT duplicate_of FROM documents").fetchone()[0] is None
    hits = conn.execute("SELECT count(*) FROM sections_fts WHERE sections_fts MATCH 'Ilmasto'").fetchone()[0]
    assert hits == 0  # the FTS index follows the replaced sections


def test_pdf_year_from_creation_date(tmp_path, monkeypatch):
    class Done:
        stdout = b"Title: x\nCreationDate:    Tue Feb 14 10:00:00 2023 EET\n"

    monkeypatch.setattr(ingest.subprocess, "run", lambda *a, **k: Done())
    assert ingest._pdf_year(tmp_path / "x.pdf") == 2023

    def missing(*a, **k):
        raise FileNotFoundError("pdfinfo")

    monkeypatch.setattr(ingest.subprocess, "run", missing)
    assert ingest._pdf_year(tmp_path / "x.pdf") is None


def test_logger_upserts(tmp_path):
    conn = db.connect(tmp_path / "p.db")
    log = ingest.make_logger(conn)
    log("pohtiva", "1", "skipped", "a")
    log("pohtiva", "1", "ok", "b")
    assert [tuple(r) for r in conn.execute("SELECT status, detail FROM harvest_log")] == [("ok", "b")]
