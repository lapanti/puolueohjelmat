# puolueohjelmat

Finnish party programmes in a local SQLite database, split into sections by each document's own
headings, tagged with a topic taxonomy, and set next to how each party's groups voted in
parliament and in councils, read from a decisions input in a documented generic schema.

It answers questions like *what does each party's programme say about forests*, and *how did
each party's group vote on decisions about forests*, side by side, with a source for every line,
and without claiming one implies the other (see "Analytical honesty").

Deterministic code only; no language model anywhere in the pipeline. Code: AGPL-3.0-or-later
(`LICENSE`), which also covers the topic taxonomy in `taxonomy/`. Data this project produces or
ships: CC BY 4.0 (`LICENSE-DATA`). Source documents
stay their publishers' property and are not in this repository (`DATA.md`).

Finnish terms used throughout: *puolueohjelma* (party programme), *yleisohjelma* (general
programme), *tavoiteohjelma* (goals programme for a term), *vaaliohjelma* (election programme),
*erityisohjelma* (programme on one policy area), *vaihtoehtobudjetti* (an opposition party's
alternative budget), *hallitusohjelma* (government programme), *eduskunta* (parliament),
*kunnanvaltuusto* (municipal council), *pöytäkirja* (minutes).

## Status

Load of 2026-11-26 (`puolueohjelmat docs`): **227 active documents** (251 fetched, 24 marked as
cross-source duplicates; 10 failed), 4 725 sections plus 22 tables of contents, from three
sources: 54 from `config/sources.yaml`, 163 from FSD Pohtiva, 10 from puoluerekisteri.fi.

| party | yleis | tavoite | vaali | erityis | vaihtoehtobudjetti | total |
|---|--:|--:|--:|--:|--:|--:|
| VIHR | 2 | 1 | 8 | 16 | 2 | 29 |
| KOK | 1 | 3 | 8 | 11 | 2 | 25 |
| PS | 1 | 0 | 7 | 11 | 0 | 19 |
| VAS | 1 | 3 | 7 | 6 | 2 | 19 |
| SDP | 1 | 4 | 8 | 3 | 2 | 18 |
| VAPL | 1 | 0 | 5 | 8 | 0 | 14 |
| KESK | 1 | 1 | 10 | 0 | 1 | 13 |
| KD | 1 | 0 | 8 | 4 | 0 | 13 |
| RKP | 2 | 0 | 9 | 2 | 0 | 13 |
| LIB | 2 | 2 | 8 | 0 | 0 | 12 |
| SKP | 1 | 0 | 10 | 0 | 0 | 11 |
| LIIK | 2 | 1 | 6 | 0 | 1 | 10 |
| AP 7, EOP 6, SML 6, KRI 4, VKK 2, HAMP 1, SGP 1, TP 1 | | | | | | 28 |
| government (Rinne 2019, Marin 2019, Orpo 2023) | | | | | | 3 |

Every party in the register on 2026-11-26 (20) has at least one document. Parliamentary election
programmes: `eduskunta-2019` 12 parties (13 documents), `eduskunta-2023` 15 parties (17), and
`eduskunta-2027` 3 parties so far (LIB, SML, VAPL). Vaihtoehtobudjetit for both 2026 and 2027:
SDP, VIHR, VAS; 2026 only: KESK; 2027 only: LIIK. KOK's two are for 2021 and 2022. Government
parties (KOK, PS, RKP, KD) published none for 2026–2027. Exact per-kind counts:
`puolueohjelmat docs`; failures and duplicates: `docs --failed`.

**What did not come in, and why** (`docs --failed`, `log --status http_500`):

- puoluerekisteri.fi answers HTTP 500 for the yleisohjelma PDF of the 9 parties registered before
  the online register (SDP, KESK, KOK, RKP, KD, VIHR, VAS, PS, LIIK). That is the register's
  response, not "no programme"; their programmes come from Pohtiva and the party sites.
- `perussuomalaiset.fi/tietoa-meista/puolueohjelma/` is a list of links; the PS programme comes
  from Pohtiva.
