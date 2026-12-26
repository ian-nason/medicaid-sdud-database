#!/usr/bin/env python3
"""Build the medicaid-sdud DuckDB database.

Scope (frozen in ``plan.json``):

* ``sdud_2025`` / ``sdud_2026`` - the official State Drug Utilization Data
  (SDUD) files published per calendar year on data.medicaid.gov, one exact-copy
  table per source vintage. Grain: year x quarter x state-or-national code x
  utilization type x NDC (verified unique; zero duplicates). Every source
  column is an exact VARCHAR copy under its source name (blanks load as '',
  never NULL; codes keep leading zeros), plus row provenance
  ``source_edition`` / ``source_dataset_id`` and derived typed columns:

  - ``year_num`` (SMALLINT) / ``quarter_num`` (TINYINT)
  - ``suppressed`` (BOOLEAN, from the verbatim ``Suppression Used``)
  - ``is_national`` (BOOLEAN: ``State = 'XX'``, the agency's national-total
    convention - the XX row is NOT the sum of the published state rows,
    because it includes amounts suppressed at state level)
  - ``units_reimbursed_qty`` (DECIMAL, scale frozen from the data; NULL blank)
  - ``prescriptions`` (BIGINT, NULL when blank)
  - ``total_reimbursed`` / ``medicaid_reimbursed`` / ``non_medicaid_reimbursed``
    (DECIMAL(19,2), NULL when blank)

  Fee-for-service (FFSU) and managed-care (MCOU) rows are distinct utilization
  types and are never merged or summed by this build. Suppressed rows keep
  blank prescriptions and total reimbursement; NEVER infer suppressed values
  by subtraction (XX minus visible states leaks suppressed cells).

* ``sources`` - one row per pinned official file (URL, SHA-256, bytes, HTTP
  Last-Modified/ETag, retrieval instant, catalog identity, public-domain
  license URL, national-total convention FAQ).

* views: ``sdud`` (both vintages), ``sdud_states`` (state rows only, XX split
  out), ``sdud_national`` (the XX national aggregates only).

Parsing is the audited strict quoted-CSV read (all_varchar, header, delim=',',
quote='"', escape='"', strict_mode=true) plus force_not_null: DuckDB CSV
auto-detection mis-sniffed the quoted comma at physical line 61,144 of the
2025 file (audit finding; the line is a frozen regression fixture under
``tests/fixtures/``). A second independent reader (python csv) must agree
cell-for-cell (order-free streaming row-digest multiset equality) and the
build fails on unexpected widths, skipped rows or unexpected flag values.

Usage: python build_database.py --workdir WORK [--raw DIR] [--skip-gzip]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import shutil
from pathlib import Path

import duckdb
from datapond_build import (Checker, build_columns_table, connect,
                            ensure_metadata, export_dictionary)
from datapond_build.publish import detect_build_provenance

REPO = Path(__file__).resolve().parent
PLAN_PATH = REPO / "plan.json"
DB_NAME = "medicaid-sdud.duckdb"
DEFAULT_RAW = Path("/mnt/c/Users/ignna/datapond-host-scratch/run-20261226b-fable/medicaid/raw")

JOIN_HINTS = {
    "NDC": "11-digit National Drug Code (TEXT, leading zeros kept); equals Labeler Code || "
           "Product Code || Package Size (verified, zero mismatches); joins medicaid-nadac NDC",
    "State": "two-letter state/territory code, plus XX = the agency's national total "
             "(https://www.medicaid.gov/faq/2020-04-09/91811); XX is split out in the views",
    "Utilization Type": "FFSU (fee-for-service) vs MCOU (managed care) - distinct populations, "
                        "never merged or summed",
    "Suppression Used": "verbatim true/false; typed copy: suppressed. Suppressed rows carry "
                        "blank prescriptions and total reimbursement; never infer them by "
                        "subtraction",
    "quarter_num": "derived TINYINT copy of 'Quarter'; grain column",
    "year_num": "derived SMALLINT copy of 'Year'; grain column",
    "is_national": "TRUE when State = 'XX' (national aggregate row)",
    "prescriptions": "derived BIGINT copy of 'Number of Prescriptions' (NULL when blank)",
    "source_edition": "edition label; joins sources.edition",
    "source_dataset_id": "data.medicaid.gov dataset identifier; joins sources.dataset_uuid",
}

TABLE_DESC = (
    "State Drug Utilization Data for calendar year {year} ({edition}), exact VARCHAR copy of "
    "the official data.medicaid.gov CSV. One row per year x quarter x state-or-national code x "
    "utilization type (FFSU fee-for-service / MCOU managed care) x NDC: units reimbursed, "
    "prescription counts and total/Medicaid/non-Medicaid reimbursement for covered outpatient "
    "drugs reported under the Medicaid Drug Rebate Program. State = 'XX' rows are the agency's "
    "NATIONAL totals (which include state-suppressed amounts) and are split out in the views. "
    "{supp:,} rows are suppressed (Suppression Used = true, blank prescriptions and total "
    "reimbursement - small-cell privacy suppression, never zero); never infer suppressed "
    "values by subtraction. Quarters observed: {quarters}."
)

SOURCES_DESC = ("One row per pinned official SDUD source file: data.medicaid.gov dataset "
                "identity, download URL, SHA-256, bytes, HTTP Last-Modified/ETag, retrieval "
                "instant, catalog modified date, public-domain license URL, the national-total "
                "convention FAQ, row count, declared grain and observed quarters.")


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def quote(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def row_digest_multiset(rows_iter) -> str:
    digests = []
    for row in rows_iter:
        h = hashlib.sha256()
        for c in row:
            h.update(c.encode("utf-8"))
            h.update(b"\x1f")
        digests.append(h.digest())
    digests.sort()
    top = hashlib.sha256()
    for d in digests:
        top.update(d)
    return top.hexdigest()


def duckdb_rows(con, table: str, header: list[str], chunk: int = 200_000):
    cur = con.execute(f"SELECT {', '.join(quote(c) for c in header)} FROM {quote(table)}")
    while True:
        rows = cur.fetchmany(chunk)
        if not rows:
            break
        for r in rows:
            if any(c is None for c in r):
                raise SystemExit(f"{table}: NULL cell from DuckDB CSV load")
            yield r


def python_rows(path: Path, header: list[str]):
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        file_header = next(rd)
        if file_header != header:
            raise SystemExit(f"{path.name}: header drift vs frozen plan")
        n = 0
        for row in rd:
            if len(row) != len(header):
                raise SystemExit(f"{path.name}: ragged row at data row {n + 1} "
                                 f"(unexpected width {len(row)})")
            n += 1
            yield row


def ingest(con, item: dict, raw: Path, log) -> dict:
    table, header = item["table"], item["header"]
    c = item["controls"]
    path = raw / item["file"]
    size, digest = path.stat().st_size, sha256_file(path)
    if size != item["bytes"] or digest != item["sha256"]:
        raise SystemExit(f"{table}: source identity mismatch bytes={size} sha256={digest}")

    cols = ", ".join(repr(x) for x in header)
    scan = (f"read_csv({str(path)!r}, all_varchar=true, header=true, delim=',', "
            f"quote='\"', escape='\"', strict_mode=true, force_not_null=[{cols}])")
    got_cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {scan}").fetchall()]
    if got_cols != header:
        raise SystemExit(f"{table}: parsed header {got_cols} != frozen plan")
    con.execute(f"DROP TABLE IF EXISTS {quote(table)}")
    con.execute(
        f"CREATE TABLE {quote(table)} AS SELECT *, "
        f"{item['edition']!r} AS source_edition, {item['dataset_uuid']!r} AS source_dataset_id "
        f"FROM {scan}")

    n = con.execute(f"SELECT count(*) FROM {quote(table)}").fetchone()[0]
    if n != item["rows"]:
        raise SystemExit(f"{table}: rows {n} != plan {item['rows']} (skipped rows?)")

    # unexpected flag values fail the build before anything else is derived
    supp_vals = [r[0] for r in con.execute(
        f'SELECT DISTINCT "Suppression Used" FROM {quote(table)} ORDER BY 1').fetchall()]
    if supp_vals != sorted(c["suppression_domain"]):
        raise SystemExit(f"{table}: unexpected Suppression Used values {supp_vals}")
    ut_vals = [r[0] for r in con.execute(
        f'SELECT DISTINCT "Utilization Type" FROM {quote(table)} ORDER BY 1').fetchall()]
    if ut_vals != sorted(c["utilization_type_domain"]):
        raise SystemExit(f"{table}: unexpected Utilization Type values {ut_vals}")

    # cross-reader cell equality (order-free, streamed)
    py_count = 0

    def py_iter():
        nonlocal py_count
        for r in python_rows(path, header):
            py_count += 1
            yield r

    py_digest = row_digest_multiset(py_iter())
    if py_count != item["rows"]:
        raise SystemExit(f"{table}: python reader rows {py_count} != plan {item['rows']}")
    db_digest = row_digest_multiset(duckdb_rows(con, table, header))
    if db_digest != py_digest:
        raise SystemExit(f"{table}: cross-reader multiset mismatch")

    # derived typed columns (verbatim columns stay untouched)
    units_scale = max(f2["controls"]["units_max_scale"]
                      for f2 in json.loads(PLAN_PATH.read_text())["files"])
    units_prec = min(38, 18 + units_scale)
    con.execute(f"""
        ALTER TABLE {quote(table)} ADD COLUMN year_num SMALLINT;
        ALTER TABLE {quote(table)} ADD COLUMN quarter_num TINYINT;
        ALTER TABLE {quote(table)} ADD COLUMN suppressed BOOLEAN;
        ALTER TABLE {quote(table)} ADD COLUMN is_national BOOLEAN;
        ALTER TABLE {quote(table)} ADD COLUMN units_reimbursed_qty DECIMAL({units_prec},{units_scale});
        ALTER TABLE {quote(table)} ADD COLUMN prescriptions BIGINT;
        ALTER TABLE {quote(table)} ADD COLUMN total_reimbursed DECIMAL(19,2);
        ALTER TABLE {quote(table)} ADD COLUMN medicaid_reimbursed DECIMAL(19,2);
        ALTER TABLE {quote(table)} ADD COLUMN non_medicaid_reimbursed DECIMAL(19,2);
    """)
    con.execute(f"""
        UPDATE {quote(table)} SET
          year_num = CAST("Year" AS SMALLINT),
          quarter_num = CAST("Quarter" AS TINYINT),
          suppressed = CAST("Suppression Used" AS BOOLEAN),
          is_national = ("State" = 'XX'),
          units_reimbursed_qty = CASE WHEN trim("Units Reimbursed") = '' THEN NULL
            ELSE CAST("Units Reimbursed" AS DECIMAL({units_prec},{units_scale})) END,
          prescriptions = CASE WHEN trim("Number of Prescriptions") = '' THEN NULL
            ELSE CAST("Number of Prescriptions" AS BIGINT) END,
          total_reimbursed = CASE WHEN trim("Total Amount Reimbursed") = '' THEN NULL
            ELSE CAST("Total Amount Reimbursed" AS DECIMAL(19,2)) END,
          medicaid_reimbursed = CASE WHEN trim("Medicaid Amount Reimbursed") = '' THEN NULL
            ELSE CAST("Medicaid Amount Reimbursed" AS DECIMAL(19,2)) END,
          non_medicaid_reimbursed = CASE WHEN trim("Non Medicaid Amount Reimbursed") = '' THEN NULL
            ELSE CAST("Non Medicaid Amount Reimbursed" AS DECIMAL(19,2)) END
    """)

    ck = Checker(f"{table} frozen controls")
    t = quote(table)
    ck.query(con, f"rows = {c['rows']:,}", f"SELECT count(*) FROM {t}",
             lambda v: v == c["rows"])
    ck.query(con, "derived grain/flag columns never NULL",
             f"SELECT countif(year_num IS NULL OR quarter_num IS NULL OR suppressed IS NULL "
             f"OR is_national IS NULL) FROM {t}", lambda v: v == 0)
    ck.query(con, "zero duplicate utilization type x state x year x quarter x NDC keys",
             f"SELECT count(*) FROM (SELECT \"Utilization Type\", \"State\", year_num, "
             f"quarter_num, NDC FROM {t} GROUP BY ALL HAVING count(*) > 1)",
             lambda v: v == c["duplicate_keys"] == 0)
    ck.query(con, "zero NDC component mismatches (NDC = Labeler||Product||Package)",
             f"SELECT countif(NDC <> \"Labeler Code\" || \"Product Code\" || \"Package Size\") "
             f"FROM {t}", lambda v: v == 0)
    ck.query(con, "zero invalid 11-digit NDCs",
             f"SELECT countif(NOT regexp_full_match(NDC, '[0-9]{{11}}')) FROM {t}",
             lambda v: v == 0)
    for bt in c["by_utilization_type"]:
        ck.query(con, f"{bt['util_type']}: {bt['n']:,} rows / {bt['states']} codes / "
                      f"{bt['suppressed']:,} suppressed",
                 f"SELECT count(*) || '/' || count(DISTINCT \"State\") || '/' || "
                 f"countif(suppressed) FROM {t} WHERE \"Utilization Type\" = '{bt['util_type']}'",
                 lambda v, w=f"{bt['n']}/{bt['states']}/{bt['suppressed']}": v == w)
    ck.query(con, "suppressed rows all carry blank prescriptions AND blank total reimbursement",
             f"SELECT countif(suppressed AND (trim(\"Number of Prescriptions\") <> '' OR "
             f"trim(\"Total Amount Reimbursed\") <> '')) FROM {t}", lambda v: v == 0)
    ck.query(con, f"quarters observed = {c['quarters_observed']}",
             f"SELECT string_agg(DISTINCT quarter_num, ',' ORDER BY quarter_num) FROM {t}",
             lambda v: v == ",".join(str(q) for q in c["quarters_observed"]))
    for bq in c["by_quarter"]:
        ck.query(con, f"Q{bq['quarter']}: {bq['n']:,} rows ({bq['suppressed']:,} suppressed / "
                      f"{bq['visible']:,} visible)",
                 f"SELECT count(*) || '/' || countif(suppressed) || '/' || countif(NOT suppressed) "
                 f"FROM {t} WHERE quarter_num = {bq['quarter']}",
                 lambda v, w=f"{bq['n']}/{bq['suppressed']}/{bq['visible']}": v == w)
    ck.query(con, "state codes exactly as frozen",
             f"SELECT string_agg(DISTINCT \"State\", ',' ORDER BY \"State\") FROM {t}",
             lambda v: v == c["state_codes"])
    ck.query(con, f"single year {c['years_in_file']} in file",
             f"SELECT string_agg(DISTINCT \"Year\", ',') FROM {t}",
             lambda v: v == ",".join(c["years_in_file"]))
    ck.query(con, "typed value columns NULL exactly on blanks",
             f"SELECT countif((units_reimbursed_qty IS NULL) <> (trim(\"Units Reimbursed\") = '')) "
             f"+ countif((prescriptions IS NULL) <> (trim(\"Number of Prescriptions\") = '')) "
             f"+ countif((total_reimbursed IS NULL) <> (trim(\"Total Amount Reimbursed\") = '')) "
             f"+ countif((medicaid_reimbursed IS NULL) <> (trim(\"Medicaid Amount Reimbursed\") = '')) "
             f"+ countif((non_medicaid_reimbursed IS NULL) <> "
             f"(trim(\"Non Medicaid Amount Reimbursed\") = '')) FROM {t}", lambda v: v == 0)
    ck.query(con, "units text is exact in the frozen DECIMAL: typed value casts back equal",
             f"SELECT countif(try_cast(trim(\"Units Reimbursed\") AS "
             f"decimal({units_prec},{units_scale})) IS DISTINCT FROM units_reimbursed_qty) "
             f"FROM {t}", lambda v: v == 0)
    ck.report()
    ck.exit_if_failed()

    log(f"  {table}: {n:,} rows OK (quarters {c['quarters_observed']}; "
        f"{c['suppression_semantics']['suppressed_rows']:,} suppressed)")
    return {"table": table, "rows": n, "sha256": digest, "bytes": size,
            "grain": item["grain"], "checked_utc": utcnow()}


def gzip_source(item: dict, raw: Path, out_dir: Path) -> dict:
    src = raw / item["file"]
    dst = out_dir / f"{item['table']}.csv.gz"
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        gz = gzip.GzipFile(fileobj=fo, mode="wb", compresslevel=9, mtime=0)
        shutil.copyfileobj(fi, gz)
        gz.close()
    h = hashlib.sha256()
    with gzip.open(dst, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    if h.hexdigest() != item["sha256"]:
        raise SystemExit(f"{item['table']}: gzip roundtrip mismatch")
    return {"member": item["file"], "gz": dst.name, "gz_bytes": dst.stat().st_size,
            "gz_sha256": sha256_file(dst), "member_sha256": item["sha256"]}


def build_sources_table(con, plan: dict) -> None:
    con.execute("DROP TABLE IF EXISTS sources")
    con.execute("""
        CREATE TABLE sources (
          table_name VARCHAR, title VARCHAR, edition VARCHAR, data_year VARCHAR,
          dataset_uuid VARCHAR, url VARCHAR, source_file VARCHAR, bytes BIGINT,
          sha256 VARCHAR, last_modified VARCHAR, etag VARCHAR, retrieved_utc VARCHAR,
          catalog_modified VARCHAR, license VARCHAR, national_total_faq VARCHAR,
          rows BIGINT, cols INTEGER, grain VARCHAR, quarters_observed VARCHAR,
          suppressed_rows BIGINT)""")
    for f in plan["files"]:
        c = f["controls"]
        con.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            f["table"], f["title"], f["edition"], f["data_year"], f["dataset_uuid"], f["url"],
            f["file"], f["bytes"], f["sha256"], f.get("last_modified"), f.get("etag"),
            f["retrieved_utc"], f["catalog_modified"], f["license"], plan["national_total_faq"],
            f["rows"], f["cols"], " + ".join(f["grain"]),
            ",".join(str(q) for q in c["quarters_observed"]),
            c["suppression_semantics"]["suppressed_rows"]])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True, type=Path)
    ap.add_argument("--raw", default=str(DEFAULT_RAW), type=Path)
    ap.add_argument("--skip-gzip", action="store_true")
    args = ap.parse_args()

    args.workdir.mkdir(parents=True, exist_ok=True)
    logf = open(args.workdir / "build.log", "a")

    def log(msg: str) -> None:
        line = f"{utcnow()} {msg}"
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    db_path = args.workdir / DB_NAME
    con = connect(db_path, fresh=True, memory_limit="4GB", threads=2,
                  temp_dir=args.workdir / "duckdb_tmp")
    log(f"build start: {len(plan['files'])} files -> {db_path}")

    receipts, gzips = [], []
    for item in plan["files"]:
        receipts.append(ingest(con, item, args.raw, log))
        if not args.skip_gzip:
            gzips.append(gzip_source(item, args.raw, REPO / "sources"))

    build_sources_table(con, plan)
    assert con.execute("SELECT count(*) FROM sources").fetchone()[0] == len(plan["files"])

    tables = [f["table"] for f in plan["files"]]
    union = "\nUNION ALL\n".join(f"SELECT * FROM {quote(t)}" for t in tables)
    con.execute(f"CREATE OR REPLACE VIEW sdud AS {union}")
    con.execute("CREATE OR REPLACE VIEW sdud_states AS SELECT * FROM sdud WHERE NOT is_national")
    con.execute("CREATE OR REPLACE VIEW sdud_national AS SELECT * FROM sdud WHERE is_national")
    views = ["sdud", "sdud_states", "sdud_national"]

    nv, ns, nn = con.execute(
        "SELECT (SELECT count(*) FROM sdud), (SELECT count(*) FROM sdud_states), "
        "(SELECT count(*) FROM sdud_national)").fetchone()
    if nv != plan["total_rows"] or ns + nn != nv:
        raise SystemExit(f"views: {nv} != {plan['total_rows']} or split {ns}+{nn} leaks rows")
    want_national = sum(f["controls"]["national_rows"] for f in plan["files"])
    if nn != want_national:
        raise SystemExit(f"sdud_national: {nn} != frozen {want_national}")

    descriptions = {"sources": SOURCES_DESC}
    for f in plan["files"]:
        c = f["controls"]
        descriptions[f["table"]] = TABLE_DESC.format(
            year=f["data_year"], edition=f["edition"],
            supp=c["suppression_semantics"]["suppressed_rows"],
            quarters="Q" + ", Q".join(str(q) for q in c["quarters_observed"]))
    ensure_metadata(con, descriptions=descriptions,
                    source_url=plan["landing"][0],
                    license="United States government work - public domain "
                            "(https://www.usa.gov/publicdomain/label/1.0/)",
                    replace=True)
    build_columns_table(con, join_hints=JOIN_HINTS, quiet=True)

    y26 = next(f for f in plan["files"] if f["data_year"] == "2026")
    export_dictionary(con, REPO / "DICTIONARY.md",
                      title="medicaid-sdud data dictionary",
                      intro=[
                          "Source: State Drug Utilization Data (SDUD), data.medicaid.gov (public "
                          "domain, https://www.usa.gov/publicdomain/label/1.0/), reported by "
                          "states under the Medicaid Drug Rebate Program.",
                          "Grain: year x quarter x state-or-national code x utilization type x "
                          "NDC (verified unique). FFSU (fee-for-service) and MCOU (managed care) "
                          "are distinct utilization types and are never merged or summed by this "
                          "build. State = 'XX' rows are the agency's NATIONAL totals "
                          "(" + plan["national_total_faq"] + "): they include state-suppressed "
                          "amounts, so XX is NOT the sum of the published state rows and "
                          "suppressed values must NEVER be inferred by subtraction. The views "
                          "split XX out: `sdud_states` / `sdud_national`.",
                          "Suppression: 'Suppression Used' = true marks small-cell privacy "
                          "suppression; every suppressed row carries blank prescriptions and "
                          "total reimbursement (verified: "
                          + ", ".join(f"{f['data_year']}: "
                                      f"{f['controls']['suppression_semantics']['suppressed_rows']:,}"
                                      for f in plan["files"]) + " suppressed rows). Blanks '' "
                          "are suppression or unreported cells, never zero.",
                          "All source columns are exact VARCHAR copies; derived typed columns "
                          "(year_num, quarter_num, suppressed, is_national, "
                          "units_reimbursed_qty, prescriptions, total_reimbursed, "
                          "medicaid_reimbursed, non_medicaid_reimbursed) are NULL exactly where "
                          "the source is blank. Parsing is the audited strict quoted-CSV read: "
                          "DuckDB auto-detection mis-sniffed a quoted comma at physical line "
                          "61,144 of the 2025 file; that line is a frozen regression fixture in "
                          "the build repo.",
                          "The 2025 file is the full year (Q1-Q4) as restated 2026-11-24. The "
                          f"2026 table is a PARTIAL year: quarters observed "
                          f"Q{', Q'.join(str(q) for q in y26['controls']['quarters_observed'])} "
                          "(" + y26["edition"] + "). data.medicaid.gov RESTATES prior years "
                          "(the 2021-2026 files were all re-issued 2026-11-24); check recent "
                          "historical distributions for revisions before assuming a later "
                          "calendar year supersedes. Reimbursement is what Medicaid paid "
                          "pharmacies/providers before rebates: SDUD contains no rebate data "
                          "and cannot establish net Medicaid spending.",
                      ])

    ck = Checker("medicaid-sdud build gates")
    ck.query(con, f"sources rows = {len(plan['files'])}",
             "SELECT count(*) FROM sources", lambda v: v == len(plan["files"]))
    ck.query(con, f"sdud view covers all {plan['total_rows']:,} source rows",
             "SELECT count(*) FROM sdud", lambda v: v == plan["total_rows"])
    ck.query(con, "state/national split is exact and leak-free",
             "SELECT (SELECT count(*) FROM sdud_states) + (SELECT count(*) FROM sdud_national) "
             "- (SELECT count(*) FROM sdud)", lambda v: v == 0)
    ck.query(con, "XX never appears in sdud_states",
             "SELECT countif(\"State\" = 'XX') FROM sdud_states", lambda v: v == 0)
    ck.report()
    ck.exit_if_failed()
    con.close()

    # provenance fields at the TOP level (datapond-build 0.1.9: the publish
    # gate requires receipt.git_commit == the committed tree being published);
    # the receipt is written to the scratch workdir, never into the repo, so
    # the publishing tree stays clean; publication copies it into evidence/.
    receipt = {
        **detect_build_provenance("python build_database.py"),
        "plan_frozen_utc": plan["frozen_utc"],
        "db": DB_NAME,
        "db_bytes": db_path.stat().st_size,
        "db_sha256": sha256_file(db_path),
        "tables": receipts,
        "views": views,
        "gzip_sources": gzips,
        "duckdb": duckdb.__version__,
    }
    (args.workdir / "build-receipt.json").write_text(json.dumps(receipt, indent=1) + "\n")
    log(f"DONE db={db_path} bytes={receipt['db_bytes']} sha256={receipt['db_sha256']}")


if __name__ == "__main__":
    main()
