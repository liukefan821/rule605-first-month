# Rule 605 202608: tables

- generated 2026-10-20T22:55:09Z by rule605_tables v1
- inputs: `data/derived/load_202608_20261021_v11`, `snapshot_202608_20261019_typed/manifest.csv`, prev `coverage_202608_v3.csv`, timeliness `timeliness_202608.csv`

## Table 1. Own report files at the registered location

| Group | n | listed (10/1) | + Last-Modified | listed (10/19) | data | zero: header only | zero: notice | summary only | nonstandard | listed, not downloadable | page, no own file | not reached |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Broker-Dealer | 122 | 49 (40.2%) | 52 (42.6%) | 76 (62.3%) | 69 (56.6%) | 3 (2.5%) | 2 (1.6%) | 0 (0.0%) | 0 (0.0%) | 2 (1.6%) | 31 (25.4%) | 15 (12.3%) |
| OTC Market Maker | 60 | 29 (48.3%) | 33 (55.0%) | 34 (56.7%) | 29 (48.3%) | 2 (3.3%) | 2 (3.3%) | 1 (1.7%) | 0 (0.0%) | 0 (0.0%) | 18 (30.0%) | 8 (13.3%) |
| ATS | 25 | 14 (56.0%) | 15 (60.0%) | 15 (60.0%) | 15 (60.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 8 (32.0%) | 2 (8.0%) |
| Single Dealer Trading System | 19 | 10 (52.6%) | 12 (63.2%) | 12 (63.2%) | 11 (57.9%) | 0 (0.0%) | 1 (5.3%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 4 (21.1%) | 3 (15.8%) |
| Exchange Market Maker | 2 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 2 (100.0%) | 0 (0.0%) |
| All | 228 | 102 (44.7%) | 112 (49.1%) | 137 (60.1%) | 124 (54.4%) | 5 (2.2%) | 5 (2.2%) | 1 (0.4%) | 0 (0.0%) | 2 (0.9%) | 63 (27.6%) | 28 (12.3%) |

### Table 1b. By hosting domain of the registered URL

| Group | n | listed (10/1) | + Last-Modified | listed (10/19) | data | zero: header only | zero: notice | summary only | nonstandard | listed, not downloadable | page, no own file | not reached |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| abelnoser.com | 2 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 2 (100.0%) | 0 (0.0%) |
| bestxstats.com/bxstech.com | 9 | 3 (33.3%) | 3 (33.3%) | 3 (33.3%) | 2 (22.2%) | 0 (0.0%) | 1 (11.1%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 5 (55.6%) | 1 (11.1%) |
| fisglobal.com | 5 | 0 (0.0%) | 4 (80.0%) | 4 (80.0%) | 1 (20.0%) | 0 (0.0%) | 3 (60.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 1 (20.0%) | 0 (0.0%) |
| karngroup.com | 18 | 0 (0.0%) | 0 (0.0%) | 17 (94.4%) | 16 (88.9%) | 0 (0.0%) | 1 (5.6%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 1 (5.6%) | 0 (0.0%) |
| other domains | 90 | 20 (22.2%) | 25 (27.8%) | 29 (32.2%) | 26 (28.9%) | 0 (0.0%) | 0 (0.0%) | 1 (1.1%) | 0 (0.0%) | 2 (2.2%) | 44 (48.9%) | 17 (18.9%) |
| s3.com | 95 | 79 (83.2%) | 80 (84.2%) | 84 (88.4%) | 79 (83.2%) | 5 (5.3%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 10 (10.5%) | 1 (1.1%) |
| vista-one-solutions.com | 9 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 9 (100.0%) |

## Table 2. Files of RICs with a detailed report (n = 129)

| Flag | Description | RICs |
|---|---|---:|
| name_plan_v | file named [RIC][YYYYMM].zip holding [RIC][YYYYMM].txt, or [RIC][YYYYMM].gz (Plan V) | 115 (89.1%) |
| t_prefix_name | file name starts with T + RIC | 5 (3.9%) |
| nested_zip | detailed report inside a zip inside the zip | 3 (2.3%) |
| uncompressed | detailed report posted uncompressed | 3 (2.3%) |
| comma_delimited | detailed report comma-delimited | 0 (0.0%) |
| no_header_row | no header row | 5 (3.9%) |
| trailing_delimiter | delimiter at the end of each line | 2 (1.6%) |
| field2_not_ric | RprtEntityCd differs from the registered RIC | 3 (2.3%) |
| codes_outside_lists | LotSizeFlag / OrderSize / OrderType values outside Exhibit A lists | 2 (1.6%) |
| over_240_per_symbol | more than 240 records for a symbol | 0 (0.0%) |
| duplicate_keys | repeated symbol / size / order-type records | 0 (0.0%) |
| other_month_rows | rows dated another month | 0 (0.0%) |
| malformed_rows | rows with a field count other than 55 | 0 (0.0%) |
| header_only | detailed report without data rows | 5 (3.9%) |
| same_file_as_other_ric | file content identical to another RIC's file with rows | 0 (0.0%) |
| macos_metadata | __MACOSX entries in the zip | 16 (12.4%) |
| summary_csv | summary report CSV among own files | 125 (96.9%) |
| pdf | PDF among own files | 126 (97.7%) |

### Table 2b. By hosting domain of the registered URL

| Hosting domain | RICs with a detailed report | named per Plan V | any deviation |
|---|---:|---:|---:|
| bestxstats.com/bxstech.com | 2 | 2 (100.0%) | 0 (0.0%) |
| fisglobal.com | 1 | 0 (0.0%) | 1 (100.0%) |
| karngroup.com | 16 | 16 (100.0%) | 0 (0.0%) |
| other domains | 26 | 13 (50.0%) | 15 (57.7%) |
| s3.com | 84 | 84 (100.0%) | 0 (0.0%) |
| All | 129 | 115 (89.1%) | 16 (12.4%) |

any deviation: not named per Plan V, or any of t_prefix_name, nested_zip, uncompressed, comma_delimited, field2_not_ric, codes_outside_lists, over_240_per_symbol, duplicate_keys, other_month_rows, malformed_rows.

## Table 3. Field values (RICs with rows: 124)

| Check | Description | RICs | Rows |
|---|---|---:|---:|
| rows_negative | negative values in fields without the signed note | 2 (1.6%) | 5 |
| nonwhole_counts | non-whole values in fields 8 or 52 | 0 (0.0%) | 0 |
| invalid_dsgnt | DsgntParticipant outside Exhibit A list | 0 (0.0%) | 0 |
| rows_outside_group | fields 33-55 filled for order types outside their group | 6 (4.8%) | 112974 |
| rows_outside_group_nonzero | same, non-zero values | 3 (2.4%) | 5467 |

## Table 4. Relations between fields

| Relation | Description | RICs tested | RICs with a violation | Rows tested | Rows violating |
|---|---|---:|---:|---:|---:|
| I1 | FilledOrderCnt <= CvrdOrderCnt | 116 | 0 (0.0%) | 3884575 | 0 (0.00%) |
| I2 | RegExctdOrderOnXchngQty <= RegExctdOrderQty | 116 | 0 (0.0%) | 3884575 | 0 (0.00%) |
| I3 | E + W <= CvrdOrderQty | 124 | 25 (20.2%) | 8671915 | 274251 (3.16%) |
| I4 | E + W + CvrdOrderCnclQty <= CvrdOrderQty | 124 | 26 (21.0%) | 8671915 | 295629 (3.41%) |

| Sum | Of | RICs tested | ref E | ref E+W | neither | no away executions | Rows tested | Rows matching neither |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| P1 | fields 14-21 | 124 | 1 | 93 | 1 | 29 | 8671915 | 3076 (0.04%) |
| P2 | fields 37+40+42 | 124 | 1 | 94 | 0 | 29 | 6598054 | 12 (0.00%) |
| P3 | fields 45+47+48 | 3 | 0 | 1 | 0 | 2 | 138391 | 5 (0.00%) |

E = CvrdOrderExctdQty, W = CvrdOrderExctdAwayQty; reference assigned when >= 95% of rows with W > 0 match.

## Table 5. Fill of fields in applicable rows

| # | Field | Group | RICs | >=99% | partly | empty | pooled | pooled (E > 0) | pooled (away only) | RICs filled outside group |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 8 | CvrdOrderCnt | 8-32 | 124 | 124 | 0 | 0 | 100.0% | - | - | 0 |
| 9 | CvrdOrderSize | 8-32 | 124 | 124 | 0 | 0 | 100.0% | - | - | 0 |
| 10 | CvrdOrderQty | 8-32 | 124 | 124 | 0 | 0 | 100.0% | - | - | 0 |
| 11 | CvrdOrderCnclQty | 8-32 | 124 | 124 | 0 | 0 | 100.0% | - | - | 0 |
| 12 | CvrdOrderExctdQty | 8-32 | 124 | 124 | 0 | 0 | 100.0% | - | - | 0 |
| 13 | CvrdOrderExctdAwayQty | 8-32 | 124 | 124 | 0 | 0 | 100.0% | - | - | 0 |
| 14 | CvrdOrderQtyto100microsec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 15 | CvrdOrderQtyto1millisec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 16 | CvrdOrderQtyto10millisec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 17 | CvrdOrderQtyto1sec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 18 | CvrdOrderQtyto10sec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 19 | CvrdOrderQtyto30sec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 20 | CvrdOrderQtyto5min | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 21 | CvrdOrderQtyOthr | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 22 | AvgRealSprd50millisec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 23 | AvgRealSprdPct50millisec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 24 | AvgRealSprd1sec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 25 | AvgRealSprdPct1sec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 26 | AvgRealSprd15sec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 27 | AvgRealSprdPct15sec | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 28 | AvgRealSprd1min | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 29 | AvgRealSprdPct1min | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 30 | AvgRealSprd5min | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 31 | AvgRealSprdPct5min | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 32 | ExctdOrderMidPtAvg | 8-32 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 0 |
| 33 | ExctdOrderAvgQuotSprd | 33-51 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 3 |
| 34 | AvgEffctvSprd | 33-51 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 3 |
| 35 | AvgEffctvSprdPct | 33-51 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 3 |
| 36 | AvgEFQPct | 33-51 | 124 | 123 | 1 | 0 | 99.9% | 99.9% | 99.9% | 3 |
| 37 | ExctdPIOrdersQty | 33-51 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 3 |
| 38 | ExctdPIOrdWghtdAvgAmtPerShare | 33-51 | 124 | 36 | 87 | 1 | 92.1% | 90.9% | 93.9% | 3 |
| 39 | ExctdPIOrdWghtdAvgTime | 33-51 | 124 | 36 | 87 | 1 | 92.1% | 90.9% | 93.9% | 3 |
| 40 | ExctdOrderAtQuotQty | 33-51 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 3 |
| 41 | ExctdAtQuotOrdWghtdAvgTime | 33-51 | 124 | 24 | 99 | 1 | 43.6% | 44.5% | 42.3% | 3 |
| 42 | ExctdOrderOutQuotQty | 33-51 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 3 |
| 43 | ExctdOutQuotOrdWghtdAvgAmt | 33-51 | 124 | 25 | 96 | 3 | 19.2% | 15.0% | 25.4% | 3 |
| 44 | ExctdOutQuotOrdWghtdAvgTime | 33-51 | 124 | 25 | 96 | 3 | 19.2% | 15.0% | 25.4% | 3 |
| 45 | ExctdPIOrderRltvBestPrQty | 33-51 | 124 | 3 | 0 | 121 | 0.8% | 0.7% | 0.9% | 3 |
| 46 | ExctdPIOrderRltvBestPrWghtdAvg | 33-51 | 124 | 5 | 0 | 119 | 0.9% | 0.7% | 1.1% | 3 |
| 47 | ExctdOrderAtBestPrQty | 33-51 | 124 | 3 | 0 | 121 | 0.8% | 0.7% | 0.9% | 3 |
| 48 | ExctdOrderOutBestPrQty | 33-51 | 124 | 3 | 0 | 121 | 0.8% | 0.7% | 0.9% | 3 |
| 49 | ExctdOrderOutBestPrWghtdAvgAmt | 33-51 | 124 | 5 | 0 | 119 | 0.9% | 0.7% | 1.1% | 3 |
| 50 | ExctdOrderSizeBnchmrkQty | 33-51 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 3 |
| 51 | ExctdSIOutsizedQty | 33-51 | 124 | 124 | 0 | 0 | 100.0% | 100.0% | 100.0% | 3 |
| 52 | FilledOrderCnt | 52-55 | 116 | 116 | 0 | 0 | 100.0% | - | - | 6 |
| 53 | RegExctdOrderQty | 52-55 | 116 | 116 | 0 | 0 | 100.0% | - | - | 3 |
| 54 | RegExctdOrderOnXchngQty | 52-55 | 116 | 116 | 0 | 0 | 100.0% | - | - | 3 |
| 55 | FilledOrderWghtdAvgTime | 52-55 | 114 | 113 | 1 | 0 | 100.0% | 100.0% | 100.0% | 3 |

## Table 6. Share of notional (CvrdOrderSize), %

| Dimension | Category | RICs | median [p25, p75] across RICs | pooled | pooled, repeats once |
|---|---|---:|---:|---:|---:|
| lot | FRACT | 124 | 0.0 [0.0, 0.0] | 0.0 | 0.0 |
| lot | ODD | 124 | 11.6 [2.3, 19.0] | 2.5 | 2.5 |
| lot | ROUND | 124 | 87.3 [75.9, 93.5] | 97.5 | 97.5 |
| type | MXXNN | 124 | 68.2 [1.9, 93.2] | 1.1 | 1.1 |
| type | LYNNN | 124 | 3.1 [0.1, 13.0] | 0.4 | 0.4 |
| type | LYNYN | 124 | 0.0 [0.0, 0.3] | 3.5 | 3.5 |
| type | LNYNN | 124 | 0.4 [0.0, 2.2] | 2.5 | 2.5 |
| type | LNYYN | 124 | 0.0 [0.0, 0.0] | 28.5 | 28.5 |
| type | LNNNN | 124 | 3.2 [0.1, 15.1] | 39.9 | 39.9 |
| type | LNNYN | 124 | 0.0 [0.0, 0.0] | 24.1 | 24.1 |
| type | MXXNY | 124 | 0.0 [0.0, 0.4] | 0.0 | 0.0 |
| type | LYNNY | 124 | 0.0 [0.0, 0.1] | 0.0 | 0.0 |
| type | LNNNY | 124 | 0.0 [0.0, 0.0] | 0.0 | 0.0 |

## Table 7. Market and marketable limit orders (MXXNN, LYNNN)

| Lot | RICs | E/Q % median [p25, p75] | E/Q % pooled | eff. spread bps median [p25, p75] | eff. spread bps pooled | PI share % median [p25, p75] | PI share % pooled |
|---|---:|---:|---:|---:|---:|---:|---:|
| FRACT | 54 | 54.5 [2.3, 81.7] | 11.6 | 4.58 [0.14, 7.02] | 1.80 | 94.4 [31.0, 98.6] | 92.0 |
| ODD | 102 | 31.6 [18.2, 53.1] | 44.4 | 5.77 [1.58, 9.62] | 8.93 | 93.7 [89.1, 96.7] | 93.2 |
| ROUND | 102 | 84.5 [59.7, 105.2] | 93.3 | 20.35 [8.61, 34.44] | 29.76 | 70.3 [53.5, 77.4] | 69.2 |
| ALL | 112 | 79.4 [52.6, 100.4] | 91.6 | 16.39 [6.84, 31.10] | 29.03 | 72.8 [54.0, 80.8] | 70.1 |

Weights: E + W for E/Q and effective spread; fields 37 + 40 + 42 for the PI share.

## Table 8. RIC pairs with identical rows

| RIC a | RIC b | identical rows | % of a | % of b |
|---|---|---:|---:|---:|
| GSBD | GSCO | 102519 | 94.7 | 99.4 |
| FIBS | NFSC | 62796 | 19.8 | 18.3 |
| AEFA | HRBF | 32221 | 81.9 | 82.7 |
| ITGP | KCGM | 8955 | 3.8 | 3.6 |
| FUTC | FUTM | 8797 | 8.0 | 15.9 |
| GWFS | PERS | 8342 | 26.4 | 7.5 |
| DWFT | DWWT | 7284 | 32.3 | 12.7 |
| PERS | PICE | 5295 | 4.8 | 21.0 |
| APCC | TTSI | 4278 | 3.2 | 9.6 |
| SFBD | SFMM | 3677 | 7.1 | 17.0 |
| JSJX | NITQ | 2936 | 1.3 | 1.1 |
| FUTC | FUTF | 2787 | 2.5 | 34.3 |
| ITGP | NITQ | 2682 | 1.1 | 1.0 |
| PERS | TCIS | 2611 | 2.4 | 15.0 |
| EDJF | EDJO | 2434 | 100.0 | 6.8 |
| KCGM | SGMT | 2357 | 0.9 | 0.7 |
| ITGP | SGMT | 2319 | 1.0 | 0.7 |
| HRTS | JSJX | 2223 | 1.1 | 1.0 |
| NFSC | XSTM | 1732 | 0.5 | 1.4 |
| NFSC | NFSF | 1684 | 0.5 | 4.9 |
| APCC | AVNU | 1664 | 1.3 | 9.4 |
| HRTS | NITQ | 1644 | 0.8 | 0.6 |
| APCC | CNBS | 1436 | 1.1 | 7.6 |
| ITGP | JSJX | 1389 | 0.6 | 0.6 |
| FNIC | PERS | 1383 | 4.9 | 1.3 |
| KCGM | NITQ | 1341 | 0.5 | 0.5 |
| HRTF | MSSB | 1222 | 0.4 | 0.5 |
| HRTS | ITGP | 1185 | 0.6 | 0.5 |
| ALPO | APCA | 1136 | 3.7 | 0.8 |
| JSJX | KCGM | 1094 | 0.5 | 0.4 |