- `PS-runkolehti-4_2025_netti.pdf`, sometimes cited as the "PS vaihtoehtobudjetti 2026", is an
  issue of the party paper whose budget pages review the opposition's budgets; it is left out
  (`sources.yaml` says why).
- A few documents mix languages (the Vihreät 2026 maahanmuuttopoliittinen ohjelma carries an
  English version; Vapauden liitto's foreign-policy page an English one); the topic rules are
  Finnish, so those sections mostly stay unmapped.

## Install

Requirements: Python 3.11+, SQLite with FTS5 (the CPython builds on Linux and macOS have it), and
poppler's `pdftohtml` and `pdfinfo` for PDFs.

```bash
git clone https://github.com/lapanti/puolueohjelmat && cd puolueohjelmat
uv venv .venv && uv pip install -e '.[dev]'     # or: python -m venv .venv && .venv/bin/pip install -e '.[dev]'
sudo apt install poppler-utils                   # macOS: brew install poppler
.venv/bin/pytest                                 # offline; no network, no data/ needed
```

The repository ships no documents and no database: the first `ingest` fetches every source
(a few hundred requests, at most one per second per host) into `data/`.

### Quick start

```bash
.venv/bin/puolueohjelmat ingest                       # build data/puolueohjelmat.db
.venv/bin/puolueohjelmat docs                         # what came in, per party and kind
.venv/bin/puolueohjelmat search "vanhat metsät" --party VIHR
.venv/bin/puolueohjelmat topics                       # topic coverage, with the unmapped share
# with the synthetic decisions input shipped for tests (the votes are invented):
.venv/bin/puolueohjelmat compare --topic luonnonsuojelu-ja-monimuotoisuus --party VIHR --decisions tests/fixtures/decisions
```

## Use

```bash
.venv/bin/puolueohjelmat ingest                  # all sources; cached in data/raw/
.venv/bin/puolueohjelmat ingest --offline        # rebuild from the cache, no network (~1 min)
.venv/bin/puolueohjelmat ingest --only config --party VIHR
.venv/bin/puolueohjelmat docs [--party VIHR] [--failed] [--json]
.venv/bin/puolueohjelmat search "vanhat metsät" [--party VIHR] [--kind vaaliohjelma] [--json]
.venv/bin/puolueohjelmat show 5956                # one section in full, with its topics
.venv/bin/puolueohjelmat topics [--validate | --map | --unmapped [--party PS]] [--json]
.venv/bin/puolueohjelmat decisions --decisions votes.db          # validate a decisions input
.venv/bin/puolueohjelmat decisions --import-csv votes/ --decisions votes.db
.venv/bin/puolueohjelmat compare --topic luonnonsuojelu-ja-monimuotoisuus --decisions votes.db [--party VIHR] [--since 2023-04-01]
                                 [--arena parliament] [--jurisdiction Esimerkkilä] [--json]
.venv/bin/puolueohjelmat assessments --decisions votes.db        # validate the judged ledger
.venv/bin/puolueohjelmat log [--source pohtiva] [--status skipped]
```

## Sources

| Source | What | How |
|---|---|---|
| `config/sources.yaml` | documents on the parties' own sites and valtioneuvosto.fi: 2023 election programmes, current yleis-/tavoiteohjelmat, vaihtoehtobudjetit 2026 and 2027, PS säästölista, special programmes, the 2019 and 2023 government programmes | one entry per document: `party`, `kind`, `election`, `year`, `url`, `title`; validated on every `ingest` |
| puoluerekisteri.fi | the yleisohjelma each registered party filed | `publicapi/party/registered`, then `publicapi/attachment/<id>/4/platform.pdf` (category 4 = PLATFORM in the register's own frontend) |
| FSD Pohtiva | archive of party programmes as HTML | `ohjelmalistat/<party>` for each party in `config/parties.yaml`; `vaalit/1–9` for which election a vaaliohjelma belongs to |

Each config URL was checked against the document it serves on 2026-11-26. Note for anyone
reusing older link lists: Valtioneuvoston julkaisuja 2019:31 (handle 10024/161931) is the
**Marin** programme, not Rinne's; Rinne's is julkaisut.valtioneuvosto.fi item 11111/11202.

**Adding the 2027 parliamentary programmes** is one line per party in `config/sources.yaml`:

```yaml
- {party: VIHR, kind: vaaliohjelma, election: eduskunta-2027, year: 2027, url: "https://…", title: "…"}
```

then `ingest --only config --party VIHR`. When Pohtiva opens an "Eduskuntavaalit 2027" page,
add its number to `harvest.POHTIVA_ELECTIONS`.

**Pohtiva selection** (`harvest.select_pohtiva`): every document of a mapped type
(yleis-, tavoite-, vaali-, erityisohjelma) from 2019 on, every document an election page from 2019
on lists, and each party's newest yleisohjelma whatever its year. Finnish only, unless no
Finnish original exists: a Swedish or English document is skipped as a translation when a
Finnish one of the same type is listed for the same election (or, with no election, dated within
a year). SFP's Swedish-only *Mera tillsammans* (eduskunta-2019) is kept that way. Every skipped
row is in `log --source pohtiva --status skipped` with its reason.

**`election`** for a Pohtiva vaaliohjelma comes from the election pages; a document listed on both
the kunta and alue page of one year is `kunta-alue-<year>`. Only a document no page lists gets its
election from its title (`harvest.election_of`), or none.

**Duplicates.** The same text often exists twice: the Vihreät 2023 eduskuntavaaliohjelma as a PDF
and as Pohtiva HTML. Documents of the same party *from different sources* whose 3-word shingles
overlap by ≥ 60 % of the smaller one (a PDF and its Pohtiva transcription share 0.72–0.79 of
them, different documents of one party ≤ 0.21; all 24 marked pairs were checked by title on
2026-11-26) are marked `duplicate_of` the preferred copy: a party-site
PDF, then a register PDF, then Pohtiva HTML, then a party web page (PDFs carry page numbers);
then the longer text. Duplicates stay in the database and are left out of search, topics and
`compare`. Within one source nothing is marked: those documents were listed on purpose, and
revisions (Rinne → Marin programme) share most of their text.

Raw responses are cached under `data/raw/` with a JSON sidecar (status, content type, final URL,
fetch time). `data/` is gitignored: the PDFs are third-party works and the database is
rebuildable.

### Licences and terms of the sources

| Source | Who publishes | Terms |
|---|---|---|
| Party sites (`config/sources.yaml`) | each party | the party's copyright; no licence to redistribute is assumed |
| valtioneuvosto.fi, julkaisut.valtioneuvosto.fi | Valtioneuvosto (Finnish Government) | the publication's own terms, as stated on its page |
| puoluerekisteri.fi | Oikeusministeriö's party register | the party's own document, filed with the register; the register's terms of use |
| FSD Pohtiva | Finnish Social Science Data Archive (FSD), Tampere University | the parties' texts, transcribed; cite "FSD Pohtiva – Poliittisten ohjelmien tietovaranto" and the archive's terms of use |

This project downloads each document for local indexing and analysis and never redistributes it
(`DATA.md`). Check a source's current terms yourself before republishing anything beyond short
quotations. The fetcher identifies itself (`http.USER_AGENT`), waits a second between requests to
one host, and caches every response so a rebuild makes no requests.

## Extraction and page references

| `split_method` | documents | how |
|---|--:|---|
| `html-headings` | 185 | the page's `<h1>`–`<h4>`, inside its content root (Pohtiva `div.platform`, `.entry-content`, `<article>`, `<main>`, `<body>`; of several `<article>`s, every one with ≥ 10 % of the largest one's text, since sfp.fi puts each chapter in its own); nav, header, footer, forms and cookie/share/menu elements skipped |
| `fontsize` | 21 | PDF lines set ≥ 1.25 × the body size and ≤ 160 characters; wrapped heading lines merged; heading level by size rank |
| `outline` | 14 | the PDF's own bookmarks, each placed at the line on its page that matches it (spaces ignored; the page's spelling kept), else at the top of the page |
| `pages` | 6 | one section per page, when the font-size split finds nothing usable (one giant section, or more sections than pages) |
| `single` | 1 | a one-page document with no headings |

