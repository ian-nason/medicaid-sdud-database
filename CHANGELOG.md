## Changelog

* **v1.0.0 (2026-12-26)** - Initial release: State Drug Utilization Data for
  2025 (full year as restated 2026-11-24: 5,322,430 rows, all four quarters,
  2,679,117 suppressed rows verified blank) and 2026 (as published/restated
  2026-11-24, partial year labeled by observed quarters), exact VARCHAR copies
  with derived typed columns, FFSU/MCOU kept distinct, XX national aggregates
  split from states in the views, strict quoted-CSV parsing with the
  line-61,144 quoted-comma regression fixture, and a pinned `sources` table.
