# Results for the August 2026 report month

Output of `tools/rule605_tables.py` run on 20 October 2026 (UTC), of the follow-up checks, and the list of report files. RIC is the four-letter Reporter Identification Code; FINRA's list gives the firm for each code. "10/1" and "10/19" in the column headings are the two observations; the second ran on 18 October 2026 UTC.

| File | Content |
|---|---|
| `tables.md` | Tables 1-8 in Markdown |
| `t1_access*.csv` | Accessibility by reporter type, by hosting domain and by RIC |
| `t2_files*.csv` | File naming, packaging and layout |
| `t3_values*.csv` | Field values against Exhibit A |
| `t4_relations*.csv` | Arithmetic relations between fields |
| `t5_fill*.csv` | Fill of fields 8-55 |
| `t6_composition*.csv` | Notional share by lot type and order type |
| `t7_execution*.csv` | E/Q, effective spread and price-improvement share |
| `overlap_pairs.csv` | RIC pairs with identical rows |
| `followup_scale.csv`, `followup_excess.csv`, `followup_run.json` | Output of `tools/rule605_followup_checks.py`, run on 18 December 2026 |
| `report_files.csv` | Name, size, SHA-256 and retrieval date of each report file |
| `run.json` | Versions, arguments and counts of the run |

## Notes for reading the tables

- Six RICs (JANM, JANY, JNST, JSJX, SFBD, SFMM) had files of a different size on the server on 18 October than the files retrieved on 1 October (`size_differs` in `report_files.csv`). The tables use the files retrieved first.
- 271,450 of the 274,251 rows that fail relation I3 belong to one RIC, IBBD. Its fields 12 and 13 are equal in all 301,101 rows where field 13 is positive, which suggests that the same shares are counted twice. In 19,928 rows field 12 alone is larger than field 10.
- RAJA, LQNT and LQNA state `AvgEFQPct` in percent, and RAJA also states `AvgEffctvSprdPct` in percent (`followup_scale.csv`, median ratio 100). Exhibit A writes 10% as 0.1. The `t7_execution*.csv` files hold the values as reported. Pooled E/Q over all orders is 91.6% as reported and 77.2% after dividing the values of these three RICs by 100.
- The results describe the files found at the registered locations. No account threshold was applied, so an entity without a file is not thereby out of compliance.