PDFs go through `pdftohtml -xml` (poppler). Running headers and footers (a short line on ≥ 30 % of
pages) and bare page numbers are dropped. A section shorter than 120 characters is folded into the
next one with its heading kept in the text. Tables of contents (so headed, or mostly dot leaders;
22 sections) are stored and searchable but never topic-tagged.

**Pages are physical page indexes (1-based), not the numbers printed on the pages.** HTML
documents (Pohtiva and party web pages) have no pages: `page_start` is NULL and `compare` prints
the section heading instead. Pohtiva's HTML is a transcription; for a page reference to the
original, the party PDF is the source.

## Data model

One SQLite file, `data/puolueohjelmat.db`, rebuildable from the cache with `ingest --offline`.
A *document* is one programme from one source; a *section* is the text under one of its own
headings; a *section topic* is one keyword-rule match, kept with the matched strings. The
decisions input (votes) is a separate, read-only file with its own schema ("Decisions input"),
and the judged ledger is `config/assessments.yaml`.

```
documents      doc_id (cfg:<url hash> | register:<id> | pohtiva:<id>), source, party, coalition,
               kind, election, year, title, language, url, final_url, format, source_type,
               status (ok | failed), fail_reason, split_method, pages, chars, n_sections,
               duplicate_of, notes
sections       section_id, doc_id, ord, heading, level, path (enclosing headings), page_start,
               page_end, text, chars, toc
sections_fts   FTS5 over heading, path, text; tokenize unicode61 remove_diacritics 0 (ä ≠ a)
section_topics section_id, topic, in_heading, body_hits, terms (the matched strings)
harvest_log    source, key, status (ok | skipped | failed | http_<code>), detail, at
```

