# Examples

One reproducible DuckDB example joining the two Medicaid releases published
as `Nason/medicaid-nadac-database` (weekly national acquisition
cost benchmark) and `Nason/medicaid-sdud-database` (state-quarter utilization).
The `.sql` file attaches immutable pinned revisions, runs in a fresh DuckDB
session (`LOAD httpfs` required), and has its frozen outputs in
`expected-results/medicaid-coverage.json`.

## medicaid-coverage.sql

Measures NADAC benchmark coverage of 2025 Medicaid utilization and lists every
exclusion:

1. **Snapshot**: the final published national weekly NADAC as-of date within
   each 2025 quarter, taken from `nadac_2025` (the four dates are visible in
   the frozen results).
2. **Chosen prices**: at most one price per NDC at that snapshot, requiring
   effective date <= snapshot date (future-effective prices excluded); an NDC carrying more than one price row at the snapshot would
   be dropped (`HAVING count(*) = 1` - zero such NDCs in 2025, the guard is
   defensive because as-of date x NDC is verified unique).
3. **Coverage**: visible (unsuppressed) SDUD state cells,
   national XX/US rows excluded, left join retaining unmatched rows:
   **2,166,218 of 2,404,355 cells** and **688,724,354 of 719,351,579 visible
   prescriptions = 95.74%**.
4. **Published exclusions**, by quarter and utilization type: unmatched
   (retained) cells and prescriptions, suppressed state cells, and the XX
   national-aggregate rows excluded from the join; plus the NADAC-side
   snapshot exclusions (future-effective rows; multi-price drops = 0).

**What this measures - and what it cannot.** This measures benchmark
AVAILABILITY: how much of the visible reported utilization carries a NADAC
price at the quarter-end snapshot. Weekly national acquisition estimates
cannot establish claim-date costs, pharmacy margins or net Medicaid spending.
No rebates are imputed (neither product carries rebate data). No name-only
matching to the CMS drug-spending dashboard or the FDA Orange Book is
performed: the join is NDC-level only. FFSU and MCOU are reported separately
and never summed; suppressed cells are never inferred by subtraction.
