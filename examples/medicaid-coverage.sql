-- NADAC x SDUD benchmark-coverage example (tested 2025 pair).
-- Runs on the two pinned
-- published databases. Expected results:
--   examples/expected-results/medicaid-coverage.json
--
-- WHAT THIS MEASURES - AND WHAT IT CANNOT. This measures benchmark
-- AVAILABILITY: the share of visible (unsuppressed) SDUD state cells and
-- prescriptions whose NDC carries a NADAC price at the quarter's final
-- weekly national snapshot. NADAC is a weekly national acquisition-cost
-- benchmark from retail-pharmacy invoice surveys: it cannot establish
-- claim-date costs, pharmacy margins or net Medicaid spending. No rebates
-- are imputed (neither product carries rebate data), and no name-only
-- matching to the CMS drug-spending dashboard or the FDA Orange Book is
-- performed (NDC-level join only).
--
-- Run in a fresh DuckDB session.
LOAD httpfs;
ATTACH 'https://huggingface.co/datasets/Nason/medicaid-nadac-database/resolve/98bc427bf65a6361964e4bed82316f1f23fea596/medicaid-nadac.duckdb' AS nadac_db (READ_ONLY);
ATTACH 'https://huggingface.co/datasets/Nason/medicaid-sdud-database/resolve/5f704cc5f5fd68e04d6e482b8e2e488ecbf775c6/medicaid-sdud.duckdb' AS sdud_db (READ_ONLY);

-- 1. snapshot: the FINAL published national weekly as-of date within each
--    quarter of the 2025 NADAC vintage.
CREATE TEMP TABLE snapshot AS
SELECT quarter(as_of_date) AS q, max(as_of_date) AS dt
FROM nadac_db.nadac_2025
GROUP BY 1;

-- 2. chosen: at most one price per NDC at that snapshot, effective on or
--    before the snapshot date (future-effective prices are excluded by
--    eff <= dt); an NDC with more than one price row at
--    the snapshot would be DROPPED by HAVING count(*) = 1 (none in 2025:
--    as-of date x NDC is verified unique, so the guard is defensive).
CREATE TEMP TABLE chosen AS
SELECT s.q, n.NDC AS ndc, max(n.nadac_per_unit) AS price
FROM nadac_db.nadac_2025 n
JOIN snapshot s ON n.as_of_date = s.dt
WHERE n.effective_date <= s.dt
GROUP BY 1, 2
HAVING count(*) = 1;

-- NADAC-side exclusions at each snapshot (published):
SELECT s.q,
       count(*) AS rows_at_snapshot,
       countif(n.effective_date > s.dt) AS future_effective_excluded,
       count(*) - countif(n.effective_date > s.dt)
         - (SELECT count(*) FROM chosen c WHERE c.q = s.q) AS multi_price_ndcs_dropped
FROM nadac_db.nadac_2025 n
JOIN snapshot s ON n.as_of_date = s.dt
GROUP BY 1 ORDER BY 1;

-- 3. coverage (visible state cells only; XX/US national rows
--    excluded; unmatched rows RETAINED on the left side of the join):
SELECT u.quarter_num AS q, count(*) AS n, count(c.price) AS covered,
       sum(u.prescriptions) AS total_visible_rx,
       sum(u.prescriptions) FILTER (WHERE c.price IS NOT NULL) AS covered_rx
FROM sdud_db.sdud_2025 u
LEFT JOIN chosen c ON u.quarter_num = c.q AND u.NDC = c.ndc
WHERE NOT u.suppressed AND u."State" NOT IN ('XX', 'US')
GROUP BY 1 ORDER BY 1;
-- expected totals: 2,166,218 of 2,404,355 cells covered;
-- 688,724,354 of 719,351,579 visible prescriptions = 95.74%

-- 4. the same coverage BY QUARTER AND UTILIZATION TYPE, with unmatched
--    (retained) cells and prescriptions published explicitly:
SELECT u.quarter_num AS q, u."Utilization Type" AS util_type,
       count(*) AS visible_cells, count(c.price) AS covered_cells,
       count(*) - count(c.price) AS unmatched_cells,
       sum(u.prescriptions) AS visible_rx,
       sum(u.prescriptions) FILTER (WHERE c.price IS NOT NULL) AS covered_rx,
       sum(u.prescriptions) FILTER (WHERE c.price IS NULL) AS unmatched_rx
FROM sdud_db.sdud_2025 u
LEFT JOIN chosen c ON u.quarter_num = c.q AND u.NDC = c.ndc
WHERE NOT u.suppressed AND u."State" NOT IN ('XX', 'US')
GROUP BY 1, 2 ORDER BY 1, 2;

-- 5. SDUD-side exclusions, published by quarter and utilization type:
--    (a) suppressed state cells (blank prescriptions and reimbursement -
--        NEVER inferred by subtraction), (b) XX national-aggregate rows.
SELECT u.quarter_num AS q, u."Utilization Type" AS util_type,
       countif(u.suppressed AND u."State" NOT IN ('XX', 'US')) AS suppressed_state_cells,
       countif(u."State" = 'XX' AND NOT u.suppressed) AS national_rows_excluded_visible,
       countif(u."State" = 'XX' AND u.suppressed) AS national_rows_excluded_suppressed
FROM sdud_db.sdud_2025 u
GROUP BY 1, 2 ORDER BY 1, 2;