`search` turns plain words into prefix terms (`ilmasto metsä` → `"ilmasto"* "metsä"*`), because
Finnish inflects; `--raw` passes FTS5 syntax through.

## Topics

The taxonomy is this project's `taxonomy/topics.json`: 12 policy areas, one per ministry sector
(*hallinnonala*: VM, TEM, STM, OKM, YM, MMM, LVM, SM, OM, UM, PLM) plus local and regional
government, and 46 topics within them, chosen from the recurring main headings of the
programmes in the corpus. Each topic has an `area`, a Finnish `label` and a `covers` note. A
topic names a subject only: it has no poles and says nothing about direction.
`config/topics.yaml` holds the stems that recognise each topic in Finnish text; `topics
--validate` fails when a topic is missing on either side or names an unknown area. The same matcher tags programme sections and decisions:

| what | tagged when |
|---|---|
| programme section | a stem in its own heading, or ≥ 2 + len(text) // 4000 stem hits in its body; enclosing chapter headings never tag on their own |
| decision | the adapter's own `topics` column when it is set; else a stem in `item_title`, or ≥ 3 hits in `proposal_text` |

**Coverage, 2026-12-03** (`topics`, corpus of 2026-11-26): 4 161 of 4 725 active sections
(**88.1 %**) carry at least one topic, 96.1 % of the text by characters. Sections are often on
several topics (median 3 among tagged sections; 953 on exactly one). The unmapped 564 are listed
largest first by `topics --unmapped`: mostly public-administration and procurement chapters,
Swedish or English sections, and party history. Coverage measures that a stem matched, not
that the tag is right: spot-check with `show <section_id>`, which prints the matched terms.

## Compare

`compare --topic <topic id> --decisions <input>` gives, per party:

- **programme passages**: every active section on the topic in the party's documents, plus the
  government programmes of coalitions it sat in (marked `[hallitusohjelma]`), newest first, with
  document, page or heading, URL and a snippet around the first match;
- **votes, per arena** (parliament, regional, municipal): every topic-matched decision in which
  the party's group cast a vote, with the record's own yes/no meaning, the group's raw
  yes / no / abstain / absent counts, `⚠` on decisions the adapter flagged, how the topic was
  matched, and `source_url`.

Without a decisions input it prints the passages only.

Each vote carries a `status`:

