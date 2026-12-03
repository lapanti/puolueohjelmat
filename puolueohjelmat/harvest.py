"""Document lists from the two harvested sources: FSD Pohtiva and puoluerekisteri.fi.

Each harvester turns its source's listing into `Candidate`s; `ingest` fetches and extracts them
the same way as config entries.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field

from .config import PartyIndex
from .http import Fetcher

POHTIVA = "https://www.fsd.tuni.fi/pohtiva"
REGISTER = "https://puoluerekisteri.fi"
REGISTER_PLATFORM = 4  # EAttachmentCategory.PLATFORM in the register's own frontend

# Pohtiva "Tyyppi" -> our kind. Pohtiva has no vaihtoehtobudjetti or hallitusohjelma type.
POHTIVA_KINDS = {
    "yleisohjelma": "yleisohjelma",
    "tavoiteohjelma": "tavoiteohjelma",
    "vaaliohjelma": "vaaliohjelma",
    "erityisohjelma": "erityisohjelma",
}


@dataclass
class Candidate:
    doc_id: str
    source: str
    url: str
    kind: str
    title: str
    party: str | None
    year: int | None
    language: str = "fi"
    election: str | None = None
    source_type: str | None = None
    min_chars: int = 2000
    coalition: tuple[str, ...] = field(default_factory=tuple)
    notes: list[str] = field(default_factory=list)


_ELECTION_RULES = [
    (r"kunta-? ja aluevaal|kunta- ja aluevaal", "kunta-alue"),
    (r"aluevaal|maakuntavaal|välvärdsområdesval", "alue"),
    (r"(?<!edus)kuntavaal|kommunalval", "kunta"),  # not inside "eduskuntavaalit"
    (r"eurovaal|europarlamenttivaal|eu-vaal|europaval|europarlamentsval", "euro"),
    (r"eduskuntavaal|riksdagsval", "eduskunta"),
    (r"presidentinvaal|presidentval", "presidentti"),
]


def election_of(title: str, year: int | None) -> str | None:
    """The election a Pohtiva vaaliohjelma is for, read from its title, or None."""
    t = title.lower()
    m = re.search(r"\b(19|20)\d\d\b", t)
    y = int(m.group(0)) if m else year
    for pattern, prefix in _ELECTION_RULES:
        if re.search(pattern, t):
            return f"{prefix}-{y}" if y else None
    return None


_ROW = re.compile(
    r'<a href="https://www\.fsd\.tuni\.fi/pohtiva/ohjelmalistat/([A-Z0-9]+)/(\d+)">\s*(.*?)\s*</a>'
    r"\s*</td>\s*<td>(.*?)</td>\s*<td>(\d{4})?</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>",
    re.DOTALL,
)


def parse_pohtiva_list(page: str) -> list[dict]:
    rows = []
    for code, pid, title, _party, year, typ, lang in _ROW.findall(page):
        rows.append(
            {
                "code": code,
                "id": int(pid),
                "title": html.unescape(" ".join(title.split())),
                "year": int(year) if year else None,
                "type": typ.strip(),
                "language": lang.strip().lower(),
            }
        )
    return rows


def select_pohtiva(
    rows: list[dict], since: int, listed: set[int] | frozenset = frozenset()
) -> tuple[list[dict], list[tuple[dict, str]]]:
    """Which listed documents to ingest, and why the others were left out.

    Kept: every document of a mapped type from `since` on; every document an election page from
    `since` on lists (an eduskunta-2019 programme can be dated 2018); and the newest
    yleisohjelma whatever its year (a party's standing programme can be old). Finnish only,
    unless the party has no Finnish document of that type and year (SFP's programmes are often
    Swedish-only).
    """
    keep, skipped = [], []
    # A translation shares its original's election when an election page lists both; otherwise
    # its type and year, and it can be dated a year apart (KESK 2019 sv vs fi 2018). An SFP
    # riksdagsvalsprogram is no translation of SFP's Finnish EU programme of the same year.
    fi_el = {(r["type"], r.get("election")) for r in rows if r["language"] == "fi" and r.get("election")}
    fi_year = {
        (r["type"], (r["year"] or 0) + d) for r in rows if r["language"] == "fi" for d in (-1, 0, 1)
    }

    def translated(r: dict) -> bool:
        if r.get("election"):
            return (r["type"], r["election"]) in fi_el
        return (r["type"], r["year"]) in fi_year

    yleis = [r for r in rows if r["type"] == "yleisohjelma" and r["year"]]
    newest_yleis = max((r["year"] for r in yleis), default=None)
    for r in rows:
        if r["type"] not in POHTIVA_KINDS:
            skipped.append((r, f"type {r['type']!r} not mapped"))
        elif r["language"] != "fi" and translated(r):
            skipped.append((r, f"{r['language']} translation of a Finnish document"))
        elif r["language"] not in ("fi", "sv"):
            skipped.append((r, f"language {r['language']}"))
        elif (r["year"] or 0) >= since or r["id"] in listed or r["type"] == "yleisohjelma" and r["year"] == newest_yleis:
            keep.append(r)
        else:
            skipped.append((r, f"before {since}"))
    return keep, skipped


# Pohtiva's election pages (www.fsd.tuni.fi/pohtiva/vaalit/<n>) list the vaaliohjelmat parties
# published for each election; a vaaliohjelma's `election` comes from these, and from its title
# only when no page lists it. Add the next page here when Pohtiva opens it (eduskunta-2027).
POHTIVA_ELECTIONS = {
    1: "kunta-2017", 2: "eduskunta-2019", 3: "euro-2019", 4: "kunta-2021", 5: "alue-2022",
    6: "eduskunta-2023", 7: "euro-2024", 8: "kunta-2025", 9: "alue-2025",
}


def pohtiva_elections(fetcher: Fetcher, log) -> dict[int, str]:
    """Pohtiva document id -> election, from the election pages."""
    seen: dict[int, set[str]] = {}
    for n, election in POHTIVA_ELECTIONS.items():
        url = f"{POHTIVA}/vaalit/{n}"
        r = fetcher.get(url)
        if not r.ok:
            log("pohtiva", url, f"http_{r.status}", election)
            continue
        for pid in re.findall(r"ohjelmalistat/[A-Z0-9]+/(\d+)", r.text()):
            seen.setdefault(int(pid), set()).add(election)
    out = {}
    for pid, els in seen.items():
        years = {e.rpartition("-")[2] for e in els}
        prefixes = {e.rpartition("-")[0] for e in els}
        if len(years) == 1 and prefixes == {"kunta", "alue"}:
            out[pid] = f"kunta-alue-{years.pop()}"
        elif len(els) == 1:
            out[pid] = els.pop()
        # listed for two different elections: the page lists a periaateohjelma, not an election
        # programme, or reuses one; left to the title rule
    return out


def pohtiva_candidates(
    fetcher: Fetcher, index: PartyIndex, since: int, log
) -> list[Candidate]:
    out = []
    elections = pohtiva_elections(fetcher, log)
    listed = {pid for pid, e in elections.items() if int(e.rpartition("-")[2]) >= since}
    for code_pohtiva, party in sorted(index.by_pohtiva.items()):
        url = f"{POHTIVA}/ohjelmalistat/{code_pohtiva}"
        r = fetcher.get(url)
        if not r.ok:
            log("pohtiva", url, f"http_{r.status}", None)
            continue
        rows = [x for x in parse_pohtiva_list(r.text()) if x["code"] == code_pohtiva]
        for x in rows:
            x["election"] = elections.get(x["id"])
        keep, skipped = select_pohtiva(rows, since, listed)
        for row, why in skipped:
            log("pohtiva", str(row["id"]), "skipped", f"{party} {row['year']} {row['title']}: {why}")
        for row in keep:
            kind = POHTIVA_KINDS[row["type"]]
            out.append(
                Candidate(
                    doc_id=f"pohtiva:{row['id']}",
                    source="pohtiva",
                    url=f"{POHTIVA}/ohjelmalistat/{code_pohtiva}/{row['id']}",
                    kind=kind,
                    title=row["title"],
                    party=party,
                    year=row["year"],
                    language=row["language"],
                    election=(
                        elections.get(row["id"]) or election_of(row["title"], row["year"])
                        if kind == "vaaliohjelma" else None
                    ),
                    source_type=row["type"],
                    min_chars=200,  # an archive page is the document itself; only an empty one fails
                )
            )
    return out


def register_candidates(fetcher: Fetcher, index: PartyIndex, log) -> list[Candidate]:
    """The yleisohjelma PDF of every registered party. Parties registered before the online
    register (all parliamentary parties, SKP) answer HTTP 500 for it: logged, not 'no programme'."""
    r = fetcher.get(f"{REGISTER}/publicapi/party/registered")
    if not r.ok:
        log("register", "registered", f"http_{r.status}", None)
        return []
    out = []
    for p in json.loads(r.text()):
        pid = p["id"]
        party = index.by_register.get(pid)
        if party is None:
            log("register", str(pid), "skipped", f"party id {pid} {p['name']!r} not in parties.yaml")
            continue
        out.append(
            Candidate(
                doc_id=f"register:{pid}",
                source="register",
                url=f"{REGISTER}/publicapi/attachment/{pid}/{REGISTER_PLATFORM}/platform.pdf",
                kind="yleisohjelma",
                title=f"{index.get(party).name}: yleisohjelma (puoluerekisteri)",
                party=party,
                year=None,
                source_type="platform",
                min_chars=200,  # a filed programme can be one page (Hamppupuolue)
            )
        )
    return out
