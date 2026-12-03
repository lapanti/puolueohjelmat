# CLAUDE.md

Guidance for agents working in this repo. `README.md` has the pipeline, the sources, the schema
and the decisions input; this file is the short entry point plus the rules that are easy to get
wrong.

## What this repo is

Finnish party programmes (yleis-, tavoite-, vaali- and erityisohjelmat, vaihtoehtobudjetit,
government programmes) fetched into a local SQLite database, split into sections by each
document's own headings, tagged with this project's topic taxonomy (`taxonomy/topics.json`: policy areas by ministry sector, topics within them),
and set next to how the parties' groups voted, read from a user-supplied **decisions input** in
a documented generic schema (`puolueohjelmat/decisions.py`, README "Decisions input"). Adapters
that produce a decisions input from a particular parliament's or council's record live outside
this repo; never add one here.

Deterministic code only: no language model anywhere in the pipeline. Python package + click CLI
(`.venv/bin/puolueohjelmat`), stdlib `sqlite3` with FTS5, `pdftohtml` (poppler) for PDFs.
Licensed AGPL-3.0; data terms in `DATA.md`.

## Analytical honesty — the rules that bind every output

- **Programme text never implies a vote direction.** A party writing about a topic says nothing
  about which side of a given vote it took. Never state or suggest "party X voted against its own
  programme" from topic overlap.
- **A raw yes is not "in favour".** What yes and no meant is fixed per vote by the voting order
  in the record (`yes_label`, `no_label`, `direction_evidence`). Absent is absent, not opposed.
- **For/against exists only in the ledger.** `config/assessments.yaml` is the one place a vote is
  placed for or against a programme passage: a human judgement, with the passage verbatim and a
  verbatim quote of the decision's own text, both validated. Every other topic-matched vote is
  *related, direction unassessed* (or *direction unknown* when the record gives no meaning for
  yes and no). Never write a ledger row from party line, from the passage alone, or as an
  agent's guess presented as a judgement.
- **Topic tags are relevance, not stance.** Keyword rules in `config/topics.yaml`, auditable per
  section (`show <id>` prints the matched terms). Report coverage with the unmapped share.
- **Every claim carries its source**: document URL and page (PDFs: physical page index) for
  programme text; `source_url` for votes. HTML documents have no pages; say so rather than
  inventing one.
- **Separate confident from unknown.** Failed fetches, duplicates, documents without a text
  layer and votes without a direction are counted and listed, never silently dropped.

## Content delivery

Fact-first, technical-concise register: lead with the fact, concrete over abstract (paths,
commands, numbers), short. Code and docs in English.

## Git & delivery conventions

- **Feature branch** from up-to-date `main`: `git checkout -b type/{short-kebab-description}`.
- **Conventional micro-commits**, `type(scope): description`, lowercase; push after each commit.
- **Draft PR**; the human author reviews and marks it ready.
- Never commit `data/`: source documents are their publishers' property (`DATA.md`), and the
  database is rebuildable.
- Keep the repo self-contained: no paths outside it, no references to other projects.

## Where to go

- **Rebuild the corpus** → `puolueohjelmat ingest` (config + puoluerekisteri + Pohtiva; cached in
  `data/raw/`, `--offline` to rebuild without network, `--only`, `--party`). Then `docs` for counts
  per party, `docs --failed` and `log --status http_500` for what did not come in.
- **Add a document** (e.g. a 2027 vaaliohjelma) → one line in `config/sources.yaml`, then
  `ingest --only config --party <CODE>`.
- **Search** → `puolueohjelmat search "ilmasto metsä" [--party VIHR] [--kind vaaliohjelma]`;
  `show <section_id>` for the full section with its topics.
- **Topics** → `topics --validate`, `topics` (coverage), `topics --unmapped [--party]`.
- **Decisions input** → `puolueohjelmat decisions --decisions <path>` validates it;
  `--import-csv <folder>` builds the SQLite file from CSVs. Synthetic example:
  `tests/fixtures/decisions/`.
- **Compare** → `puolueohjelmat compare --topic luonnonsuojelu-ja-monimuotoisuus [--party VIHR] [--since 2023-04-01]
  [--decisions <path>] [--json]`. Read `_meta.caller_must` before any conclusion.
- **Judge a vote against a passage** → add a row to `config/assessments.yaml` (format in
  `puolueohjelmat/ledger.py`), run `assessments`.
