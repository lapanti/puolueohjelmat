"""Command line: `puolueohjelmat <command>` (or `python -m puolueohjelmat`)."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import click

from . import compare as cmp
from . import db as dbm
from . import decisions, harvest, ingest, ledger, topics
from .config import (
    DECISIONS_ENV,
    DEFAULT_DB,
    DEFAULT_DECISIONS,
    PartyIndex,
    parties,
    sources,
    validate_sources,
)
from .http import Fetcher

DB_OPT = click.option("--db", "db_path", type=click.Path(path_type=Path), default=DEFAULT_DB, show_default=True)


def _index() -> PartyIndex:
    return PartyIndex(parties())


def _closing(conn: sqlite3.Connection) -> sqlite3.Connection:
    """Close `conn` when the command ends, however it ends."""
    click.get_current_context().call_on_close(conn.close)
    return conn


def _dump(obj) -> None:
    click.echo(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


@click.group()
def main() -> None:
    """Finnish party programmes: corpus, topics, and comparison with recorded votes."""


@main.command("ingest")
@click.option("--only", type=click.Choice(["config", "register", "pohtiva"]), multiple=True,
              help="Sources to ingest (default: all three).")
@click.option("--party", "party_filter", multiple=True, help="Only these party codes.")
@click.option("--since", default=2019, show_default=True, help="Pohtiva: first year to take (plus each party's newest yleisohjelma).")
@click.option("--refresh", is_flag=True, help="Refetch instead of using data/raw/.")
@click.option("--offline", is_flag=True, help="Use data/raw/ only; a cache miss fails the document.")
@DB_OPT
def ingest_cmd(only, party_filter, since, refresh, offline, db_path) -> None:
    """Fetch, extract and store documents, then mark cross-source duplicates and map topics."""
    index = _index()
    rows = sources()
    problems = validate_sources(rows, index)
    if problems:
        raise click.ClickException("config/sources.yaml: " + "; ".join(problems))
    conn = _closing(dbm.connect(db_path))
    base_log = ingest.make_logger(conn)
    listing_failed: set[str] = set()

    def log(source, key, status, detail):
        if status.startswith("http_"):
            listing_failed.add(source)
        base_log(source, key, status, detail)

    fetcher = Fetcher(refresh=refresh, offline=offline)
    only = only or ("config", "register", "pohtiva")
    cands = []
    if "config" in only:
        cands += ingest.config_candidates(rows)
    if "register" in only:
        cands += harvest.register_candidates(fetcher, index, log)
    if "pohtiva" in only:
        cands += harvest.pohtiva_candidates(fetcher, index, since, log)
    if party_filter:
        want = {p.upper() for p in party_filter}
        cands = [c for c in cands if c.party in want or set(c.coalition) & want]
    if not party_filter:
        # a document dropped from config or no longer listed by a harvester leaves the database;
        # not when a listing page failed to load, or a transient error would delete a party's docs
        for src in only:
            if src in listing_failed:
                click.echo(f"{src}: a listing failed to load; nothing pruned")
                continue
            keep = {c.doc_id for c in cands if c.source == src}
            gone = [r[0] for r in conn.execute("SELECT doc_id FROM documents WHERE source = ?", (src,)) if r[0] not in keep]
            for doc_id in gone:
                conn.execute("DELETE FROM sections WHERE doc_id = ?", (doc_id,))
                conn.execute("UPDATE documents SET duplicate_of = NULL WHERE duplicate_of = ?", (doc_id,))
                conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
                click.echo(f"removed {doc_id} (no longer listed)")
    counts = ingest.ingest(conn, fetcher, cands, log, echo=click.echo)
    dups = ingest.mark_duplicates(conn)
    conn.commit()
    n = topics.map_sections(conn, topics.Matcher.load())
    click.echo(f"\n{counts['ok']} ok, {counts['failed']} failed; {len(dups)} duplicates marked; {n} section-topic tags")


@main.command("dedup")
@DB_OPT
def dedup_cmd(db_path) -> None:
    """Re-mark cross-source duplicates (same party, same text)."""
    conn = _closing(dbm.connect(db_path))
    for dup, kept, share in ingest.mark_duplicates(conn):
        click.echo(f"{dup} duplicate_of {kept} ({share:.0%} shared)")
    conn.commit()


@main.command("docs")
@click.option("--party", default=None)
@click.option("--failed", is_flag=True, help="List failed fetches and duplicates instead.")
@click.option("--json", "as_json", is_flag=True)
@DB_OPT
def docs_cmd(party, failed, as_json, db_path) -> None:
    """Documents per party and kind (active = ok and not a duplicate)."""
    conn = _closing(dbm.connect(db_path))
    if failed:
        rows = conn.execute(
            "SELECT doc_id, party, kind, year, title, status, fail_reason, duplicate_of, url FROM documents "
            "WHERE status != 'ok' OR duplicate_of IS NOT NULL ORDER BY party, doc_id"
        ).fetchall()
        if as_json:
            return _dump([dict(r) for r in rows])
        for r in rows:
            why = r["fail_reason"] or f"duplicate of {r['duplicate_of']}"
            click.echo(f"{r['party'] or '-':5} {r['kind']:18} {r['year'] or '':4} {r['title'][:60]:60} {why}")
        return
    q = """SELECT coalesce(party, 'hallitus') party, kind, count(*) n, sum(chars) chars,
                  sum(n_sections) sections
           FROM documents WHERE status='ok' AND duplicate_of IS NULL"""
    args = []
    if party:
        q += " AND party = ?"
        args.append(party.upper())
    rows = conn.execute(q + " GROUP BY 1, 2 ORDER BY 1, 2", args).fetchall()
    if as_json:
        return _dump([dict(r) for r in rows])
    per: dict[str, dict] = {}
    for r in rows:
        per.setdefault(r["party"], {})[r["kind"]] = r["n"]
    kinds = ["yleisohjelma", "tavoiteohjelma", "vaaliohjelma", "erityisohjelma", "vaihtoehtobudjetti", "hallitusohjelma"]
    click.echo(f"{'party':8}" + "".join(f"{k[:10]:>11}" for k in kinds) + f"{'total':>7}")
    tot = 0
    for p, ks in sorted(per.items()):
        n = sum(ks.values())
        tot += n
        click.echo(f"{p:8}" + "".join(f"{ks.get(k, 0):>11}" for k in kinds) + f"{n:>7}")
    st = conn.execute("SELECT status, count(*) FROM documents GROUP BY 1").fetchall()
    dup = conn.execute("SELECT count(*) FROM documents WHERE duplicate_of IS NOT NULL").fetchone()[0]
    click.echo(f"\nactive {tot}; " + ", ".join(f"{s} {n}" for s, n in st) + f"; duplicates {dup}")


def fts_query(text: str) -> str:
    """Plain words -> prefix terms ANDed: `ilmasto metsä` -> `"ilmasto"* "metsä"*`."""
    toks = re.findall(r"\w[\w-]*", text)
    return " ".join(f'"{t}"*' for t in toks)


@main.command("search")
@click.argument("query")
@click.option("--party", default=None)
@click.option("--kind", default=None)
@click.option("--raw", is_flag=True, help="QUERY is FTS5 syntax, passed through.")
@click.option("--limit", default=20, show_default=True)
@click.option("--json", "as_json", is_flag=True)
@DB_OPT
def search_cmd(query, party, kind, raw, limit, as_json, db_path) -> None:
    """Full-text search over programme sections (FTS5, prefix match, ä/ö kept distinct)."""
    conn = _closing(dbm.connect(db_path))
    q = f"""SELECT s.section_id, d.party, d.kind, d.year, d.title, d.url, s.heading, s.page_start,
                   s.page_end, snippet(sections_fts, 2, '[', ']', '…', 24) snip
            FROM sections_fts JOIN sections s ON s.section_id = sections_fts.rowid
            JOIN documents d USING (doc_id)
            WHERE sections_fts MATCH ? AND {topics.ACTIVE}"""
    match = query if raw else fts_query(query)
    if not match.strip():
        raise click.ClickException(f"no search terms in {query!r}")
    args: list = [match]
    if party:
        q += " AND d.party = ?"
        args.append(party.upper())
    if kind:
        q += " AND d.kind = ?"
        args.append(kind)
    try:
        rows = conn.execute(q + " ORDER BY bm25(sections_fts) LIMIT ?", args + [limit]).fetchall()
    except sqlite3.OperationalError as e:  # --raw with invalid FTS5 syntax
        raise click.ClickException(f"bad FTS5 query {match!r}: {e}") from None
    if as_json:
        return _dump([dict(r) for r in rows])
    for r in rows:
        pages = f" s. {r['page_start']}" if r["page_start"] else ""
        click.echo(f"[{r['section_id']}] {r['party'] or 'hallitus'} {r['year']} {r['title'][:60]}{pages} § {r['heading'][:50]}")
        click.echo(f"    {' '.join(r['snip'].split())}")


@main.command("show")
@click.argument("section_id", type=int)
@DB_OPT
def show_cmd(section_id, db_path) -> None:
    """One section in full, with its document and topics."""
    conn = _closing(dbm.connect(db_path))
    r = conn.execute(
        "SELECT s.*, d.title, d.party, d.year, d.url, d.kind FROM sections s JOIN documents d USING (doc_id) WHERE section_id = ?",
        (section_id,),
    ).fetchone()
    if r is None:
        raise click.ClickException(f"no section {section_id}")
    t = conn.execute("SELECT topic, in_heading, body_hits, terms FROM section_topics WHERE section_id = ?", (section_id,)).fetchall()
    click.echo(f"{r['party'] or 'hallitus'} {r['year']} {r['kind']}: {r['title']}\n{r['url']}")
    click.echo(f"doc {r['doc_id']}, section {r['ord']}, pages {r['page_start']}–{r['page_end']}")
    click.echo(f"path: {r['path']}\n# {r['heading']}\n")
    click.echo(r["text"])
    click.echo("\ntopics: " + ("; ".join(f"{x['topic']} ({'heading, ' if x['in_heading'] else ''}{x['body_hits']} hits: {x['terms']})" for x in t) or "none"))


@main.command("topics")
@click.option("--validate", "do_validate", is_flag=True, help="Check config/topics.yaml against taxonomy/topics.json.")
@click.option("--map", "do_map", is_flag=True, help="Re-tag every section.")
@click.option("--unmapped", is_flag=True, help="List the largest sections with no topic.")
@click.option("--party", default=None)
@click.option("--limit", default=40, show_default=True)
@click.option("--json", "as_json", is_flag=True)
@DB_OPT
def topics_cmd(do_validate, do_map, unmapped, party, limit, as_json, db_path) -> None:
    """Topic tagging: validate rules, (re)map sections, report coverage."""
    if do_validate:
        problems = topics.validate()
        for p in problems:
            click.echo(p)
        if problems:
            sys.exit(1)
        click.echo("config/topics.yaml: ok")
        return
    conn = _closing(dbm.connect(db_path))
    if do_map:
        click.echo(f"{topics.map_sections(conn, topics.Matcher.load())} tags")
    if unmapped:
        rows = topics.unmapped(conn, party.upper() if party else None, limit)
        if as_json:
            return _dump([dict(r) for r in rows])
        for r in rows:
            click.echo(f"[{r['section_id']}] {r['party'] or 'hallitus':5} {r['chars']:6} ch  {r['title'][:50]} § {r['heading'][:60]}")
        return
    cov = topics.coverage(conn)
    if as_json:
        return _dump(cov)
    click.echo(f"sections with ≥1 topic: {cov['mapped']} / {cov['sections']} ({cov['share']:.1%}); "
               f"by characters {cov['chars_share']:.1%}")
    click.echo("topics per section: " + ", ".join(f"{k}: {n}" for k, n in cov["topics_per_section"].items()))
    click.echo("\nper party:")
    for r in cov["per_party"]:
        click.echo(f"  {r['party']:9} {r['mapped']:5} / {r['n']:5}  {r['mapped'] / r['n']:.0%}")
    click.echo("\nper topic (sections, of which by heading):")
    for r in cov["per_topic"]:
        click.echo(f"  {r['topic']:24} {r['n']:5}  {r['by_heading']:5}")


DECISIONS_OPT = click.option(
    "--decisions", "decisions_path", type=click.Path(path_type=Path), envvar=DECISIONS_ENV,
    default=DEFAULT_DECISIONS, show_default=True,
    help=f"Decisions input: SQLite file or folder of CSVs (README 'Decisions input'); env {DECISIONS_ENV}.",
)


def _decisions(path: Path, required: bool = False):
    if Path(path).exists():
        try:
            return _closing(decisions.connect(path))
        except decisions.SchemaError as e:
            raise click.ClickException(str(e)) from None
    if required:
        raise click.ClickException(f"no decisions input at {path}")
    return None


@main.command("compare")
@click.option("--topic", required=True, help="Topic id (taxonomy/topics.json), e.g. luonnonsuojelu-ja-monimuotoisuus")
@click.option("--party", "party_codes", multiple=True, help="Party code(s); default: every party with a group in the decisions input.")
@click.option("--since", default=None, help="First vote date, YYYY-MM-DD.")
@click.option("--until", default=None, help="Last vote date, YYYY-MM-DD.")
@click.option("--arena", multiple=True, type=click.Choice(decisions.ARENAS), help="Default: all.")
@click.option("--jurisdiction", multiple=True, help="Municipality or region name(s); default: all.")
@click.option("--passages", "passages_n", default=5, show_default=True)
@click.option("--votes", "votes_n", default=8, show_default=True)
@click.option("--json", "as_json", is_flag=True)
@DECISIONS_OPT
@DB_OPT
def compare_cmd(topic, party_codes, since, until, arena, jurisdiction, passages_n, votes_n, as_json, decisions_path, db_path) -> None:
    """Programme passages on a topic next to each party's recorded votes on topic-matched decisions."""
    index = _index()
    matcher = topics.Matcher.load()
    conn = _closing(dbm.connect(db_path))
    dec = _decisions(decisions_path)
    rows: list = []
    if dec is not None:  # without votes there is nothing for a ledger row to place
        rows, problems = ledger.validate(conn, dec)
        if problems:
            raise click.ClickException("config/assessments.yaml invalid: " + "; ".join(problems))
    if party_codes:
        codes = [c.upper() for c in party_codes]
    elif dec is not None:
        voting = {r[0] for r in dec.execute("SELECT DISTINCT party FROM group_votes")}
        codes = [c for c in index.rows if c in voting]
    else:
        codes = list(index.rows)
    if topic not in matcher.rules:
        raise click.BadParameter(f"unknown topic {topic!r} (slugs: config/topics.yaml)", param_hint="--topic")
    res = cmp.compare(conn, index, matcher, topic, codes, dec, since, until, list(arena) or None,
                      list(jurisdiction) or None, rows)
    if as_json:
        return _dump(res)
    click.echo(cmp.render(res, passages_n, votes_n))


