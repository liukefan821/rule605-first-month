#!/usr/bin/env python3
"""
rule605_followup_checks.py (v1)

Two follow-up checks on the Parquet files written by rule605_load_v3 (v1.1).
The input files are opened read-only.

Scale of the ratio fields (market and marketable limit orders, MXXNN and LYNNN)
  Rows with E + W > 0, where E = CvrdOrderExctdQty and W = CvrdOrderExctdAwayQty.
  r_eq   AvgEFQPct / (AvgEffctvSprd / ExctdOrderAvgQuotSprd)
         rows with ExctdOrderAvgQuotSprd > 0 and |AvgEffctvSprd| > 0
  r_eff  AvgEffctvSprdPct / (AvgEffctvSprd / ExctdOrderMidPtAvg)
         rows with ExctdOrderMidPtAvg > 0 and |AvgEffctvSprd| > 0
  Exhibit A writes both fields as decimal fractions (10% as 0.1). Field 36 is
  defined as the average effective spread divided by the average quoted spread.
  Field 35 is an average percentage spread, so r_eff need not be 1 row by row.
  The median over rows is reported: near 1 for a field stored as a fraction,
  near 100 for a field stored in percent.

Executed shares above covered shares (all order types)
  Rows where E + W > CvrdOrderQty by more than 1e-4 + 1e-6 * max(|x|, |y|), the
  tolerance of rule605_tables. excess = E + W - CvrdOrderQty.
  Reported per RIC: number of rows, quantiles of the excess, rows with an excess
  below 1 share, rows with max(E, W) <= CvrdOrderQty, and, over all rows with
  W > 0, rows with W <= E and rows with W = E.

Outputs in --out-dir: followup_scale.csv, followup_excess.csv, followup_run.json
Exit codes: 0 done; 1 input or usage error
"""

import argparse
import csv
import datetime as dt
import json
import os
import sys

try:
    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq
except ImportError:  # reported in main()
    np = None

