#!/usr/bin/env python3
"""
rule605_weighted_summary.py (v1)

LotSizeFlag and OrderType distributions per reporter from the tidy detailed-report
table written by rule605_load_v2.py (header line of the files + source_file),
computed two ways:
  rec   share of records
  qtyw  share of the weight column (default CvrdOrderExctdQty)

Weight values: blank or non-numeric -> missing; negative -> excluded. Missing and
excluded values add 0 to the weight sums; their row counts are reported.

Outputs (any subset)
  --long   one row per (key type, key, dimension, category): n_records, rec_share,
           weight_sum, qtyw_share; key type is ric or source_file
  --wide   one row per RIC: counts, weight totals, QC counts, qtyw shares
  --md     the per-RIC qtyw shares as two markdown tables
  --qc     JSON with the input checksum and all QC counts
  --summary-in / --summary-out
           copy of summary_202608.csv with the LotSizeFlag:* / OrderType:* columns
           replaced by qtyw:* columns computed per source_file. The record shares
           recomputed here are compared with the replaced columns, which
           rule605_load_v2.py rounds to 6 decimals (tolerance 1e-6).

Reads .csv, .csv.gz, or .parquet (parquet needs pyarrow).
Exit codes: 0 done; 1 input or usage error.
"""

import argparse
import collections
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys

TOOL = "rule605_weighted_summary v1"
DIMS = ("LotSizeFlag", "OrderType")
# category order as listed in HANDOFF v2 section 1
LISTED = {
    "LotSizeFlag": ["FRACT", "ODD", "ROUND"],
    "OrderType": ["MXXNN", "LYNNN", "LYNYN", "LNYNN", "LNYYN", "LNNNN", "LNNYN", "MXXNY", "LYNNY", "LNNNY"],
}
MAX_PER_SYMBOL = 240  # 10 order types x 24 size/lot cells, HANDOFF v2 section 1
REC_TOL = 1e-6        # load_v2 writes record shares rounded to 6 decimals
BLANK = "(blank)"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def to_num(v):
    """Returns (value, status) with status ok, blank, nonnum or negative."""
    if v is None or isinstance(v, bool):
        return None, "blank" if v is None else "nonnum"
    if isinstance(v, (int, float)):
        if v != v:
            return None, "blank"
        x = float(v)
    else:
        s = str(v).strip()
        if s == "" or s.lower() in ("nan", "none", "null"):
            return None, "blank"
        try:
            x = float(s)
        except ValueError:
            return None, "nonnum"
    if x != x or x in (float("inf"), float("-inf")):
        return None, "nonnum"
    if x < 0:
        return None, "negative"
    return x, "ok"


def norm(v):
    s = "" if v is None else str(v).strip()
    return s if s else BLANK


def read_tidy(path, cols):
    """Returns (header, {col: list}, n_rows, ragged_rows) for the requested columns."""
    if path.endswith(".parquet"):
        try:
            import pyarrow.parquet as pq
        except ImportError:
            raise SystemExit("reading parquet needs pyarrow; pass the .csv.gz instead")
        names = pq.read_schema(path).names
        use = [c for c in cols if c in names]
        t = pq.read_table(path, columns=use)
        return names, dict((c, t.column(c).to_pylist()) for c in use), t.num_rows, 0
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        header = [h.strip() for h in next(rd)]
        idx = dict((h, i) for i, h in enumerate(header))
        use = [c for c in cols if c in idx]
        data = dict((c, []) for c in use)
        n = ragged = 0
        for row in rd:
            if not row:
                continue
            n += 1
            if len(row) != len(header):
                ragged += 1
            for c in use:
                i = idx[c]
                data[c].append(row[i] if i < len(row) else "")
    return header, data, n, ragged


class Acc(object):
    def __init__(self):
        self.n, self.w = 0, 0.0
        self.wstat = collections.Counter()
        self.dims = dict((d, collections.defaultdict(lambda: [0, 0.0])) for d in DIMS)


