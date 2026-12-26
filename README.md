# medicaid-sdud-database

Builds `Nason/medicaid-sdud-database` on Hugging Face: the official Medicaid
State Drug Utilization Data (SDUD) files for 2025 (full year, restated
2026-11-24) and 2026 (partial year) as one DuckDB database.

* Source: [data.medicaid.gov](https://data.medicaid.gov) SDUD per-year
  datasets (public domain,
  [US public domain label](https://www.usa.gov/publicdomain/label/1.0/)).
  National-total convention (`State = 'XX'`):
  <https://www.medicaid.gov/faq/2020-04-09/91811>.
* Grain: year x quarter x state-or-national code x utilization type x NDC
  (verified unique). FFSU and MCOU stay distinct; XX national aggregates are
  split from states in the views; suppressed values are never inferred by
  subtraction.
* Parsing: strict quoted CSV (`all_varchar=true, header=true, delim=',',
  quote='"', escape='"', strict_mode=true`, `force_not_null`), cross-checked
  cell-for-cell against an independent python `csv` read. DuckDB
  auto-detection mis-sniffed the quoted comma at physical line 61,144 of the
  2025 file (codex-audit-20261226 finding); `tests/fixtures/` freezes that
  line as a regression fixture.
* data.medicaid.gov RESTATES prior years (2021-2026 all re-issued
  2026-11-24): check recent historical distributions for revisions before
  assuming a later calendar year supersedes.
* The gzipped raw sources exceed GitHub's file-size limits, so they are NOT
  committed here; they are published under `sources/` in the Hugging Face
  release repo, and `locks/source-lock.json` + `plan.json` pin their exact
  identities (URL, SHA-256, bytes).

## Reproduce

```sh
uv sync
# raw files: locks/source-lock.json (URLs + SHA-256); or the HF repo's sources/*.csv.gz
.venv/bin/python tools/freeze_plan.py --raw RAWDIR     # re-freeze (only for a new edition)
.venv/bin/python build_database.py --workdir build --raw RAWDIR
SDUD_DB=build/medicaid-sdud.duckdb .venv/bin/pytest -q
```

`plan.json` freezes every control the build re-asserts (the 2025 file controls
replicate the codex-audit-20261226 pilot exactly). `examples/` holds the
NADAC x SDUD benchmark-coverage example shared with
[medicaid-nadac-database](https://github.com/ian-nason/medicaid-nadac-database),
including its frozen expected results and published exclusions.