@main.command("decisions")
@click.option("--import-csv", "csv_dir", type=click.Path(path_type=Path, file_okay=False), default=None,
              help="Folder with decisions.csv + group_votes.csv to convert into the --decisions SQLite file.")
@DECISIONS_OPT
def decisions_cmd(csv_dir, decisions_path) -> None:
    """Validate a decisions input (or build one from CSV) and print its counts."""
    if csv_dir:
        try:
            n = decisions.import_csv(csv_dir, decisions_path)
        except decisions.SchemaError as e:
            raise click.ClickException(str(e)) from None
        click.echo(f"{decisions_path}: {n} decisions")
    dec = _decisions(decisions_path, required=True)
    problems = decisions.validate(dec, set(_index().rows), set(topics.taxonomy()))
    for p in problems[:50]:
        click.echo(p)
    for r in dec.execute("SELECT arena, count(*) n, sum(coalesce(yes_label, '') <> '' AND coalesce(no_label, '') <> '') d, min(date) a, max(date) b FROM decisions GROUP BY 1"):
        click.echo(f"{r['arena']:11} {r['n']:6} decisions, {r['d']} with yes/no meaning, {r['a']} … {r['b']}")
    click.echo(f"{len(problems)} problems")
    if problems:
        sys.exit(1)


@main.command("assessments")
@DECISIONS_OPT
@DB_OPT
def assessments_cmd(decisions_path, db_path) -> None:
    """Validate config/assessments.yaml against stored programme text and the decisions' own text."""
    conn = _closing(dbm.connect(db_path))
    rows, problems = ledger.validate(conn, _decisions(decisions_path))
    for p in problems:
        click.echo(p)
    click.echo(f"{len(rows)} valid rows, {len(problems)} problems")
    if problems:
        sys.exit(1)


@main.command("log")
@click.option("--source", default=None)
@click.option("--status", default=None)
@DB_OPT
def log_cmd(source, status, db_path) -> None:
    """The harvest log: what each source listed and what was done with it."""
    conn = _closing(dbm.connect(db_path))
    q, args = "SELECT * FROM harvest_log WHERE 1=1", []
    if source:
        q += " AND source = ?"
        args.append(source)
    if status:
        q += " AND status = ?"
        args.append(status)
    for r in conn.execute(q + " ORDER BY source, status, key", args):
        click.echo(f"{r['source']:8} {r['status']:10} {r['key'][:70]:70} {r['detail'] or ''}")


if __name__ == "__main__":
    main()
