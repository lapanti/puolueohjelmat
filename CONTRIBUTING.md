# Contributing

Thanks for helping. This project indexes Finnish party programmes and sets them next to recorded
votes; its value rests on every output being traceable and on never overstating what the data
shows. Changes are judged first by that.

## Set up

```bash
uv venv .venv && uv pip install -e '.[dev]'     # Python 3.11+
sudo apt install poppler-utils                   # pdftohtml, pdfinfo (macOS: brew install poppler)
```

## Before you open a pull request

```bash
.venv/bin/ruff check .
.venv/bin/pytest --cov=puolueohjelmat
```

Both must pass. Tests run offline: `tests/conftest.py` blocks every network request, and every
test passes its own temporary `--db` and `--decisions` rather than reading `data/`. Warnings are
errors. A bug fix comes with a test that fails without it.

## Rules

- **Analytical honesty** (README): programme text never implies a vote direction; for/against
  exists only in the judged ledger (`config/assessments.yaml`), as a human judgement with
  verbatim quotes; topic tags are relevance, not stance; every claim carries its source.
- **Deterministic code only.** No language model in the pipeline.
- **Never commit `data/`** or any source document, extracted text or database built from them.
  Short quotations in tests or docs are fine; whole documents are not (`DATA.md`).
- **No adapters for a particular parliament's or council's record.** They live outside this
  repository and produce the generic decisions input (README "Decisions input").
- **Self-contained.** No paths outside the repository, no references to other projects' files.
- English for code, comments and docs; Finnish for the programme vocabulary the code matches
  (`config/topics.yaml`) and for terms with no good English equivalent.

## Common changes

- **A new or moved document:** one line in `config/sources.yaml` (fields documented at the top
  of the file), then `puolueohjelmat ingest --only config --party <CODE>`; check
  `docs --failed` and the sections with `search`/`show`.
- **A topic rule:** edit the stems in `config/topics.yaml`, run `topics --validate`, `topics --map`,
  and compare coverage and `topics --unmapped` before and after. Say in the PR what changed.
- **A ledger row:** follow the format in `puolueohjelmat/ledger.py`; `assessments` must pass.
  Name who judged it; a row is a reasoned human judgement, never inferred from party line.

## Commits and pull requests

Conventional Commits (`fix(ingest): …`, `feat(topics): …`, `docs: …`), one concern per commit,
a branch per change (`type/short-description`). Describe in the PR what you checked and how.

By contributing you agree that your code is licensed under AGPL-3.0-or-later (`LICENSE`) and
your data files under CC BY 4.0 (`LICENSE-DATA`); changes to `taxonomy/` are AGPL-3.0-or-later
like the code.