TOOL = "rule605_followup_checks v1"
EXEC_TYPES = ("MXXNN", "LYNNN")
COLS = ["OrderType", "RptDate", "CvrdOrderQty", "CvrdOrderExctdQty", "CvrdOrderExctdAwayQty", "ExctdOrderMidPtAvg",
        "ExctdOrderAvgQuotSprd", "AvgEffctvSprd", "AvgEffctvSprdPct", "AvgEFQPct"]


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_csv(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def q(v, p):
    return "%.6g" % np.percentile(v, p) if len(v) else ""


def check(path, month):
    t = pq.read_table(path, columns=COLS)
    num = dict((c, np.asarray(t.column(c).to_numpy(zero_copy_only=False), dtype=float)) for c in COLS[2:])
    otype = np.array([(x or "").strip().upper() for x in t.column("OrderType").to_pylist()], dtype=object)
    inm = np.array([(x or "").strip() == month for x in t.column("RptDate").to_pylist()], dtype=bool)
    Q, E, W = num["CvrdOrderQty"], num["CvrdOrderExctdQty"], num["CvrdOrderExctdAwayQty"]
    x = E + W
    with np.errstate(divide="ignore", invalid="ignore"):
        mk = inm & np.isin(otype, EXEC_TYPES) & (np.nan_to_num(E) + np.nan_to_num(W) > 0)
        eff = num["AvgEffctvSprd"]
        qs, mid = num["ExctdOrderAvgQuotSprd"], num["ExctdOrderMidPtAvg"]
        r_eq = (num["AvgEFQPct"] / (eff / qs))[mk & (qs > 0) & (np.abs(eff) > 0)]
        r_eff = (num["AvgEffctvSprdPct"] / (eff / mid))[mk & (mid > 0) & (np.abs(eff) > 0)]
        r_eq, r_eff = r_eq[np.isfinite(r_eq)], r_eff[np.isfinite(r_eff)]
        ok = inm & np.isfinite(x) & np.isfinite(Q)
        v = ok & (x > Q + 1e-4 + 1e-6 * np.maximum(np.abs(x), np.abs(Q)))
        w = ok & (W > 0)
    exc = (x - Q)[v]
    scale = {"rows": int(mk.sum()), "n_eq": len(r_eq), "r_eq_median": q(r_eq, 50), "r_eq_p25": q(r_eq, 25),
             "r_eq_p75": q(r_eq, 75), "n_eff": len(r_eff), "r_eff_median": q(r_eff, 50), "r_eff_p25": q(r_eff, 25),
             "r_eff_p75": q(r_eff, 75)}
    excess = {"rows": int(ok.sum()), "rows_excess": int(v.sum()), "excess_median": q(exc, 50), "excess_p90": q(exc, 90),
              "excess_max": q(exc, 100), "excess_sum": "%.6g" % exc.sum() if len(exc) else "",
              "rows_excess_lt_1": int((exc < 1).sum()),
              "rows_excess_each_within": int((v & (np.maximum(E, W) <= Q * (1 + 1e-6) + 1e-4)).sum()),
              "rows_away": int(w.sum()), "rows_away_le_at": int((w & (W <= E * (1 + 1e-6) + 1e-4)).sum()),
              "rows_away_eq_at": int((w & (np.abs(W - E) <= 1e-4 + 1e-6 * np.abs(E))).sum())}
    return scale, excess


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scale and excess checks on loaded Rule 605 detailed reports.")
    ap.add_argument("--load-dir", required=True, help="rule605_load_v3 output (members.csv, parquet/)")
    ap.add_argument("--month", required=True, help="YYYYMM")
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args(argv)
    if np is None:
        return fail("numpy and pyarrow are required")
    members = os.path.join(args.load_dir, "members.csv")
    if not os.path.exists(members):
        return fail("missing %s" % members)
    if os.path.isdir(args.out_dir) and os.listdir(args.out_dir):
        return fail("out-dir is not empty: %s" % args.out_dir)
    with open(members, newline="", encoding="utf-8") as fh:
        streams = [m for m in csv.DictReader(fh) if m.get("parquet")]
    started = utc_now()
    scale, excess = [], []
    skipped = [m["id"] for m in streams if ";" in m["ric_attr"]]
    for m in streams:
        if ";" in m["ric_attr"]:
            continue
        s, e = check(os.path.join(args.load_dir, m["parquet"]), args.month)
        scale.append(dict(ric=m["ric_attr"], **s))
        excess.append(dict(ric=m["ric_attr"], **e))
    if not scale:
        return fail("no loaded streams in %s" % members)
    os.makedirs(args.out_dir, exist_ok=True)
    write_csv(os.path.join(args.out_dir, "followup_scale.csv"), scale, list(scale[0]))
    write_csv(os.path.join(args.out_dir, "followup_excess.csv"), excess, list(excess[0]))
    off_eq = [s for s in scale if s["r_eq_median"] and not 0.5 <= float(s["r_eq_median"]) <= 2]
    off_eff = [s for s in scale if s["r_eff_median"] and not 0.5 <= float(s["r_eff_median"]) <= 2]
    run = {"tool": TOOL, "month": args.month, "python": sys.version.split()[0], "numpy": np.__version__,
           "pyarrow": pa.__version__, "started_utc": started, "finished_utc": utc_now(), "streams": len(scale),
           "streams_skipped_shared": skipped, "rows": sum(e["rows"] for e in excess),
           "rows_excess": sum(e["rows_excess"] for e in excess)}
    with open(os.path.join(args.out_dir, "followup_run.json"), "w", encoding="utf-8") as fh:
        json.dump(run, fh, indent=2)
    print("streams %d   skipped (shared) %d   rows %d   rows with excess %d in %d RICs"
          % (len(scale), len(skipped), run["rows"], run["rows_excess"], sum(1 for e in excess if e["rows_excess"])))
    print("\nAvgEFQPct: median ratio outside [0.5, 2]")
    for s in off_eq:
        print("  %s n=%d median=%s [%s, %s]" % (s["ric"], s["n_eq"], s["r_eq_median"], s["r_eq_p25"], s["r_eq_p75"]))
    print("AvgEffctvSprdPct: median ratio outside [0.5, 2]")
    for s in off_eff:
        print("  %s n=%d median=%s [%s, %s]" % (s["ric"], s["n_eff"], s["r_eff_median"], s["r_eff_p25"], s["r_eff_p75"]))
    print("\nric rows excess median p90 max lt1 each_within | away away<=at away=at")
    for e in sorted(excess, key=lambda e: -e["rows_excess"]):
        if e["rows_excess"]:
            print(" ".join(str(e[k]) for k in ("ric", "rows", "rows_excess", "excess_median", "excess_p90", "excess_max",
                                               "rows_excess_lt_1", "rows_excess_each_within")),
                  "|", e["rows_away"], e["rows_away_le_at"], e["rows_away_eq_at"])
    print("\nwrote %s" % args.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
