from puolueohjelmat import config, harvest, topics
from puolueohjelmat.config import TOPICS_JSON


def test_party_codes_unique_and_sources_valid():
    rows = config.parties()
    for attr in ("code", "pohtiva", "register_id"):
        vals = [getattr(p, attr) for p in rows if getattr(p, attr) is not None]
        assert len(vals) == len(set(vals)), attr
    index = config.PartyIndex(rows)
    assert index.by_pohtiva["SFP"] == "RKP" and index.by_register[6] == "VIHR"
    assert config.validate_sources(config.sources(), index) == []


def test_validate_sources_catches_errors():
    index = config.PartyIndex(config.parties())
    bad = [
        config.Source(url="u1", kind="vaaliohjelma", title="a", party="VIHR"),
        config.Source(url="u2", kind="puolueohjelma", title="b", party="VIHR"),
        config.Source(url="u3", kind="yleisohjelma", title="c", party="XYZ"),
    ]
    problems = config.validate_sources(bad, index)
    assert any("without election" in p for p in problems)
    assert any("unknown kind" in p for p in problems)
    assert any("unknown party" in p for p in problems)


def test_topic_rules_match_taxonomy():
    assert TOPICS_JSON.exists()
    assert topics.validate() == []


def test_section_threshold():
    m = topics.Matcher({"luonnonsuojelu-ja-monimuotoisuus": ["luonto"], "ilmastopolitiikka": ["ilmasto"]})
    hits = {h.topic: h for h in m.section("Luonto ja ihminen", "", "Teksti ilmastosta kerran.")}
    assert set(hits) == {"luonnonsuojelu-ja-monimuotoisuus"} and hits["luonnonsuojelu-ja-monimuotoisuus"].in_heading
    # body alone needs 2 + len // 4000 hits
    assert [h.topic for h in m.section("", "", "ilmasto ilmasto")] == ["ilmastopolitiikka"]
    long = "ilmasto ilmasto " + "x" * 8000
    assert m.section("", "", long) == []
    # an enclosing chapter heading never tags on its own
    assert m.section("Alaluku", "Luonto", "muuta") == []


def test_item_match():
    m = topics.Matcher({"luonnonsuojelu-ja-monimuotoisuus": ["luonnonsuojel"]})
    assert m.item("Luonnonsuojelulain muuttaminen")[0].topic == "luonnonsuojelu-ja-monimuotoisuus"
    assert m.item("Muu asia", "luonnonsuojelu mainitaan kerran") == []
    assert m.item("Muu asia", "luonnonsuojelu ja luonnonsuojelualue")[0].body_hits == 2


def test_validate_catches_taxonomy_and_rule_mismatches(tmp_path):
    tax = tmp_path / "topics.json"
    tax.write_text(
        '{"areas": {"a": {"label": "A", "sector": "x"}}, "topics": {'
        '"ok": {"area": "a", "label": "Ok"}, "lost": {"area": "zz", "label": ""}}}',
        encoding="utf-8",
    )
    rules = tmp_path / "rules.yaml"
    rules.write_text("topics:\n  ok: ['(']\n  extra: [x]\n", encoding="utf-8")
    joined = " ".join(topics.validate(rules, tax))
    for needle in ("unknown area 'zz'", "lost: no label", "topics.extra: not in", "lost: in taxonomy", "bad regex"):
        assert needle in joined
    assert topics.validate(rules, tmp_path / "none.json") == [f"{tmp_path / 'none.json'} missing"]


def test_every_area_has_a_topic():
    used = {t["area"] for t in topics.taxonomy().values()}
    assert used == set(topics.areas())


LISTING = """
<tr>
   <td>
      <a href="https://www.fsd.tuni.fi/pohtiva/ohjelmalistat/VIHR/1563">
      Aluevaaliohjelma 2025 - Arki ratkaisee
      </a>
   </td>
   <td>Vihreä liitto</td>
   <td>2025</td>
   <td>vaaliohjelma</td>
   <td>FI</td>
<tr>
   <td>
      <a href="https://www.fsd.tuni.fi/pohtiva/ohjelmalistat/VIHR/1500">
      Valprogram 2025
      </a>
   </td>
   <td>Vihreä liitto</td>
   <td>2025</td>
   <td>vaaliohjelma</td>
   <td>SV</td>
"""


def test_pohtiva_listing_and_selection():
    rows = harvest.parse_pohtiva_list(LISTING)
    assert [(r["id"], r["year"], r["type"], r["language"]) for r in rows] == [
        (1563, 2025, "vaaliohjelma", "fi"), (1500, 2025, "vaaliohjelma", "sv"),
    ]
    old = {"code": "VIHR", "id": 1, "title": "Periaateohjelma", "year": 2006, "type": "yleisohjelma", "language": "fi"}
    older = {**old, "id": 2, "year": 1990}
    early = {**old, "id": 3, "year": 2018, "type": "vaaliohjelma", "title": "Eduskuntavaaliohjelma"}
    keep, skipped = harvest.select_pohtiva(rows + [old, older, early], 2019, {3})
    assert {r["id"] for r in keep} == {1563, 1, 3}  # newest yleisohjelma kept; 3 is listed for 2019
    assert any("translation" in why for _, why in skipped)


def test_election_of_title():
    assert harvest.election_of("Kunta- ja aluevaaliohjelma 2025", 2025) == "kunta-alue-2025"
    assert harvest.election_of("Europarlamenttivaaliohjelma 2024", 2024) == "euro-2024"
    assert harvest.election_of("Eduskuntavaaliohjelma", 2019) == "eduskunta-2019"
    assert harvest.election_of("Tavoitteemme", 2019) is None
