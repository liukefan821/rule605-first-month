# rule605-first-month

Code and derived results for the working paper *The First Month of Amended Rule 605 Reports: Accessibility, Format Conformance and Internal Consistency* (Kefan Liu, December 2026).

The scripts take the FINRA list of reporting entities, find each entity's registered Rule 605 report location, retrieve the August 2026 reports, and check whether each report is accessible, conforms to the file specification and is internally consistent.

## Pipeline

| Step | Script |
|---|---|
| Roster of reporting entities | `tools/finra_bd_extract.py` |
| Registered report locations | `tools/finra_detail_harvest.py` |
| Location rules and page checks | `tools/rule605_adjudicate.py` |
| Observation on 1 October 2026 | `tools/rule605_harvest_v2.py` |
| Re-fetch with trailing slash | `tools/rule605_refetch.py` |
| Archive on 18 October 2026 | `tools/rule605_snapshot.py` |
| Load the reports | `tools/rule605_load_v3.py` |
| Tables | `tools/rule605_tables.py` |
| Scale and excess checks | `tools/rule605_followup_checks.py` |

`rule605_weighted_summary.py` and the earlier versions (`rule605_harvest.py`, `rule605_load.py`, `rule605_load_v2.py`, `rule605_probe*.py`) are kept for the record.

## Requirements

- Python 3.13, `curl`, and the packages in `requirements.txt` (`pip install -r requirements.txt`).
- The tables were produced with Python 3.13.5, numpy 2.1.3, pandas 2.2.3 and pyarrow 24.0.0 on macOS.
- The tests also pass with Python 3.13.18, numpy 2.5.3, pandas 3.0.5 and pyarrow 26.0.1 on Linux.
- No step uses random numbers.

## Tests

```
cd tools
python3 -m unittest discover -p "test_*.py"
```

The 68 tests generate their own input files and use a local web server. They do not contact any reporting entity.

## Running the analysis

`RAW` is a directory with the report files, `SNAP` a snapshot directory and `LOAD` the loader output.

```
python3 tools/rule605_snapshot.py --rics firms.csv --overrides locations.csv --type-col reporter_type --month 202608 --out-dir SNAP --fetch RAW --head
python3 tools/rule605_load_v3.py --files SNAP/files.csv --raw-dir RAW --month 202608 --manifest SNAP/manifest.csv --out-dir LOAD
python3 tools/rule605_tables.py --load-dir LOAD --manifest SNAP/manifest.csv --month 202608 --out-dir TABLES
python3 tools/rule605_followup_checks.py --load-dir LOAD --month 202608 --out-dir FOLLOWUP
```

Each script exits with 1 on an input error and does not write into a non-empty output directory.

## Results and data

- `results/202608/` holds the derived tables and the name, size and SHA-256 of each report file. Its README describes the files.
- The downloaded reports (about 2.5 GB) are third-party files and are not in this repository. They are public at each entity's registered location. The scripts collect what is posted at the time of the run, and some files have been replaced since 1 October 2026.

## Script fingerprints

| Script | SHA-256 |
|---|---|
| finra_bd_extract.py | 13b1dbebc7c87d3f918afd0cc62929432fc4a31d13b0f0284a7f7d73f971de6e |
| finra_detail_harvest.py | c1bbe900837966a4050745dcae3ac1499503b7d23421b11278408ec7440fb9e1 |
| rule605_adjudicate.py | 01092c1171c1ac788fc06a7b41ad0c51d67567999bf5c551b37cfc7fa271c1d2 |
| rule605_harvest_v2.py | 83bb642396a7465710468560eae482681516f4501dd53ff016c64610666ef094 |
| rule605_refetch.py | d2cb913b2dbf11fc8cf71b33725e573470fe2c198ea2c678da79abc51d3deebf |
| rule605_snapshot.py | c350bfdc3a308cd120d57334c95532a4619c55d0d4f05756963c4db494750ed8 |
| rule605_load_v3.py | 40f2d9600ee905103371efecb63aab11611bfa0e2fe5f8d67083b950f87b61ad |
| rule605_tables.py | 280f82e8306dcf0bede11fbbe13a40f3ba3856befd449d4213db02988195a781 |
| rule605_followup_checks.py | cb2acd59c48580ce321c84529a5ba89a44ed13fb79af14fe753dff8372729a1a |

## Use of AI

The scripts were written with Claude (Anthropic). The author collected the data, ran the analysis and is responsible for the content.

## License

MIT