| status | meaning |
|---|---|
| `related, direction unassessed` | on the topic, yes/no meaning known, nobody has judged it against a passage |
| `related, direction unknown` | on the topic, the record gives no meaning for yes and no: no directional claim is available |
| `assessed: with passage` / `against passage` / `no group majority` (no side has over half of the group's yes + no + abstain) | a validated row of the judged ledger exists |

The ledger, `config/assessments.yaml` (format in `puolueohjelmat/ledger.py`), is the only place a
vote is placed for or against a programme passage. A row names one document, a verbatim passage,
one `decision_id`, which side of the vote the passage supports, and a verbatim quote of the
decision's own text (`item_title`, `proposal_text`, `yes_label`, `no_label`,
`direction_evidence`), with a rationale and who judged it. `compare` and `assessments` refuse to
run when a passage or quote is no longer verbatim in its source. The group's side is the strict
majority of its yes and no votes. The ledger is empty on 2026-11-26.

Sample with the synthetic fixture, `compare --topic luonnonsuojelu-ja-monimuotoisuus --party VIHR --decisions
tests/fixtures/decisions --passages 1 --votes 2` (shortened; the passages are real, the votes
are invented):

```
# luonnonsuojelu-ja-monimuotoisuus — Luonnonsuojelu ja luonnon monimuotoisuus
decisions on topic (all … now): municipal 2, parliament 2

## VIHR — Vihreä liitto
Programme passages: 82 sections in 21 documents
- 2026 Hyvä elämä maapallon rajoissa – Vihreiden puolueohjelma 2027–2031 (s. 5, § 1 Yhden pallon politiikkaa - torjutaan ilmastokriisi ja luontokato)
    “Ilmastokriisi, luontokato, saastuminen ja muut ympäristökriisit ovat aikamme vakavimpia …”

Parliament: 2 topic votes with the group voting, 1 with yes/no meaning from the record, 0 ⚠ suspect, 0 assessed
- 2024-05-03 Eduskunta: Luonnonsuojelualueiden rahoitus
    yes = ? / no = ?
    group: yes 1, no 0, abstain 0, absent 1 — related, direction unknown; matched on title (luonnonsuojel, suojelualue)
- 2024-05-02 Eduskunta: Hallituksen esitys luonnonsuojelulain muuttamisesta
    yes = Mietintö / no = Hylkäysehdotus
    group: yes 0, no 2, abstain 0, absent 0 — related, direction unassessed; matched on title (luonnonsuojel)

Municipal councils (Esimerkkilä): 2 topic votes with the group voting, 1 with yes/no meaning from the record, 1 ⚠ suspect, 0 assessed
- 2025-09-08 Esimerkkilä / Kunnanhallitus: Lautakuntien päätökset ⚠
    yes = ? / no = ?
    group: yes 1, no 1, abstain 0 — related, direction unknown; matched on adapter
```

`--json` gives the same with every passage and vote, and `_meta.caller_must`.

## Decisions input

Votes come from outside this project: an adapter turns a parliament's or a council's record into
two tables, as an SQLite file or as a folder of `decisions.csv` + `group_votes.csv` (UTF-8, header
row). `decisions --decisions <input>` validates it; `decisions --import-csv <folder> --decisions
out.db` converts CSV to SQLite. The path comes from `--decisions`, else the environment variable
`PUOLUEOHJELMAT_DECISIONS`, else `data/decisions.db`. A synthetic example is in
`tests/fixtures/decisions/`.

`decisions` — one row per roll-call vote (one round, where an item had several):

| column | | meaning |
|---|---|---|
| `decision_id` | required | the adapter's stable id, unique, e.g. `parliament:55222`, `municipal:<place>:<item>#2` |
| `arena` | required | `parliament` \| `regional` \| `municipal` |
| `body` | required | the body that voted (`Eduskunta`, `Kunnanvaltuusto`, `Aluehallitus`) |
| `jurisdiction` | | municipality or region; empty for a national parliament |
| `date` | required | `YYYY-MM-DD` |
| `item_title` | required | the agenda item as the record titles it |
| `proposal_text` | | the proposal(s) voted on as the record states them; topic matching reads it, never background text |
| `yes_label`, `no_label` | both or neither | what a yes / no vote supported, in the record's words; empty = unknown, and `compare` then says *direction unknown* |
| `direction_evidence` | | the record's own sentence fixing yes and no, verbatim |
| `topics` | | comma-separated taxonomy slugs, when the adapter classifies decisions itself; overrides keyword matching for that row |
| `source_url` | required | the primary record a reader opens |
| `suspect` | | `1` when the adapter's own checks flagged the record (counts that do not add up); default `0` |

