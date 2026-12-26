import csv
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

PLAN = json.loads((REPO / "plan.json").read_text(encoding="utf-8"))
FIXTURE = REPO / "tests" / "fixtures" / "sdud2025_line61144.csv"

# audit controls of 2026-12-26 (codex-audit-20261226/medicaid-pilot.json),
# re-asserted against the frozen plan: the 2025 source bytes are hash-identical
# to the audited file, so every audited count must replicate exactly.
AUDIT_2025_SHA256 = "967c142333655e00d53b061ca8728bddc0155305aeb10cc1077fe8e2fce6a88a"
AUDIT_2025_BYTES = 509_785_751
AUDIT_2025_BY_TYPE = {
    "FFSU": {"n": 2_507_652, "states": 52, "ndcs": 44_877, "suppressed": 1_342_060,
             "suppressed_values": 0, "ndc_mismatch": 0, "invalid": 0},
    "MCOU": {"n": 2_814_778, "states": 44, "ndcs": 48_336, "suppressed": 1_337_057,
             "suppressed_values": 0, "ndc_mismatch": 0, "invalid": 0},
}
AUDIT_2025_BY_QUARTER = {
    1: {"n": 1_334_081, "suppressed": 672_153, "visible": 661_928},
    2: {"n": 1_328_237, "suppressed": 667_932, "visible": 660_305},
    3: {"n": 1_330_017, "suppressed": 669_493, "visible": 660_524},
    4: {"n": 1_330_095, "suppressed": 669_539, "visible": 660_556},
}
AUDIT_2025_STATE_CODES = ("AK,AL,AR,AZ,CA,CO,CT,DC,DE,FL,GA,HI,IA,ID,IL,IN,KS,KY,LA,MA,MD,ME,"
                          "MI,MN,MO,MS,MT,NC,ND,NE,NH,NJ,NM,NV,NY,OH,OK,OR,PA,PR,RI,SC,SD,TN,"
                          "TX,UT,VA,VT,WA,WI,WV,WY,XX")
AUDIT_2025_SUPPRESSED_TOTAL = 2_679_117


def plan_file(year: str) -> dict:
    return next(f for f in PLAN["files"] if f["data_year"] == year)


def test_plan_integrity():
    files = PLAN["files"]
    assert [f["data_year"] for f in files] == ["2025", "2026"]
    assert PLAN["total_rows"] == sum(f["rows"] for f in files)
    for f in files:
        assert f["grain"] == ["Utilization Type", "State", "Year", "Quarter", "NDC"]
        assert f["license"] == "https://www.usa.gov/publicdomain/label/1.0/"
        assert len(f["header"]) == 15 == f["cols"]
        c = f["controls"]
        assert c["rows"] == f["rows"]
        assert c["duplicate_keys"] == 0
        assert c["years_in_file"] == [f["data_year"]]
        assert sorted(c["suppression_domain"]) == ["false", "true"]
        assert sorted(c["utilization_type_domain"]) == ["FFSU", "MCOU"]
        # value columns parse into the declared types exactly
        for k in ("rx_nonconforming", "units_nonconforming", "total_nonconforming",
                  "med_nonconforming", "nonmed_nonconforming"):
            assert c[k] == 0, k
        s = c["suppression_semantics"]
        assert s["suppressed_with_rx_or_total"] == 0  # blank rx AND blank total, always
        assert s["suppressed_rows"] == sum(t["suppressed"] for t in c["by_utilization_type"])


def test_2025_matches_audit_exactly():
    f = plan_file("2025")
    assert f["sha256"] == AUDIT_2025_SHA256
    assert f["bytes"] == AUDIT_2025_BYTES
    c = f["controls"]
    assert c["rows"] == 5_322_430
    assert c["quarters_observed"] == [1, 2, 3, 4]
    assert c["state_codes"] == AUDIT_2025_STATE_CODES
    assert "XX" in c["state_codes"] and "PR" in c["state_codes"] and "DC" in c["state_codes"]
    for t in c["by_utilization_type"]:
        assert {k: t[k] for k in AUDIT_2025_BY_TYPE[t["util_type"]]} == \
            AUDIT_2025_BY_TYPE[t["util_type"]]
    for q in c["by_quarter"]:
        assert {k: q[k] for k in ("n", "suppressed", "visible")} == \
            AUDIT_2025_BY_QUARTER[q["quarter"]]
    assert c["suppression_semantics"]["suppressed_rows"] == AUDIT_2025_SUPPRESSED_TOTAL


