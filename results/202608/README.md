# Results for the August 2026 report month

Output of `tools/rule605_tables.py` run on 20 October 2026 (UTC), plus the list of report files. RIC is the four-letter Reporter Identification Code; FINRA's list gives the firm for each code. "10/1" and "10/19" in the column headings are the two observations; the second ran on 18 October 2026 UTC.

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
| `report_files.csv` | Name, size, SHA-256 and retrieval date of each report file |
| `run.json` | Versions, arguments and counts of the run |

## Notes for reading the tables

- Six RICs (JANM, JANY, JNST, JSJX, SFBD, SFMM) had files of a different size on the server on 18 October than the files retrieved on 1 October (`size_differs` in `report_files.csv`). The tables use the files retrieved first.
- 271,450 of the 274,251 rows that fail relation I3 belong to one RIC, IBBD. Its time-to-execution fields sum to field 12 alone, while 93 other RICs sum to fields 12 and 13 together.
- The share-weighted mean of `AvgEFQPct` for RAJA is 103.0; the interquartile range across RICs is 0.53 to 1.00. Pooled E/Q over all orders in `t7_execution_summary.csv` is 91.6% with RAJA and 77.1% without it. Medians across RICs are not affected in this way.
- The results describe the files found at the registered locations. No account threshold was applied, so an entity without a file is not thereby out of compliance.
