# medicaid-sdud data dictionary

Source: State Drug Utilization Data (SDUD), data.medicaid.gov (public domain, https://www.usa.gov/publicdomain/label/1.0/), reported by states under the Medicaid Drug Rebate Program.
Grain: year x quarter x state-or-national code x utilization type x NDC (verified unique). FFSU (fee-for-service) and MCOU (managed care) are distinct utilization types and are never merged or summed by this build. State = 'XX' rows are the agency's NATIONAL totals (https://www.medicaid.gov/faq/2020-04-09/91811): they include state-suppressed amounts, so XX is NOT the sum of the published state rows and suppressed values must NEVER be inferred by subtraction. The views split XX out: `sdud_states` / `sdud_national`.
Suppression: 'Suppression Used' = true marks small-cell privacy suppression; every suppressed row carries blank prescriptions and total reimbursement (verified: 2025: 2,679,117, 2026: 1,310,668 suppressed rows). Blanks '' are suppression or unreported cells, never zero.
All source columns are exact VARCHAR copies; derived typed columns (year_num, quarter_num, suppressed, is_national, units_reimbursed_qty, prescriptions, total_reimbursed, medicaid_reimbursed, non_medicaid_reimbursed) are NULL exactly where the source is blank. Parsing is the audited strict quoted-CSV read: DuckDB auto-detection mis-sniffed a quoted comma at physical line 61,144 of the 2025 file; that line is a frozen regression fixture in the build repo.
The 2025 file is the full year (Q1-Q4) as restated 2026-11-24. The 2026 table is a PARTIAL year: quarters observed Q1, Q2 (2026 file as published/restated 2026-11-24 (sdud2026_updated11242026.csv; partial year)). data.medicaid.gov RESTATES prior years (the 2021-2026 files were all re-issued 2026-11-24); check recent historical distributions for revisions before assuming a later calendar year supersedes. Reimbursement is what Medicaid paid pharmacies/providers before rebates: SDUD contains no rebate data and cannot establish net Medicaid spending.

## sdud_2025

State Drug Utilization Data for calendar year 2025 (2025 file as restated 2026-11-24 (sdud2025_updated11242026.csv)), exact VARCHAR copy of the official data.medicaid.gov CSV. One row per year x quarter x state-or-national code x utilization type (FFSU fee-for-service / MCOU managed care) x NDC: units reimbursed, prescription counts and total/Medicaid/non-Medicaid reimbursement for covered outpatient drugs reported under the Medicaid Drug Rebate Program. State = 'XX' rows are the agency's NATIONAL totals (which include state-suppressed amounts) and are split out in the views. 2,679,117 rows are suppressed (Suppression Used = true, blank prescriptions and total reimbursement - small-cell privacy suppression, never zero); never infer suppressed values by subtraction. Quarters observed: Q1, Q2, Q3, Q4.

Rows: 5,322,430

| Column | Type | Nulls | Example | Join |
|--------|------|-------|---------|------|
| Utilization Type | VARCHAR | 0.0% | FFSU | FFSU (fee-for-service) vs MCOU (managed care) - distinct populations, never merged or summed |
| State | VARCHAR | 0.0% | AK | two-letter state/territory code, plus XX = the agency's national total (https://www.medicaid.gov/faq/2020-04-09/91811); XX is split out in the views |
| NDC | VARCHAR | 0.0% | 00002000010 | 11-digit National Drug Code (TEXT, leading zeros kept); equals Labeler Code || Product Code || Package Size (verified, zero mismatches); joins medicaid-nadac NDC |
| Labeler Code | VARCHAR | 0.0% | 00002 |  |
| Product Code | VARCHAR | 0.0% | 0000 |  |
| Package Size | VARCHAR | 0.0% | 00 |  |
| Year | VARCHAR | 0.0% | 2025 |  |
| Quarter | VARCHAR | 0.0% | 1 |  |
| Suppression Used | VARCHAR | 0.0% | false | verbatim true/false; typed copy: suppressed. Suppressed rows carry blank prescriptions and total reimbursement; never infer them by subtraction |
| Product Name | VARCHAR | 0.0% |            |  |
| Units Reimbursed | VARCHAR | 0.0% |  |  |
| Number of Prescriptions | VARCHAR | 0.0% |  |  |
| Total Amount Reimbursed | VARCHAR | 0.0% |  |  |
| Medicaid Amount Reimbursed | VARCHAR | 0.0% |  |  |
| Non Medicaid Amount Reimbursed | VARCHAR | 0.0% |  |  |
| source_edition | VARCHAR | 0.0% | 2025 file as restated 2026-11-24 (sdud2025_updated11242026.csv) | edition label; joins sources.edition |
| source_dataset_id | VARCHAR | 0.0% | 158a1baa-5506-400a-8ec3-97756f0b0536 | data.medicaid.gov dataset identifier; joins sources.dataset_uuid |
| year_num | SMALLINT | 0.0% | 2025 | derived SMALLINT copy of 'Year'; grain column |
| quarter_num | TINYINT | 0.0% | 1 | derived TINYINT copy of 'Quarter'; grain column |
| suppressed | BOOLEAN | 0.0% | false |  |
| is_national | BOOLEAN | 0.0% | false | TRUE when State = 'XX' (national aggregate row) |
| units_reimbursed_qty | DECIMAL(21,3) | 50.3% | 0.001 |  |
| prescriptions | BIGINT | 50.3% | 100 | derived BIGINT copy of 'Number of Prescriptions' (NULL when blank) |
| total_reimbursed | DECIMAL(19,2) | 50.3% | 0.00 |  |
| medicaid_reimbursed | DECIMAL(19,2) | 50.3% | 0.00 |  |
| non_medicaid_reimbursed | DECIMAL(19,2) | 50.3% | 0.00 |  |

## sdud_2026

State Drug Utilization Data for calendar year 2026 (2026 file as published/restated 2026-11-24 (sdud2026_updated11242026.csv; partial year)), exact VARCHAR copy of the official data.medicaid.gov CSV. One row per year x quarter x state-or-national code x utilization type (FFSU fee-for-service / MCOU managed care) x NDC: units reimbursed, prescription counts and total/Medicaid/non-Medicaid reimbursement for covered outpatient drugs reported under the Medicaid Drug Rebate Program. State = 'XX' rows are the agency's NATIONAL totals (which include state-suppressed amounts) and are split out in the views. 1,310,668 rows are suppressed (Suppression Used = true, blank prescriptions and total reimbursement - small-cell privacy suppression, never zero); never infer suppressed values by subtraction. Quarters observed: Q1, Q2.

Rows: 2,609,544

| Column | Type | Nulls | Example | Join |
|--------|------|-------|---------|------|
| Utilization Type | VARCHAR | 0.0% | FFSU | FFSU (fee-for-service) vs MCOU (managed care) - distinct populations, never merged or summed |
| State | VARCHAR | 0.0% | AK | two-letter state/territory code, plus XX = the agency's national total (https://www.medicaid.gov/faq/2020-04-09/91811); XX is split out in the views |
| NDC | VARCHAR | 0.0% | 00002000010 | 11-digit National Drug Code (TEXT, leading zeros kept); equals Labeler Code || Product Code || Package Size (verified, zero mismatches); joins medicaid-nadac NDC |
| Labeler Code | VARCHAR | 0.0% | 00002 |  |
| Product Code | VARCHAR | 0.0% | 0000 |  |
| Package Size | VARCHAR | 0.0% | 00 |  |
| Year | VARCHAR | 0.0% | 2026 |  |
| Quarter | VARCHAR | 0.0% | 1 |  |
| Suppression Used | VARCHAR | 0.0% | false | verbatim true/false; typed copy: suppressed. Suppressed rows carry blank prescriptions and total reimbursement; never infer them by subtraction |
| Product Name | VARCHAR | 0.0% |            |  |
| Units Reimbursed | VARCHAR | 0.0% |  |  |
| Number of Prescriptions | VARCHAR | 0.0% |  |  |
| Total Amount Reimbursed | VARCHAR | 0.0% |  |  |
| Medicaid Amount Reimbursed | VARCHAR | 0.0% |  |  |
| Non Medicaid Amount Reimbursed | VARCHAR | 0.0% |  |  |
| source_edition | VARCHAR | 0.0% | 2026 file as published/restated 2026-11-24 (sdud2026_updated11242026.csv; par... | edition label; joins sources.edition |
| source_dataset_id | VARCHAR | 0.0% | 2957a7f9-9a15-453e-9afd-3bbdcbac8fd3 | data.medicaid.gov dataset identifier; joins sources.dataset_uuid |
| year_num | SMALLINT | 0.0% | 2026 | derived SMALLINT copy of 'Year'; grain column |
| quarter_num | TINYINT | 0.0% | 1 | derived TINYINT copy of 'Quarter'; grain column |
| suppressed | BOOLEAN | 0.0% | false |  |
| is_national | BOOLEAN | 0.0% | false | TRUE when State = 'XX' (national aggregate row) |
| units_reimbursed_qty | DECIMAL(21,3) | 50.2% | 0.012 |  |
| prescriptions | BIGINT | 50.2% | 100 | derived BIGINT copy of 'Number of Prescriptions' (NULL when blank) |
| total_reimbursed | DECIMAL(19,2) | 50.2% | 0.00 |  |
| medicaid_reimbursed | DECIMAL(19,2) | 50.2% | 0.00 |  |
| non_medicaid_reimbursed | DECIMAL(19,2) | 50.2% | 0.00 |  |

## sources

One row per pinned official SDUD source file: data.medicaid.gov dataset identity, download URL, SHA-256, bytes, HTTP Last-Modified/ETag, retrieval instant, catalog modified date, public-domain license URL, the national-total convention FAQ, row count, declared grain and observed quarters.

Rows: 2

| Column | Type | Nulls | Example | Join |
|--------|------|-------|---------|------|
| table_name | VARCHAR | 0.0% | sdud_2025 |  |
| title | VARCHAR | 0.0% | State Drug Utilization Data 2025 |  |
| edition | VARCHAR | 0.0% | 2025 file as restated 2026-11-24 (sdud2025_updated11242026.csv) |  |
| data_year | VARCHAR | 0.0% | 2025 |  |
| dataset_uuid | VARCHAR | 0.0% | 158a1baa-5506-400a-8ec3-97756f0b0536 |  |
| url | VARCHAR | 0.0% | https://download.medicaid.gov/data/sdud2025_updated11242026.csv |  |
| source_file | VARCHAR | 0.0% | sdud2025_updated11242026.csv |  |
| bytes | BIGINT | 0.0% | 250134035 |  |
| sha256 | VARCHAR | 0.0% | 54313700c09758bbec0f7bc679b7f68e8446e460dffb065b2a4a90711d9c94a4 |  |
| last_modified | VARCHAR | 0.0% | Mon, 07 Dec 2026 17:11:42 GMT |  |
| etag | VARCHAR | 0.0% | "c34bd973e8e8e4843d2846a8e85ec630:1796663502.997802" |  |
| retrieved_utc | VARCHAR | 0.0% | 2026-12-26T19:47:31Z |  |
| catalog_modified | VARCHAR | 0.0% | 2026-11-24T16:28:32Z |  |
| license | VARCHAR | 0.0% | https://www.usa.gov/publicdomain/label/1.0/ |  |
| national_total_faq | VARCHAR | 0.0% | https://www.medicaid.gov/faq/2020-04-09/91811 |  |
| rows | BIGINT | 0.0% | 2609544 |  |
| cols | INTEGER | 0.0% | 15 |  |
| grain | VARCHAR | 0.0% | Utilization Type + State + Year + Quarter + NDC |  |
| quarters_observed | VARCHAR | 0.0% | 1,2 |  |
| suppressed_rows | BIGINT | 0.0% | 1310668 |  |
