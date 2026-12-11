#!/usr/bin/env python3
"""
rule605_load.py

Reads every Rule 605 detailed report in a directory (.zip containing a .txt, or a
bare .txt), concatenates the records into one tidy file, and writes a per-reporter
summary.

Column names come from each file's own header line, so nothing here depends on a
hand transcription of the plan appendix. Header lines are compared across files and
any difference is reported.

Usage:
    python3 rule605_load.py --raw-dir DIR --out tidy_202608.csv.gz \
        --summary summary_202608.csv [--month 202608] [--parquet out.parquet]

Exit codes:
    0  at least one file loaded
    1  usage or input error
    2  no usable file found
"""

import argparse
import collections
import csv
import glob
import gzip
import io
import os
import sys
import zipfile

TEXT_MEMBER = (".txt", ".dat")


def read_records(path):
    """Yields (header, rows) for one report file."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            all_members = [n for n in zf.namelist() if not n.endswith("/")]
            members = [n for n in all_members if n.lower().endswith(TEXT_MEMBER)]
            if not members:
                members = [n for n in all_members if not n.lower().endswith((".csv", ".pdf"))]
            if not members:
                return None, []
            raw = zf.read(sorted(members)[0])
    else:
        with open(path, "rb") as fh:
            raw = fh.read()

    text = raw.decode("ascii", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None, []
    first = lines[0].split("|")
    if first and first[0].strip().lower() == "dsgntparticipant":
        return [c.strip() for c in first], [ln.split("|") for ln in lines[1:]]
    return None, [ln.split("|") for ln in lines]


def to_float(v):
    v = v.strip()
    if v == "":
        return None
    try:
        return float(v)
    except ValueError:
        return None


def summarize(header, rows):
    """Counts and distributions computed only from columns present in the header."""
    idx = {name: i for i, name in enumerate(header)}
    out = {"records": len(rows)}

    def col(name):
        i = idx.get(name)
        return [r[i] for r in rows] if i is not None and rows else []

    syms = col("Symbol")
    out["symbols"] = len(set(syms))
    for name in ("RprtEntityCd", "RptDate", "DsgntParticipant"):
        vals = set(col(name))
        out[name] = ";".join(sorted(vals)[:3]) if vals else ""

    for name in ("LotSizeFlag", "OrderType"):
        c = collections.Counter(col(name))
        total = sum(c.values()) or 1
        for k, n in c.most_common():
            out[f"{name}:{k}"] = round(n / total, 6)

    weight_col, metric_cols = "CvrdOrderExctdQty", ("AvgEffctvSprdPct", "AvgEFQPct")
    if weight_col in idx:
        w = [to_float(v) or 0.0 for v in col(weight_col)]
        out["sum_" + weight_col] = round(sum(w), 4)
        for m in metric_cols:
            if m in idx:
                vals = [to_float(v) for v in col(m)]
                pairs = [(x, y) for x, y in zip(vals, w) if x is not None and y > 0]
                wsum = sum(y for _, y in pairs)
                out["wavg_" + m] = round(sum(x * y for x, y in pairs) / wsum, 8) if wsum else None
    for name in ("CvrdOrderCnt", "CvrdOrderQty"):
        if name in idx:
            out["sum_" + name] = round(sum(to_float(v) or 0.0 for v in col(name)), 4)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", required=True)
    ap.add_argument("--glob", default="*.zip")
    ap.add_argument("--out", required=True, help="tidy output; .gz extension enables gzip")
    ap.add_argument("--summary", required=True)
    ap.add_argument("--month", default=None, help="keep only records whose RptDate equals this")
    ap.add_argument("--parquet", default=None, help="also write parquet when pyarrow is available")
    args = ap.parse_args(argv)

    files = sorted(glob.glob(os.path.join(args.raw_dir, args.glob)))
    if not files:
        print(f"no files matched {args.glob} in {args.raw_dir}", file=sys.stderr)
        return 1

    opener = gzip.open if args.out.endswith(".gz") else open
    fout = opener(args.out, "wt", newline="", encoding="utf-8")
    writer, base_header, loaded = None, None, 0
    summaries, header_variants = [], collections.defaultdict(list)
    dropped_month = 0

    for path in files:
        name = os.path.basename(path)
        header, rows = read_records(path)
        if header is None:
            print(f"{name:<24} skipped (no header line)")
            continue
        header_variants["|".join(header)].append(name)

        if base_header is None:
            base_header = header
            writer = csv.writer(fout)
            writer.writerow(base_header + ["source_file"])
        if header != base_header:
            print(f"{name:<24} header differs from the first file; rows not merged")
            continue

        if args.month:
            i = base_header.index("RptDate") if "RptDate" in base_header else None
            if i is not None:
                before = len(rows)
                rows = [r for r in rows if r[i].strip() == args.month]
                dropped_month += before - len(rows)

        for r in rows:
            writer.writerow(r + [name])
        s = summarize(base_header, rows)
        s["file"] = name
        summaries.append(s)
        loaded += 1
        print(f"{name:<24} records={s['records']:<8} symbols={s['symbols']:<7} "
              f"ric={s.get('RprtEntityCd','')}")

    fout.close()
    if not loaded:
        print("no file produced rows", file=sys.stderr)
        return 2

    keys = ["file", "RprtEntityCd", "RptDate", "records", "symbols"]
    for s in summaries:
        for k in s:
            if k not in keys:
                keys.append(k)
    with open(args.summary, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        for s in summaries:
            w.writerow(s)

    print(f"\nfiles loaded: {loaded}/{len(files)}   rows written: "
          f"{sum(s['records'] for s in summaries)}")
    if args.month:
        print(f"rows dropped by month filter: {dropped_month}")
    print(f"distinct header layouts: {len(header_variants)}")
    if len(header_variants) > 1:
        for i, (h, names) in enumerate(header_variants.items(), 1):
            print(f"   layout {i}: {len(names)} file(s) -> {', '.join(names[:5])}")
    print(f"tidy: {args.out}   summary: {args.summary}")

    if args.parquet:
        try:
            import pyarrow.csv as pv
            import pyarrow.parquet as pq
            table = pv.read_csv(args.out)
            pq.write_table(table, args.parquet)
            print(f"parquet: {args.parquet}")
        except ImportError:
            print("pyarrow not installed; parquet skipped")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        sys.exit(1)