def test_2026_partial_year_is_labeled():
    f = plan_file("2026")
    assert "partial year" in f["edition"]
    c = f["controls"]
    assert c["quarters_observed"] == sorted(c["quarters_observed"])
    assert c["quarters_observed"] and set(c["quarters_observed"]) <= {1, 2, 3, 4}


def test_restatement_note_is_present():
    assert "restates" in PLAN["restatements_note"].lower() or \
        "restate" in PLAN["restatements_note"].lower()


def test_regression_fixture_line61144_strict_parse():
    """The quoted comma DuckDB auto-detection missed (audit finding).

    Physical line 61,144 of sdud2025_updated11242026.csv carries a quoted
    field containing a comma. The audited strict explicit parse and python's
    csv reader must both read it as 15 fields with the comma intact.
    """
    fx = PLAN["regression_fixture"]
    assert fx["physical_line"] == 61_144
    text = FIXTURE.read_text(encoding="utf-8")
    header, line = text.splitlines()[0], text.splitlines()[1]
    assert '"' in line
    # python csv
    rows = list(csv.reader(io.StringIO(text)))
    assert len(rows) == 2 and len(rows[1]) == 15
    assert rows[1] == fx["fields"]
    comma_fields = [f for f in rows[1] if "," in f]
    assert comma_fields == fx["quoted_comma_fields"] and comma_fields
    # duckdb strict explicit parse (the audited build parse)
    con = duckdb.connect()
    got = con.execute(
        f"SELECT * FROM read_csv({str(FIXTURE)!r}, all_varchar=true, header=true, "
        f"delim=',', quote='\"', escape='\"', strict_mode=true)").fetchall()
    assert len(got) == 1 and len(got[0]) == 15
    assert [("" if v is None else v) for v in got[0]] == fx["fields"]
    # a naive comma-split of the raw line (what a non-quote-aware reader does)
    # yields the WRONG width - this is why strict quoted parsing is load-bearing
    assert len(line.split(",")) != 15
    con.close()


def test_built_db_controls():
    db = os.environ.get("SDUD_DB")
    if not db or not Path(db).exists():
        pytest.skip("set SDUD_DB to the built medicaid-sdud.duckdb")
    con = duckdb.connect(db, read_only=True)
    for f in PLAN["files"]:
        t, c = f["table"], f["controls"]
        assert con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] == c["rows"]
        assert con.execute(
            f'SELECT count(*) FROM (SELECT "Utilization Type", "State", year_num, quarter_num, '
            f'NDC FROM "{t}" GROUP BY ALL HAVING count(*) > 1)').fetchone()[0] == 0
        assert con.execute(
            f'SELECT countif(suppressed AND (trim("Number of Prescriptions") <> \'\' OR '
            f'trim("Total Amount Reimbursed") <> \'\')) FROM "{t}"').fetchone()[0] == 0
    # national split: never infer suppressed values by subtraction - XX includes
    # state-suppressed amounts, so XX >= sum(visible states) strictly somewhere
    nat, st = con.execute("""
        SELECT (SELECT sum(prescriptions) FROM sdud_national
                WHERE year_num = 2025 AND NOT suppressed),
               (SELECT sum(prescriptions) FROM sdud_states
                WHERE year_num = 2025 AND NOT suppressed)""").fetchone()
    assert nat > st
    assert con.execute("SELECT countif(\"State\" = 'XX') FROM sdud_states").fetchone()[0] == 0
    assert con.execute("SELECT countif(\"State\" <> 'XX') FROM sdud_national").fetchone()[0] == 0
    con.close()
