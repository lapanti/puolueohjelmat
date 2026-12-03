# Data and licences

**Code** in this repository, and the topic taxonomy in `taxonomy/`, are licensed under the GNU
Affero General Public License v3.0 or later (`LICENSE`).

**Source documents** — party programmes, election programmes, alternative budgets and
government programmes, as published by the parties, by Valtioneuvosto, in the FSD Pohtiva archive
and in puoluerekisteri.fi — remain the property of their publishers. This repository does not
contain them: `ingest` downloads them into `data/raw/`, which is gitignored and must not be
committed or redistributed as part of this project.

**Derived data** produced by this project — the section index, topic tags, coverage figures,
duplicate links and `compare` output — and the **data files committed here** (`config/*.yaml`,
`tests/fixtures/`) are offered under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (`LICENSE-DATA`), with two
attributions:

1. this project (`puolueohjelmat`), and
2. the source of every document used: the publishing party or Valtioneuvosto, with the
   document's URL as stored in `documents.url`, and "FSD Pohtiva – Poliittisten ohjelmien
   tietovaranto" (www.fsd.tuni.fi/pohtiva) for documents with `source = 'pohtiva'`.

The section index holds the documents' text. Sharing a database built by `ingest` therefore
shares that text, which stays under its publisher's terms: CC BY 4.0 covers what this project
adds (structure, tags, links, figures), not the programme text itself. Quoting a passage of a
source document in derived output is quotation for the purposes of analysis; the document itself
stays under its publisher's terms.

**Decisions input** (`--decisions`) is supplied by the user. Its licence is that of its own
sources; this project neither ships nor redistributes it, apart from the synthetic test fixture
in `tests/fixtures/decisions/`, which describes no real vote.
