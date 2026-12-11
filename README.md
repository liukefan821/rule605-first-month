# rule605-first-month

Code for the working paper *The First Month of Amended Rule 605 Reports: Accessibility, Format Conformance and Internal Consistency* (Kefan Liu, Nanyang Technological University, October 2026).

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
| Tables and weighted summaries | `tools/rule605_tables.py`, `tools/rule605_weighted_summary.py` |

Earlier versions (`rule605_harvest.py`, `rule605_load.py`, `rule605_load_v2.py`, `rule605_probe*.py`) are kept for the record. Tests are in `tools/test_*.py`.

## Data

The downloaded reports (about 2.5 GB) are not in this repository. They are public files at each entity's registered location, and the scripts re-collect them; files may have changed or been removed since October 2026.

## Script fingerprints

SHA-256 of the scripts as listed in the paper:

| Script | SHA-256 |
|---|---|
| finra_bd_extract.py | 13b1dbebc7c87d3f918afd0cc62929432fc4a31d13b0f0284a7f7d73f971de6e |
| finra_detail_harvest.py | c1bbe900837966a4050745dcae3ac1499503b7d23421b11278408ec7440fb9e1 |
| rule605_adjudicate.py | 01092c1171c1ac788fc06a7b41ad0c51d67567999bf5c551b37cfc7fa271c1d2 |
| rule605_harvest_v2.py | 83bb642396a7465710468560eae482681516f4501dd53ff016c64610666ef094 |
| rule605_refetch.py | d2cb913b2dbf11fc8cf71b33725e573470fe2c198ea2c678da79abc51d3deebf |
| rule605_snapshot.py | c350bfdc3a308cd120d57334c95532a4619c55d0d4f05756963c4db494750ed8 |
| rule605_load_v3.py | 40f2d9600ee905103371efecb63aab11611bfa0e2fe5f8d67083b950f87b61ad |

## License

MIT
