#!/usr/bin/env python3
"""Freeze plan.json for the medicaid-sdud build.

Profiles the two pinned State Drug Utilization Data CSVs with the audited
strict parse (read_csv all_varchar=true, header=true, delim=',', quote='"',
escape='"', strict_mode=true) and freezes every control the build re-asserts.
Also extracts the quoted-comma regression fixture: physical line 61,144 of the
2025 file, which DuckDB CSV auto-detection mis-sniffed (the audit's finding);
strict explicit parsing must handle it forever.

Usage: python tools/freeze_plan.py --raw DIR [...]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent

HEADER = ["Utilization Type", "State", "NDC", "Labeler Code", "Product Code", "Package Size",
          "Year", "Quarter", "Suppression Used", "Product Name", "Units Reimbursed",
          "Number of Prescriptions", "Total Amount Reimbursed", "Medicaid Amount Reimbursed",
          "Non Medicaid Amount Reimbursed"]

FILES = [
    {"table": "sdud_2025", "data_year": "2025",
     "dataset_uuid": "158a1baa-5506-400a-8ec3-97756f0b0536",
     "title": "State Drug Utilization Data 2025",
     "url": "https://download.medicaid.gov/data/sdud2025_updated11242026.csv",
     "edition": "2025 file as restated 2026-11-24 (sdud2025_updated11242026.csv)",
     "catalog_modified": "2026-11-24T16:28:32Z"},
    {"table": "sdud_2026", "data_year": "2026",
     "dataset_uuid": "2957a7f9-9a15-453e-9afd-3bbdcbac8fd3",
     "title": "State Drug Utilization Data 2026",
     "url": "https://download.medicaid.gov/data/sdud2026_updated11242026.csv",
     "edition": "2026 file as published/restated 2026-11-24 (sdud2026_updated11242026.csv; "
                "partial year)",
     "catalog_modified": "2026-11-24T18:57:05Z"},
]

LICENSE = "https://www.usa.gov/publicdomain/label/1.0/"
NATIONAL_FAQ = "https://www.medicaid.gov/faq/2020-04-09/91811"
CATALOG = "https://data.medicaid.gov/data.json"
FIXTURE_LINE = 61_144  # physical line number in the 2025 file, header = line 1


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def strict_scan(path: Path) -> str:
    return (f"read_csv({str(path)!r}, all_varchar=true, header=true, delim=',', "
            f"quote='\"', escape='\"', strict_mode=true)")


def extract_fixture(path: Path, out: Path) -> dict:
    """Extract header + physical line FIXTURE_LINE of the 2025 file as a fixture."""
    header_line = target = None
    with open(path, "rb") as fh:
        for i, line in enumerate(fh, start=1):
            if i == 1:
                header_line = line
            elif i == FIXTURE_LINE:
                target = line
                break
    assert header_line is not None and target is not None
    text = target.decode("utf-8")
    assert '"' in text, "fixture line no longer carries a quoted field"
    fields = next(csv.reader(io.StringIO(text)))
    assert len(fields) == len(HEADER), f"fixture parses to {len(fields)} fields"
    quoted_comma_fields = [f for f in fields if "," in f]
    assert quoted_comma_fields, "fixture line no longer carries a quoted comma"
    out.write_bytes(header_line + target)
    return {"file": out.name, "physical_line": FIXTURE_LINE,
            "sha256": sha256_file(out), "fields": fields,
            "quoted_comma_fields": quoted_comma_fields}


def profile(con: duckdb.DuckDBPyConnection, path: Path) -> dict:
    scan = strict_scan(path)
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {scan}").fetchall()]
    assert cols == HEADER, f"header drift: {cols}"
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE util AS
        SELECT NDC AS ndc, "State" AS st, "Utilization Type" AS util_type,
               "Year" AS yr, "Quarter"::int AS q, "Suppression Used"::boolean AS supp,
               "Number of Prescriptions" AS rx_raw, "Total Amount Reimbursed" AS total_raw,
               "Medicaid Amount Reimbursed" AS med_raw,
               "Non Medicaid Amount Reimbursed" AS nonmed_raw,
               "Units Reimbursed" AS units_raw,
               "Labeler Code" || "Product Code" || "Package Size" AS built
        FROM {scan}""")

    def blank(col: str) -> str:
        return f"({col} IS NULL OR trim({col}) = '')"

    by_type = [dict(zip(["util_type", "n", "states", "ndcs", "suppressed", "suppressed_values",
                         "ndc_mismatch", "invalid"], r)) for r in con.execute(f"""
        SELECT util_type, count(*), count(DISTINCT st), count(DISTINCT ndc), countif(supp),
               countif(supp AND (NOT {blank('rx_raw')} OR NOT {blank('total_raw')})),
               countif(ndc <> built),
               countif(NOT regexp_full_match(ndc, '[0-9]{{11}}'))
        FROM util GROUP BY 1 ORDER BY 1""").fetchall()]
    by_quarter = [dict(zip(["quarter", "n", "suppressed", "visible"], r)) for r in con.execute(
        "SELECT q, count(*), countif(supp), countif(NOT supp) FROM util "
        "GROUP BY 1 ORDER BY 1").fetchall()]
    state_codes = con.execute(
        "SELECT string_agg(DISTINCT st, ',' ORDER BY st) FROM util").fetchone()[0]
    dup = con.execute("SELECT count(*) FROM (SELECT st, util_type, yr, q, ndc FROM util "
                      "GROUP BY ALL HAVING count(*) > 1)").fetchone()[0]
    years = [r[0] for r in con.execute("SELECT DISTINCT yr FROM util ORDER BY 1").fetchall()]
    supp_domain = [str(r[0]) for r in con.execute(
        'SELECT DISTINCT "Suppression Used" FROM ' + scan + " ORDER BY 1").fetchall()]
    util_domain = [r[0] for r in con.execute(
        "SELECT DISTINCT util_type FROM util ORDER BY 1").fetchall()]
    # numeric conformance of the non-blank value columns
    conform = dict(zip(
        ["rx_nonconforming", "units_nonconforming", "total_nonconforming",
         "med_nonconforming", "nonmed_nonconforming", "units_max_scale"],
        con.execute(rf"""
        SELECT countif(NOT {blank('rx_raw')} AND NOT regexp_full_match(trim(rx_raw), '[0-9]+')),
               countif(NOT {blank('units_raw')}
                       AND NOT regexp_full_match(trim(units_raw), '[0-9]+(\.[0-9]+)?')),
               countif(NOT {blank('total_raw')}
                       AND NOT regexp_full_match(trim(total_raw), '[0-9]+(\.[0-9]{{1,2}})?')),
               countif(NOT {blank('med_raw')}
                       AND NOT regexp_full_match(trim(med_raw), '[0-9]+(\.[0-9]{{1,2}})?')),
               countif(NOT {blank('nonmed_raw')}
                       AND NOT regexp_full_match(trim(nonmed_raw), '[0-9]+(\.[0-9]{{1,2}})?')),
               coalesce(max(CASE WHEN {blank('units_raw')} OR position('.' IN units_raw) = 0
                            THEN 0 ELSE length(trim(units_raw)) - position('.' IN trim(units_raw))
                            END), 0)
        FROM util""").fetchone()))
    units_max_int_digits = con.execute(f"""
        SELECT coalesce(max(CASE WHEN {blank('units_raw')} THEN 0
               WHEN position('.' IN trim(units_raw)) = 0 THEN length(trim(units_raw))
               ELSE position('.' IN trim(units_raw)) - 1 END), 0) FROM util""").fetchone()[0]
    blanks = dict(zip(["rx_blank", "units_blank", "total_blank", "med_blank", "nonmed_blank"],
                      con.execute(f"""
        SELECT countif({blank('rx_raw')}), countif({blank('units_raw')}),
               countif({blank('total_raw')}), countif({blank('med_raw')}),
               countif({blank('nonmed_raw')}) FROM util""").fetchone()))
    supp_semantics = dict(zip(
        ["suppressed_rows", "suppressed_with_rx_or_total", "suppressed_with_units",
         "visible_with_blank_rx", "visible_with_blank_total"],
        con.execute(f"""
        SELECT countif(supp),
               countif(supp AND (NOT {blank('rx_raw')} OR NOT {blank('total_raw')})),
               countif(supp AND NOT {blank('units_raw')}),
               countif(NOT supp AND {blank('rx_raw')}),
               countif(NOT supp AND {blank('total_raw')}) FROM util""").fetchone()))
    national = dict(zip(["national_rows", "national_suppressed"], con.execute(
        "SELECT countif(st = 'XX'), countif(st = 'XX' AND supp) FROM util").fetchone()))
    n = con.execute("SELECT count(*) FROM util").fetchone()[0]
    return {
        "rows": n, "cols": len(cols), "header": HEADER,
        "controls": {
            "rows": n,
            "by_utilization_type": by_type,
            "by_quarter": by_quarter,
            "quarters_observed": [r["quarter"] for r in by_quarter],
            "state_codes": state_codes,
            "duplicate_keys": dup,
            "years_in_file": years,
            "suppression_domain": supp_domain,
            "utilization_type_domain": util_domain,
            **conform,
            "units_max_int_digits": units_max_int_digits,
            "blanks": blanks,
            "suppression_semantics": supp_semantics,
            **national,
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--catalog-extract", type=Path)
    ap.add_argument("--catalog-sha256")
    ap.add_argument("--catalog-retrieved")
    args = ap.parse_args()

    con = duckdb.connect()
    con.execute("SET memory_limit='4GB'; SET threads=2")
    files = []
    fixture = None
    for spec in FILES:
        path = args.raw / spec["url"].rsplit("/", 1)[1]
        meta = {}
        hdr = path.with_name(path.name + ".headers")
        if hdr.exists():
            for line in hdr.read_text().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    if k.lower() in ("last-modified", "etag"):
                        meta[k.lower().replace("-", "_")] = v.strip()
        retrieved = path.with_name(path.name + ".retrieved")
        item = dict(spec)
        item.update({
            "file": path.name, "bytes": path.stat().st_size, "sha256": sha256_file(path),
            "encoding": "utf-8", "license": LICENSE,
            "retrieved_utc": retrieved.read_text().strip() if retrieved.exists() else None,
            **meta,
            "grain": ["Utilization Type", "State", "Year", "Quarter", "NDC"],
        })
        print(f"profiling {path.name} ...", flush=True)
        item.update(profile(con, path))
        files.append(item)
        print(json.dumps(item["controls"], indent=1, default=str), flush=True)
        if spec["data_year"] == "2025":
            fixture = extract_fixture(
                path, REPO / "tests" / "fixtures" / "sdud2025_line61144.csv")
            print("fixture:", json.dumps(fixture, indent=1), flush=True)

    plan = {
        "frozen_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "catalog": {"url": CATALOG, "sha256": args.catalog_sha256,
                    "retrieved_utc": args.catalog_retrieved},
        "license": LICENSE,
        "national_total_faq": NATIONAL_FAQ,
        "landing": ["https://data.medicaid.gov/dataset/158a1baa-5506-400a-8ec3-97756f0b0536",
                    "https://data.medicaid.gov/dataset/2957a7f9-9a15-453e-9afd-3bbdcbac8fd3"],
        "publisher": "Centers for Medicare & Medicaid Services, data.medicaid.gov",
        "parse": "read_csv(all_varchar=true, header=true, delim=',', quote='\"', escape='\"', "
                 "strict_mode=true) + force_not_null on every source column (blanks load as '')",
        "restatements_note": "data.medicaid.gov restates PRIOR years: on 2026-11-24 the 2021-2026 "
                             "files were all re-issued (sdudYYYY_updated11242026.csv) and the 2020 "
                             "file carries updatedJuly2026; check recent historical distributions "
                             "for revisions before assuming a later calendar year supersedes.",
        "regression_fixture": fixture,
        "files": files,
        "total_rows": sum(f["rows"] for f in files),
    }
    if args.catalog_extract and args.catalog_extract.exists():
        plan["catalog_entries"] = json.loads(args.catalog_extract.read_text(encoding="utf-8"))
    out = REPO / "plan.json"
    out.write_text(json.dumps(plan, indent=1, default=str) + "\n", encoding="utf-8")
    print(f"frozen -> {out} (total_rows={plan['total_rows']:,})")


if __name__ == "__main__":
    main()