def shares(acc, dim, cat):
    n, w = acc.dims[dim].get(cat, (0, 0.0))
    rec = n / acc.n if acc.n else None
    qtyw = w / acc.w if acc.w > 0 else None
    return n, rec, w, qtyw


def pct(x):
    if x is None:
        return "n/a"
    if x == 0:
        return "0"
    if x == 1:
        return "100%"
    if x < 0.0001:
        return "<0.01%"
    if x > 0.9999:
        return ">99.99%"
    return "%.2f%%" % (100 * x)


def fnum(x):
    return "" if x is None else "%.10g" % x


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record-share and weight-share distributions per RIC.")
    ap.add_argument("--tidy", required=True, help="tidy_YYYYMM.csv.gz or .parquet from rule605_load_v2.py")
    ap.add_argument("--weight-col", default="CvrdOrderExctdQty")
    ap.add_argument("--ric-col", default="RprtEntityCd")
    ap.add_argument("--file-col", default="source_file")
    ap.add_argument("--long", default=None)
    ap.add_argument("--wide", default=None)
    ap.add_argument("--md", default=None)
    ap.add_argument("--qc", default=None)
    ap.add_argument("--summary-in", default=None)
    ap.add_argument("--summary-out", default=None)
    args = ap.parse_args(argv)

    if bool(args.summary_in) != bool(args.summary_out):
        print("--summary-in and --summary-out go together", file=sys.stderr)
        return 1
    if args.summary_in and os.path.abspath(args.summary_in) == os.path.abspath(args.summary_out):
        print("--summary-out must differ from --summary-in", file=sys.stderr)
        return 1

    cols = [args.ric_col, args.file_col, args.weight_col, "Symbol", "OrderSize", "RptDate"] + list(DIMS)
    header, data, n_rows, ragged = read_tidy(args.tidy, cols)
    missing = [c for c in [args.ric_col, args.weight_col] + list(DIMS) if c not in data]
    if missing:
        print("columns not found in %s: %s\navailable: %s" % (args.tidy, ", ".join(missing), ", ".join(header)),
              file=sys.stderr)
        return 1
    has_file = args.file_col in data

    by_ric = collections.defaultdict(Acc)
    by_file = collections.defaultdict(Acc)
    files_of = collections.defaultdict(set)
    symbols = collections.defaultdict(set)
    rptdates = collections.defaultdict(set)
    per_symbol = collections.Counter()
    dup_keys = collections.Counter()
    zero_rows = collections.Counter()
    extra = dict((d, set()) for d in DIMS)

    col = data.get
    for i in range(n_rows):
        ric = norm(data[args.ric_col][i]).upper()
        fname = norm(data[args.file_col][i]) if has_file else ""
        w, st = to_num(data[args.weight_col][i])
        wv = w if st == "ok" else 0.0
        if st == "ok" and w == 0:
            zero_rows[ric] += 1
        cats = dict((d, norm(data[d][i])) for d in DIMS)
        for d in DIMS:
            if cats[d] not in LISTED[d]:
                extra[d].add(cats[d])
        targets = [by_ric[ric]] + ([by_file[fname]] if has_file else [])
        for acc in targets:
            acc.n += 1
            acc.w += wv
            acc.wstat[st] += 1
            for d in DIMS:
                cell = acc.dims[d][cats[d]]
                cell[0] += 1
                cell[1] += wv
        if has_file:
            files_of[ric].add(fname)
        sym = norm(col("Symbol")[i]) if col("Symbol") is not None else ""
        symbols[ric].add(sym)
        if col("RptDate") is not None:
            rptdates[ric].add(norm(col("RptDate")[i]))
        per_symbol[(ric, sym)] += 1
        osize = norm(col("OrderSize")[i]) if col("OrderSize") is not None else ""
        dup_keys[(ric, sym, cats["LotSizeFlag"], osize, cats["OrderType"])] += 1

    dup_rows = collections.Counter()
    for k, c in dup_keys.items():
        if c > 1:
            dup_rows[k[0]] += c - 1
    over = collections.Counter()
    for (ric, _), c in per_symbol.items():
        if c > MAX_PER_SYMBOL:
            over[ric] += 1

    order = dict((d, LISTED[d] + sorted(extra[d])) for d in DIMS)
    qcols = ["qtyw:%s:%s" % (d, c) for d in DIMS for c in order[d]]
    rics = sorted(by_ric)

    qc = {"tool": TOOL, "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
          "tidy": os.path.abspath(args.tidy), "tidy_sha256": sha256_file(args.tidy),
          "rows": n_rows, "ragged_rows": ragged, "weight_col": args.weight_col,
          "unlisted_codes": dict((d, sorted(extra[d])) for d in DIMS), "per_ric": {}}
    wide_rows = []
    for ric in rics:
        a = by_ric[ric]
        sums = dict((d, sum(shares(a, d, c)[3] or 0.0 for c in order[d])) for d in DIMS)
        r = {"ric": ric, "source_files": ";".join(sorted(files_of[ric])), "n_records": a.n,
             "n_symbols": len(symbols[ric]), "rptdates": ";".join(sorted(rptdates[ric])),
             "weight_sum": fnum(a.w), "weight_blank": a.wstat["blank"], "weight_nonnum": a.wstat["nonnum"],
             "weight_negative": a.wstat["negative"], "weight_zero_rows": zero_rows[ric],
             "dup_key_rows": dup_rows[ric], "symbols_over_%d" % MAX_PER_SYMBOL: over[ric]}
        for d in DIMS:
            for c in order[d]:
                r["qtyw:%s:%s" % (d, c)] = fnum(shares(a, d, c)[3])
        wide_rows.append(r)
        qc["per_ric"][ric] = dict((k, r[k]) for k in r if not k.startswith("qtyw:"))
        qc["per_ric"][ric]["qtyw_sum_check"] = dict((d, round(sums[d], 12)) for d in DIMS)

    if args.wide:
        fields = ["ric", "source_files", "n_records", "n_symbols", "rptdates", "weight_sum", "weight_blank",
                  "weight_nonnum", "weight_negative", "weight_zero_rows", "dup_key_rows",
                  "symbols_over_%d" % MAX_PER_SYMBOL] + qcols
        with open(args.wide, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(wide_rows)

    if args.long:
        with open(args.long, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["key_type", "key", "dimension", "category", "n_records", "rec_share",
                        "weight_sum", "qtyw_share"])
            for ktype, table in (("ric", by_ric), ("source_file", by_file)):
                for key in sorted(table):
                    for d in DIMS:
                        for c in order[d]:
                            n, rec, wsum, qtyw = shares(table[key], d, c)
                            w.writerow([ktype, key, d, c, n, fnum(rec), fnum(wsum), fnum(qtyw)])

    if args.md:
        L = ["# LotSizeFlag / OrderType 分布（按 %s 加权）" % args.weight_col, "",
             "- 输入：`%s`（sha256 `%s`，%d 行）" % (os.path.basename(args.tidy), qc["tidy_sha256"], n_rows),
             "- 生成：%s，%s" % (qc["generated_utc"], TOOL),
             "- 口径：每个 RIC 内，某类别的 %s 之和 / 该 RIC 的 %s 之和；空白、非数值、负值行计入记录数，"
             "权重记 0，行数见 QC 列" % (args.weight_col, args.weight_col),
             "- OrderType 保留原码", ""]
        L += ["## 表 1  LotSizeFlag", "",
              "| RIC | 记录数 | %s 合计 | 权重空白/非数值/负值行 | %s |" % (
                  args.weight_col, " | ".join(order["LotSizeFlag"])),
              "|---|---:|---:|---:|%s" % ("---:|" * len(order["LotSizeFlag"]))]
        for ric in rics:
            a = by_ric[ric]
            L.append("| %s | %d | %s | %d/%d/%d | %s |" % (
                ric, a.n, "{:,.0f}".format(a.w), a.wstat["blank"], a.wstat["nonnum"], a.wstat["negative"],
                " | ".join(pct(shares(a, "LotSizeFlag", c)[3]) for c in order["LotSizeFlag"])))
        L += ["", "## 表 2  OrderType", "",
              "| RIC | %s |" % " | ".join(order["OrderType"]),
              "|---|%s" % ("---:|" * len(order["OrderType"]))]
        for ric in rics:
            a = by_ric[ric]
            L.append("| %s | %s |" % (ric, " | ".join(pct(shares(a, "OrderType", c)[3])
                                                      for c in order["OrderType"])))
        with open(args.md, "w", encoding="utf-8") as fh:
            fh.write("\n".join(L) + "\n")

    if args.summary_in:
        with open(args.summary_in, newline="", encoding="utf-8-sig") as fh:
            rd = csv.DictReader(fh)
            sfields = list(rd.fieldnames or [])
            srows = list(rd)
        share_cols = [c for c in sfields if re.match(r"^(LotSizeFlag|OrderType):", c)]
        fkey = "file" if "file" in sfields else None
        if not fkey or not has_file:
            print("summary check needs a 'file' column in the summary and %s in the tidy table" % args.file_col,
                  file=sys.stderr)
            return 1
        compared, max_diff, above, not_found = 0, 0.0, [], []
        out_rows = []
        for r in srows:
            fname = (r.get(fkey) or "").strip()
            acc = by_file.get(fname)
            if acc is None:
                not_found.append(fname)
            o = dict((k, v) for k, v in r.items() if k not in share_cols)
            for c in share_cols:
                d, cat = c.split(":", 1)
                given = float(r[c]) if (r.get(c) or "").strip() else 0.0
                mine = shares(acc, d, cat)[1] if acc is not None else None
                if mine is not None:
                    diff = abs(given - mine)
                    compared += 1
                    max_diff = max(max_diff, diff)
                    if diff > REC_TOL:
                        above.append([fname, c, given, mine])
            for d in DIMS:
                for cat in order[d]:
                    o["qtyw:%s:%s" % (d, cat)] = fnum(shares(acc, d, cat)[3]) if acc is not None else ""
            out_rows.append(o)
        ofields = [f for f in sfields if f not in share_cols] + qcols
        with open(args.summary_out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=ofields)
            w.writeheader()
            w.writerows(out_rows)
        tidy_files = set(by_file)
        qc["summary_check"] = {"summary_in": os.path.abspath(args.summary_in), "values_compared": compared,
                               "max_abs_diff": max_diff, "tolerance": REC_TOL, "above_tolerance": above[:50],
                               "n_above_tolerance": len(above), "summary_files_not_in_tidy": not_found,
                               "tidy_files_not_in_summary": sorted(tidy_files - set(
                                   (r.get(fkey) or "").strip() for r in srows))}

    if args.qc:
        with open(args.qc, "w", encoding="utf-8") as fh:
            json.dump(qc, fh, indent=2, ensure_ascii=False)

    print("rows: %d   ragged rows: %d   RICs: %d   source files: %d" % (n_rows, ragged, len(rics), len(by_file)))
    print("codes not in the HANDOFF list: %s" % (", ".join("%s=%s" % (d, sorted(extra[d])) for d in DIMS if extra[d])
                                         or "none"))
    print("%-5s %9s %16s %6s %6s %6s %6s %5s %5s" % ("RIC", "records", "weight_sum", "blank", "nonnum",
                                                    "neg", "zero", "dup", ">240"))
    for r in wide_rows:
        print("%-5s %9d %16s %6d %6d %6d %6d %5d %5d" % (
            r["ric"], r["n_records"], r["weight_sum"], r["weight_blank"], r["weight_nonnum"],
            r["weight_negative"], r["weight_zero_rows"], r["dup_key_rows"], r["symbols_over_%d" % MAX_PER_SYMBOL]))
    if "summary_check" in qc:
        s = qc["summary_check"]
        print("record-share check vs %s: %d values, max |diff| %.3g, above %.0e: %d, summary files not in tidy: %d"
              % (os.path.basename(args.summary_in), s["values_compared"], s["max_abs_diff"], REC_TOL,
                 s["n_above_tolerance"], len(s["summary_files_not_in_tidy"])))
    for p in (args.wide, args.long, args.md, args.qc, args.summary_out):
        if p:
            print("wrote %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
