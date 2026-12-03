"""Paths and config files. Every other module reads config through here."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DATA = ROOT / "data"
RAW = DATA / "raw"  # fetched bytes, one file per URL (gitignored)
DEFAULT_DB = DATA / "puolueohjelmat.db"
TOPICS_JSON = ROOT / "taxonomy" / "topics.json"
# Decisions database (schema: README "Decisions input"); --decisions or this env var overrides.
DECISIONS_ENV = "PUOLUEOHJELMAT_DECISIONS"
DEFAULT_DECISIONS = DATA / "decisions.db"

KINDS = (
    "yleisohjelma",
    "tavoiteohjelma",
    "vaaliohjelma",
    "erityisohjelma",
    "vaihtoehtobudjetti",
    "hallitusohjelma",
)
ELECTION_PREFIXES = ("eduskunta", "kunta", "alue", "kunta-alue", "euro", "presidentti")


@dataclass(frozen=True)
class Party:
    code: str
    name: str
    pohtiva: str | None = None
    register_id: int | None = None


@dataclass(frozen=True)
class Source:
    url: str
    kind: str
    title: str
    year: int | None = None
    party: str | None = None
    election: str | None = None
    language: str = "fi"
    min_chars: int = 2000
    coalition: tuple[str, ...] = field(default_factory=tuple)


def _yaml(name: str) -> dict:
    return yaml.safe_load((CONFIG / name).read_text(encoding="utf-8"))


def parties(path: Path | None = None) -> list[Party]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path else _yaml("parties.yaml")
    return [Party(**row) for row in data["parties"]]


class PartyIndex:
    """Lookups from each source's own code to this repo's party code."""

    def __init__(self, rows: list[Party]):
        self.rows = {p.code: p for p in rows}
        self.by_pohtiva = {p.pohtiva: p.code for p in rows if p.pohtiva}
        self.by_register = {p.register_id: p.code for p in rows if p.register_id is not None}

    def get(self, code: str) -> Party:
        try:
            return self.rows[code.upper()]
        except KeyError:
            raise KeyError(f"unknown party {code!r}; see config/parties.yaml") from None


def sources(path: Path | None = None) -> list[Source]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path else _yaml("sources.yaml")
    out = []
    for row in data["sources"]:
        row = dict(row)
        row["coalition"] = tuple(row.get("coalition") or ())
        out.append(Source(**row))
    return out


def validate_sources(rows: list[Source], index: PartyIndex) -> list[str]:
    """Problems in sources.yaml, `[]` when consistent."""
    problems = []
    seen: set[str] = set()
    for s in rows:
        where = s.title or s.url
        if s.url in seen:
            problems.append(f"{where}: duplicate url")
        seen.add(s.url)
        if s.kind not in KINDS:
            problems.append(f"{where}: unknown kind {s.kind!r}")
        if s.kind == "hallitusohjelma":
            if s.party:
                problems.append(f"{where}: a hallitusohjelma has no party, list the coalition")
            for c in s.coalition:
                if c not in index.rows:
                    problems.append(f"{where}: unknown coalition party {c!r}")
        elif not s.party or s.party not in index.rows:
            problems.append(f"{where}: unknown party {s.party!r}")
        if s.election:
            prefix, _, year = s.election.rpartition("-")
            if prefix not in ELECTION_PREFIXES or not year.isdigit():
                problems.append(f"{where}: bad election {s.election!r}")
            if s.kind != "vaaliohjelma":
                problems.append(f"{where}: election set on a {s.kind}")
        elif s.kind == "vaaliohjelma":
            problems.append(f"{where}: vaaliohjelma without election")
    return problems
