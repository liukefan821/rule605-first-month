#!/usr/bin/env python3
"""
finra_bd_extract.py

Parses saved FINRA broker-dealer listing pages and writes one CSV row per firm
detail link found in the page tables.

Matches hrefs of the form
    [https://host][/index.php]/filing-reporting/regulation-nms/sec-rule-605-reports/<slug>
excluding numeric slugs (category pages) and any href carrying a query string.

Reporter ID is taken from the last cell of the same table row when it looks like
a reporter code, otherwise from the first segment of the slug.

Usage:
    python3 finra_bd_extract.py --html-dir DIR --out OUT.csv
"""

import argparse
import csv
import glob
import os
import re
import sys
from html.parser import HTMLParser

FIRM_HREF = re.compile(
    r"^(?:https?://[^/]+)?(?:/index\.php)?"
    r"/filing-reporting/regulation-nms/sec-rule-605-reports/"
    r"(?P<slug>[a-z0-9][a-z0-9\-]*)/?$"
)
RIC_CELL = re.compile(r"^[A-Z0-9]{2,6}$")
CANONICAL_HOST = "https://www.finra.org"


class RowParser(HTMLParser):
    """Collects table rows as lists of cells; each cell holds its text and its links."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.anchors_total = 0
        self._cells = None
        self._cell_text = None
        self._cell_links = None
        self._a_href = None
        self._a_text = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._cells = []
        elif tag in ("td", "th") and self._cells is not None:
            self._cell_text, self._cell_links = [], []
        elif tag == "a":
            self.anchors_total += 1
            if self._cell_text is not None:
                self._a_href = dict(attrs).get("href", "")
                self._a_text = []

    def handle_endtag(self, tag):
        if tag == "a" and self._a_href is not None:
            self._cell_links.append((self._a_href, "".join(self._a_text).strip()))
            self._a_href, self._a_text = None, None
        elif tag in ("td", "th") and self._cell_text is not None:
            self._cells.append({"text": "".join(self._cell_text).strip(),
                                "links": self._cell_links})
            self._cell_text, self._cell_links = None, None
        elif tag == "tr" and self._cells is not None:
            if self._cells:
                self.rows.append(self._cells)
            self._cells = None

    def handle_data(self, data):
        if self._a_text is not None:
            self._a_text.append(data)
        if self._cell_text is not None:
            self._cell_text.append(data)


def extract(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        html = fh.read()
    p = RowParser()
    p.feed(html)

    records, matched_links = [], 0
    for cells in p.rows:
        hit = None
        for cell in cells:
            for href, text in cell["links"]:
                m = FIRM_HREF.match(href)
                if m and not m.group("slug").isdigit():
                    hit = (m.group("slug"), text)
                    matched_links += 1
                    break
            if hit:
                break
        if not hit:
            continue
        slug, firm = hit
        slug_ric = slug.split("-")[0].upper()
        tail = cells[-1]["text"].strip().upper()
        if RIC_CELL.match(tail) and tail != firm.upper():
            ric, source = tail, "cell"
        else:
            ric, source = slug_ric, "slug"
        records.append({
            "firm": firm,
            "ric": ric,
            "ric_source": source,
            "ric_matches_slug": str(ric == slug_ric),
            "detail_url": f"{CANONICAL_HOST}/filing-reporting/regulation-nms/sec-rule-605-reports/{slug}",
            "slug": slug,
            "source_file": os.path.basename(path),
        })

    diag = {"file": os.path.basename(path), "anchors": p.anchors_total,
            "table_rows": len(p.rows), "firm_links": matched_links,
            "records": len(records)}
    return records, diag


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--html-dir", required=True)
    ap.add_argument("--glob", default="bd_page*.html")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    files = sorted(glob.glob(os.path.join(args.html_dir, args.glob)))
    if not files:
        print(f"no files matched {args.glob} in {args.html_dir}", file=sys.stderr)
        return 1

    all_records, seen, dupes = [], set(), 0
    print("file                 anchors  rows  firm_links  records")
    for f in files:
        recs, d = extract(f)
        print(f"{d['file']:<20} {d['anchors']:>7} {d['table_rows']:>5} "
              f"{d['firm_links']:>11} {d['records']:>8}")
        for r in recs:
            if r["slug"] in seen:
                dupes += 1
                continue
            seen.add(r["slug"])
            all_records.append(r)

    print(f"\nunique rows: {len(all_records)}   duplicates skipped: {dupes}")
    mism = [r for r in all_records if r["ric_matches_slug"] == "False"]
    print(f"rows where cell RIC != slug prefix: {len(mism)}")
    for r in mism[:5]:
        print(f"   {r['firm']}: cell={r['ric']} slug={r['slug']}")

    if not all_records:
        print("\nno firm links matched; sample hrefs containing the report path:")
        shown = 0
        for f in files:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for href in re.findall(r'href="([^"]*sec-rule-605-reports[^"]*)"', fh.read()):
                    print("   ", href)
                    shown += 1
                    if shown >= 5:
                        break
            if shown >= 5:
                break
        return 2

    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["firm", "ric", "ric_source", "ric_matches_slug",
                                           "detail_url", "slug", "source_file"])
        w.writeheader()
        w.writerows(all_records)
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