`group_votes` — one row per decision and party group:

| column | | meaning |
|---|---|---|
| `decision_id` | required | `decisions.decision_id` |
| `party` | required | the party code in `config/parties.yaml` (the adapter maps its source's group codes) |
| `yes`, `no`, `abstain` | required | the group's members voting each way; raw counts, never a position |
| `absent` | | members absent; empty when the record lists no absentees |

`decisions` checks arenas, dates, yes/no pairing, topic slugs, orphan rows and party codes not in
`config/parties.yaml`. An adapter may keep its own ids and evidence richer than this; only these
columns are read.

## Analytical honesty

- **Programme text never implies a vote direction.** That a party wrote about nature protection
  says nothing about which side of a given luonnonsuojelulaki vote it took, or should have taken.
  `compare` sets the two side by side by topic only.
- **A yes is not "in favour".** What yes and no meant is fixed per vote by the voting order
  (äänestysjärjestys); the output always prints the record's own labels next to the raw counts.
  Absent is absent, not opposed. A vote without a stated order is *direction unknown*, not merely
  uncertain.
- **For/against only from the judged ledger**, with both texts verbatim and validated. Never from
  party line, never from the passage alone, never inferred by code.
- **Topic tags are relevance.** They are keyword matches, auditable per section and per vote
  (`terms`, `matched on`), and the unmapped share is reported with the coverage.
- **Dates matter.** A 2026 programme does not bind a 2019 vote; `--since`/`--until` narrow the
  votes, and every passage and vote carries its year or date.
- **Every claim carries its source**: document URL with physical page (PDF) or heading (HTML);
  `source_url` for votes. Failed fetches, duplicates and skipped Pohtiva rows
  are counted and listed, never silently dropped.

## Layout

```
puolueohjelmat/  config.py (paths, parties, sources), http.py (cached fetcher), extract_pdf.py,
                 extract_html.py, sections.py, harvest.py (Pohtiva, puoluerekisteri), ingest.py
                 (store, duplicates), db.py (schema), topics.py, decisions.py (decisions input),
                 ledger.py, compare.py, cli.py
config/          parties.yaml, sources.yaml, topics.yaml, assessments.yaml
taxonomy/        topics.json, the topic taxonomy (policy areas and topics)
data/            raw cache + SQLite (gitignored; see DATA.md)
tests/           offline (conftest.py blocks the network; every test uses its own temporary
                 database): extraction, harvesters,
                 fetcher, ingest, topics, decisions, compare, ledger, CLI;
                 fixtures/decisions/ is a synthetic decisions input
LICENSE          AGPL-3.0-or-later, for the code and taxonomy/
LICENSE-DATA     CC BY 4.0, for derived data, config/ and test fixtures
DATA.md          terms for source documents and derived data
CONTRIBUTING.md  how to set up, test and propose changes
```

## Contributing

Issues and pull requests are welcome: corrections to `config/sources.yaml` (a moved URL, a new
programme), topic-rule fixes in `config/topics.yaml`, extraction fixes for a document that splits
badly, and adapters' feedback on the decisions input schema. Read `CONTRIBUTING.md` first; the
rules in "Analytical honesty" bind every change.

## Licence

- Code and the topic taxonomy (`taxonomy/`): [GNU Affero General Public License v3.0 or
  later](LICENSE).
- Data this project produces or ships (the section index, topic tags, coverage figures,
  duplicate links, `compare` output, and the committed `config/` and `tests/fixtures/` files):
  [CC BY 4.0](LICENSE-DATA), attribution as in `DATA.md`.
- Source documents: their publishers' terms; not included (`DATA.md`).
