#!/usr/bin/env python3
"""
rule605_tables.py (v1)

Tables for one report month, built from the outputs of rule605_load_v3 (v1.1,
run with --manifest) and rule605_snapshot.

Inputs
  --load-dir     loader output: members.csv, ric_outcomes.csv, parquet/
  --manifest     snapshot manifest.csv (ric, url; rtype used when present)
  --prev         CSV ric,status from an earlier observation (optional); the
                 statuses in --prev-listed count as "own files listed"
  --timeliness   CSV ric,class (optional); class before_deadline counts as
                 Last-Modified evidence of a listing before the deadline
  --month        YYYYMM

Row attribution
  Rows of a stream attributed to one RIC belong to that RIC. Rows of a stream
  attributed to several RICs are assigned by RprtEntityCd (a leading T is
  removed from five-letter codes); rows whose code matches none are counted
  as unmatched and left out. When a RIC receives rows from more than one
  stream, the stream with the most rows for that RIC is used and the others
  are listed in multi_stream.csv. Rows whose RptDate differs from --month are
  left out and counted. OrderSize values such as "1000.0" are read as "1000".

Exhibit A to the Rule 605 NMS Plan (34-103939 appendix) as used here
  signed fields        22-31, 34, 35, 36 ("Values may be positive or negative");
                       other numeric fields are tested for negative values
  whole-number fields  8, 52 ("Values may only be whole numbers")
  order-type groups    fields 8-32 all ten order types; 33-51 MXXNN LYNNN LYNYN
                       LNYNN LNYYN MXXNY LYNNY; 52-55 LNYNN LNYYN LNNNN LNNYN LNNNY
  DsgntParticipant     A Z Y B M C J K Q T N P X V L H U G

Relations tested per row (tolerance 1e-4 + 1e-6 * max(|x|, |y|))
  I1  FilledOrderCnt <= CvrdOrderCnt                     rows of the 52-55 group
  I2  RegExctdOrderOnXchngQty <= RegExctdOrderQty        rows of the 52-55 group
  I3  E + W <= CvrdOrderQty                              all rows
  I4  E + W + CvrdOrderCnclQty <= CvrdOrderQty           all rows
  with E = CvrdOrderExctdQty and W = CvrdOrderExctdAwayQty.
  P1  sum of fields 14-21                                all rows
  P2  fields 37 + 40 + 42                                rows of the 33-51 group
  P3  fields 45 + 47 + 48                                rows of the 33-51 group
  Each P sum is compared with E and with E + W; rows with W > 1e-4
  discriminate between the two. Per RIC, a reference is assigned when at least
  95% of discriminating rows match it.

Fill
  Fields 8-13 and 52-54: rows of the field's order-type group with
  CvrdOrderCnt > 0 or CvrdOrderQty > 0. Fields 14-51 and 55: rows of the
  group with E > 0 ("at") or with E <= 0 and W > 0 ("away only").
  Values in rows of order types outside the group are counted separately.

Composition and execution statistics
  Notional shares use CvrdOrderSize. Execution statistics use order types
  MXXNN and LYNNN; AvgEFQPct and AvgEffctvSprdPct are averaged with weights
  E + W; the price-improvement share is field 37 / (37 + 40 + 42).

Cross-RIC identical rows
  Rows are hashed on Symbol, LotSizeFlag, OrderSize, OrderType and fields
  8-55 (RprtEntityCd, DsgntParticipant and RptDate excluded); rows with fields
  8-13 all empty or zero are not hashed. Pooled notional shares are reported
  with all rows and with each repeated row counted once.

Manual check list
  manual_check.csv lists every RIC whose outcome is not data, zero_header_only
  or zero_notice, with the registered URL and empty columns checked_utc,
  result, file_url, note. Values for result: at_registered_url, one_click,
  elsewhere, not_found, page_unavailable.

Outputs in --out-dir: t1_access.csv, t1_access_by_host.csv, t2_files.csv,
t3_values.csv, t4_relations.csv, t5_fill.csv, t5_fill_summary.csv,
t6_composition.csv, t6_composition_summary.csv, t7_execution.csv,
t7_execution_summary.csv, overlap_pairs.csv, multi_stream.csv, manual_check.csv,
tables.md, run.json

Exit codes: 0 done; 1 input or usage error
"""

import argparse
import collections
import csv
import datetime as dt
import json
import os
import re
import sys
from urllib.parse import urlsplit

try:
    import numpy as np
    import pandas as pd
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
except ImportError:  # reported in main()
    np = None

TOOL = "rule605_tables v1"
EXA = """DsgntParticipant RprtEntityCd RptDate Symbol LotSizeFlag OrderSize OrderType CvrdOrderCnt
CvrdOrderSize CvrdOrderQty CvrdOrderCnclQty CvrdOrderExctdQty CvrdOrderExctdAwayQty
CvrdOrderQtyto100microsec CvrdOrderQtyto1millisec CvrdOrderQtyto10millisec CvrdOrderQtyto1sec
CvrdOrderQtyto10sec CvrdOrderQtyto30sec CvrdOrderQtyto5min CvrdOrderQtyOthr AvgRealSprd50millisec
AvgRealSprdPct50millisec AvgRealSprd1sec AvgRealSprdPct1sec AvgRealSprd15sec AvgRealSprdPct15sec
AvgRealSprd1min AvgRealSprdPct1min AvgRealSprd5min AvgRealSprdPct5min ExctdOrderMidPtAvg
ExctdOrderAvgQuotSprd AvgEffctvSprd AvgEffctvSprdPct AvgEFQPct ExctdPIOrdersQty
ExctdPIOrdWghtdAvgAmtPerShare ExctdPIOrdWghtdAvgTime ExctdOrderAtQuotQty ExctdAtQuotOrdWghtdAvgTime
ExctdOrderOutQuotQty ExctdOutQuotOrdWghtdAvgAmt ExctdOutQuotOrdWghtdAvgTime ExctdPIOrderRltvBestPrQty
ExctdPIOrderRltvBestPrWghtdAvg ExctdOrderAtBestPrQty ExctdOrderOutBestPrQty
ExctdOrderOutBestPrWghtdAvgAmt ExctdOrderSizeBnchmrkQty ExctdSIOutsizedQty FilledOrderCnt
RegExctdOrderQty RegExctdOrderOnXchngQty FilledOrderWghtdAvgTime""".split()
FNUM = dict((f, i + 1) for i, f in enumerate(EXA))
NUMERIC = EXA[7:]
SIGNED = set(EXA[21:31] + EXA[33:36])
WHOLE = ("CvrdOrderCnt", "FilledOrderCnt")
TYPES = ["MXXNN", "LYNNN", "LYNYN", "LNYNN", "LNYYN", "LNNNN", "LNNYN", "MXXNY", "LYNNY", "LNNNY"]
LOTS = ["FRACT", "ODD", "ROUND"]
G_MKT = {"MXXNN", "LYNNN", "LYNYN", "LNYNN", "LNYYN", "MXXNY", "LYNNY"}
G_LIM = {"LNYNN", "LNYYN", "LNNNN", "LNNYN", "LNNNY"}
APPLIES = dict([(f, set(TYPES)) for f in EXA[7:32]] + [(f, G_MKT) for f in EXA[32:51]]
               + [(f, G_LIM) for f in EXA[51:55]])
FIELD_GROUP = dict([(f, "all") for f in EXA[7:32]] + [(f, "mkt") for f in EXA[32:51]]
                   + [(f, "lim") for f in EXA[51:55]])
COVER_FIELDS = set(EXA[7:13] + EXA[51:54])
DSGNT = set("AZYBMCJKQTNPXVLHUG")
BUCKETS = EXA[13:21]
QUOTE = ["ExctdPIOrdersQty", "ExctdOrderAtQuotQty", "ExctdOrderOutQuotQty"]
BEST = ["ExctdPIOrderRltvBestPrQty", "ExctdOrderAtBestPrQty", "ExctdOrderOutBestPrQty"]
EXEC_TYPES = ("MXXNN", "LYNNN")
NUM_RE = r"^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$"
DETAILED = ("detailed", "detailed_nohdr")
OWN = ["data", "zero_header_only", "zero_notice", "summary_only", "nonstandard", "not_retrieved"]
PAGE_NO_OWN = ("no_month_files", "no_file_links", "other_ric_only", "unattributed", "registered_pdf",
               "registered_file", "own_mention")
TYPE_ORDER = ["Broker-Dealer", "OTC Market Maker", "ATS", "Single Dealer Trading System", "Exchange Market Maker"]
HOSTS = {"s3.com": "s3.com", "vista-one-solutions.com": "vista-one-solutions.com", "karngroup.com": "karngroup.com",
         "bestxstats.com": "bestxstats.com/bxstech.com", "bxstech.com": "bestxstats.com/bxstech.com",
         "abelnoser.com": "abelnoser.com", "fisglobal.com": "fisglobal.com"}
PREV_LISTED = "own_fetched,own_listed_fetch_failed,own_file"
SHARE_RULE = 0.95  # share of discriminating rows for assigning a reference


def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        return list(rd.fieldnames or []), list(rd)


def write_csv(path, rows, fields=None):
    fields = fields or (list(rows[0].keys()) if rows else ["empty"])
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def host_group(url):
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        host = ""
    if not host:
        return "(no url)"
    dom = ".".join(host.split(".")[-2:])
    return HOSTS.get(dom, "other domains")


def type_key(t):
    return (TYPE_ORDER.index(t) if t in TYPE_ORDER else len(TYPE_ORDER), t)


def pct(k, n, digits=1):
    return ("%d (%." + str(digits) + "f%%)") % (k, 100.0 * k / n) if n else str(k)


def fnum(x, scale=1.0, digits=2):
    if x is None or (isinstance(x, float) and x != x):
        return "-"
    return ("%." + str(digits) + "f") % (x * scale)


def quantiles(vals):
    v = np.array([x for x in vals if x == x], dtype=float)
    if not len(v):
        return float("nan"), float("nan"), float("nan"), 0
    return float(np.median(v)), float(np.percentile(v, 25)), float(np.percentile(v, 75)), len(v)


def map_code(code, attr):
    c = (code or "").strip().upper()
    if c in attr:
        return c
    if len(c) == 5 and c[0] == "T" and c[1:] in attr:
        return c[1:]
    return None


def md_table(headers, rows, right=None):
    right = right or set(range(1, len(headers)))
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join("---:" if i in right else "---" for i in range(len(headers))) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


# ---------------------------------------------------------------- reading

def load_stream(path):
    t = pq.read_table(path)

    def s(col):
        return pc.utf8_trim_whitespace(pc.cast(t.column(col), pa.string()))

    raw = s("OrderSize")
    num = pc.cast(pc.if_else(pc.match_substring_regex(raw, NUM_RE), raw, pa.scalar(None, pa.string())),
                  pa.float64())
    integral = pc.fill_null(pc.equal(num, pc.round(num)), False)
    as_int = pc.cast(pc.cast(pc.if_else(integral, num, pa.scalar(None, pa.float64())), pa.int64()), pa.string())
    cols = {"Symbol": s("Symbol"), "lot": pc.utf8_upper(s("LotSizeFlag")), "otype": pc.utf8_upper(s("OrderType")),
            "dp": pc.utf8_upper(s("DsgntParticipant")), "code": pc.utf8_upper(s("RprtEntityCd")),
            "rptdate": s("RptDate"), "size": pc.if_else(integral, as_int, raw)}
    for f in NUMERIC:
        cols[f] = t.column(f)
    return pa.table(cols).to_pandas(strings_to_categorical=True)


# ---------------------------------------------------------------- per-RIC analysis

def tolerance(a, b):
    return 1e-4 + 1e-6 * np.maximum(np.abs(a), np.abs(b))


def leq(x, y, mask):
    m = mask & x.notna() & y.notna()
    if not m.any():
        return 0, 0
    xv, yv = x[m].to_numpy(dtype=float), y[m].to_numpy(dtype=float)
    return int(m.sum()), int((xv > yv + tolerance(xv, yv)).sum())


def partition(d, comps, mask):
    E, W = d["CvrdOrderExctdQty"], d["CvrdOrderExctdAwayQty"]
    m = mask & E.notna() & W.notna()
    for c in comps:
        m &= d[c].notna()
    res = {"n_test": int(m.sum()), "n_match": 0, "n_disc": 0, "n_disc_E": 0, "n_disc_EW": 0, "n_disc_none": 0,
           "reference": "not testable"}
    if not m.any():
        return res
    S = sum(d.loc[m, c].to_numpy(dtype=float) for c in comps)
    e, w = E[m].to_numpy(dtype=float), W[m].to_numpy(dtype=float)
    t = e + w
    mE = np.abs(S - e) <= tolerance(S, e)
    mT = np.abs(S - t) <= tolerance(S, t)
    disc = w > 1e-4
    res.update(n_match=int((mE | mT).sum()), n_disc=int(disc.sum()), n_disc_E=int((disc & mE).sum()),
               n_disc_EW=int((disc & mT).sum()), n_disc_none=int((disc & ~mE & ~mT).sum()))
    if res["n_disc"] == 0:
        res["reference"] = "no away executions"
    elif res["n_disc_E"] >= SHARE_RULE * res["n_disc"]:
        res["reference"] = "E"
    elif res["n_disc_EW"] >= SHARE_RULE * res["n_disc"]:
        res["reference"] = "E+W"
    else:
        res["reference"] = "neither"
    return res


def analyze(ric, d):
    """Per-RIC results from the rows of one RIC (pandas DataFrame from load_stream)."""
    n = len(d)
    otype = d["otype"].astype(str)
    lot = d["lot"].astype(str)
    E, W = d["CvrdOrderExctdQty"], d["CvrdOrderExctdAwayQty"]
    C, Q = d["CvrdOrderCnclQty"], d["CvrdOrderQty"]
    allrows = pd.Series(True, index=d.index)
    in_lim = otype.isin(G_LIM)
    in_mkt = otype.isin(G_MKT)
    gmask = {"all": otype.isin(TYPES), "mkt": in_mkt, "lim": in_lim}

    # values
    neg_fields, any_neg = {}, pd.Series(False, index=d.index)
    for f in NUMERIC:
        if f in SIGNED:
            continue
        m = d[f] < 0
        if m.any():
            neg_fields[f] = int(m.sum())
            any_neg |= m
    nonwhole = 0
    for f in WHOLE:
        v = d[f]
        nonwhole += int((v.notna() & (v != np.floor(v))).sum())
    out_nn, out_nz, out_fields = 0, 0, {}
    out_any = pd.Series(False, index=d.index)
    out_any_nz = pd.Series(False, index=d.index)
    for f in EXA[32:55]:
        outside = ~gmask[FIELD_GROUP[f]]
        v = d[f].notna()
        mm = outside & v
        if mm.any():
            out_fields[f] = int(mm.sum())
            out_any |= mm
            out_any_nz |= mm & (d[f] != 0)
    values = {"ric": ric, "rows": n, "rows_negative": int(any_neg.sum()),
              "negative_fields": ";".join("%d:%d" % (FNUM[f], k) for f, k in neg_fields.items()),
              "nonwhole_counts": nonwhole, "invalid_dsgnt": int((~d["dp"].astype(str).isin(DSGNT)).sum()),
              "rows_outside_group": int(out_any.sum()), "rows_outside_group_nonzero": int(out_any_nz.sum()),
              "outside_fields": ";".join("%d:%d" % (FNUM[f], k) for f, k in out_fields.items()),
              "invalid_lot": int((~lot.isin(LOTS)).sum()), "invalid_type": int((~otype.isin(TYPES)).sum())}

    # relations
    rel = {"ric": ric}
    for name, (x, y, mask) in (("I1", (d["FilledOrderCnt"], d["CvrdOrderCnt"], in_lim)),
                               ("I2", (d["RegExctdOrderOnXchngQty"], d["RegExctdOrderQty"], in_lim)),
                               ("I3", (E + W, Q, allrows)), ("I4", (E + W + C, Q, allrows))):
        rel[name + "_test"], rel[name + "_viol"] = leq(x, y, mask)
    for name, comps, mask in (("P1", BUCKETS, allrows), ("P2", QUOTE, in_mkt), ("P3", BEST, in_mkt)):
        for k, v in partition(d, comps, mask).items():
            rel["%s_%s" % (name, k)] = v

    # fill
    covered = (d["CvrdOrderCnt"] > 0) | (Q > 0)
    at = E > 0
    away = (E.fillna(0) <= 0) & (W > 0)
    fill = []
    for f in NUMERIC:
        app = gmask[FIELD_GROUP[f]]
        v = d[f].notna()
        row = {"ric": ric, "field_no": FNUM[f], "field": f}
        if f in COVER_FIELDS:
            a = app & covered
            row.update(n_app=int(a.sum()), n_fill=int((a & v).sum()))
        else:
            a1, a2 = app & at, app & away
            row.update(n_app=int((a1 | a2).sum()), n_fill=int(((a1 | a2) & v).sum()),
                       n_app_at=int(a1.sum()), n_fill_at=int((a1 & v).sum()),
                       n_app_away=int(a2.sum()), n_fill_away=int((a2 & v).sum()))
        outside = ~app & v
        row.update(n_outside=int(outside.sum()), n_outside_nonzero=int((outside & (d[f] != 0)).sum()))
        fill.append(row)

    # composition
    notional = d["CvrdOrderSize"].fillna(0.0)
    tot = float(notional.sum())
    comp = []
    for dim, col, cats in (("lot", lot, LOTS), ("type", otype, TYPES)):
        done = 0.0
        for c in cats:
            s = float(notional[col == c].sum())
            done += s
            comp.append({"ric": ric, "dim": dim, "cat": c, "notional": s, "share": s / tot if tot > 0 else ""})
        comp.append({"ric": ric, "dim": dim, "cat": "(other)", "notional": tot - done,
                     "share": (tot - done) / tot if tot > 0 else ""})

    # execution statistics
    ex = []
    wt = E.fillna(0.0) + W.fillna(0.0)
    mq = otype.isin(EXEC_TYPES)
    for lt in LOTS + ["ALL"]:
        m = mq & ((lot == lt) if lt != "ALL" else True)
        row = {"ric": ric, "lot": lt, "rows": int(m.sum()), "exec_shares": float(wt[m].sum())}
        for metric, key in (("AvgEFQPct", "eq"), ("AvgEffctvSprdPct", "effpct")):
            mm = m & d[metric].notna() & (wt > 0)
            ws = float(wt[mm].sum())
            row[key] = float((d.loc[mm, metric] * wt[mm]).sum() / ws) if ws > 0 else ""
            row[key + "_weight"] = ws
        mm = m & d[QUOTE[0]].notna() & d[QUOTE[1]].notna() & d[QUOTE[2]].notna()
        den = float(sum(d.loc[mm, c].sum() for c in QUOTE))
        row["pi_share"] = float(d.loc[mm, QUOTE[0]].sum() / den) if den > 0 else ""
        row["pi_den"] = den
        ex.append(row)

    # hashes for cross-RIC comparison
    qty = d[EXA[7:13]].fillna(0.0)
    keep = (qty != 0).any(axis=1)
    sub = d.loc[keep, ["Symbol", "lot", "size", "otype"] + NUMERIC]
    h = pd.util.hash_pandas_object(sub, index=False).to_numpy(dtype=np.uint64) if len(sub) else np.zeros(0, np.uint64)
    lot_idx = lot[keep].map(dict((c, i) for i, c in enumerate(LOTS))).fillna(len(LOTS)).to_numpy(dtype=np.int8)
    typ_idx = otype[keep].map(dict((c, i) for i, c in enumerate(TYPES))).fillna(len(TYPES)).to_numpy(dtype=np.int8)
    hashes = (h, notional[keep].to_numpy(dtype=float), lot_idx, typ_idx)
    return values, rel, fill, comp, ex, hashes


# ---------------------------------------------------------------- file-level flags

FILE_FLAGS = [
    ("name_plan_v", "file named [RIC][YYYYMM].zip holding [RIC][YYYYMM].txt, or [RIC][YYYYMM].gz (Plan V)"),
    ("t_prefix_name", "file name starts with T + RIC"),
    ("nested_zip", "detailed report inside a zip inside the zip"),
    ("uncompressed", "detailed report posted uncompressed"),
    ("comma_delimited", "detailed report comma-delimited"),
    ("no_header_row", "no header row"),
    ("trailing_delimiter", "delimiter at the end of each line"),
    ("field2_not_ric", "RprtEntityCd differs from the registered RIC"),
    ("codes_outside_lists", "LotSizeFlag / OrderSize / OrderType values outside Exhibit A lists"),
    ("over_240_per_symbol", "more than 240 records for a symbol"),
    ("duplicate_keys", "repeated symbol / size / order-type records"),
    ("other_month_rows", "rows dated another month"),
    ("malformed_rows", "rows with a field count other than 55"),
    ("header_only", "detailed report without data rows"),
    ("same_file_as_other_ric", "file content identical to another RIC's file with rows"),
    ("macos_metadata", "__MACOSX entries in the zip"),
    ("summary_csv", "summary report CSV among own files"),
    ("pdf", "PDF among own files"),
]


DEVIATION_FLAGS = ("t_prefix_name", "nested_zip", "uncompressed", "comma_delimited", "field2_not_ric",
                   "codes_outside_lists", "over_240_per_symbol", "duplicate_keys", "other_month_rows", "malformed_rows")


def file_flags(ric, ms, month, by_id):
    det = [m for m in ms if m["kind"] in DETAILED]
    if not det:
        return None
    stats = []
    for m in det:
        src = by_id.get(m.get("dup_of") or "")
        s = dict(src) if src else dict(m)
        attr = set(x for x in m["ric_attr"].split(";") if x)
        in_file = set(x for x in (s.get("rics_in_file") or "").split(";") if x)
        s["ric_mismatch"] = "yes" if in_file and not in_file <= attr else ""
        s["other_ric_source"] = bool(src and src["ric_attr"] != m["ric_attr"] and int(src.get("rows") or 0) > 0)
        s["header_only"] = m.get("header_only") or s.get("header_only")
        s["local_name"], s["member"], s["layout"], s["delimiter"] = (m["local_name"], m["member"],
                                                                     m.get("layout"), m.get("delimiter"))
        stats.append(s)
    p_zip = re.compile(r"^%s%s\.zip$" % (ric, month), re.I)
    p_gz = re.compile(r"^%s%s\.gz$" % (ric, month), re.I)
    p_txt = re.compile(r"^%s%s\.txt$" % (ric, month), re.I)

    def name_ok(s):
        member = s["member"] or ""
        if ".zip/" in member.lower():
            return False
        if p_zip.match(s["local_name"]) and member and p_txt.match(member.replace("\\", "/").rsplit("/", 1)[-1]):
            return True
        return bool(p_gz.match(s["local_name"]) and not member)

    f = {"ric": ric,
         "name_plan_v": any(name_ok(s) for s in stats),
         "t_prefix_name": any(re.match(r"^T%s%s" % (ric, month), m["local_name"], re.I) for m in ms),
         "nested_zip": any(".zip/" in (s["member"] or "").lower() for s in stats),
         "uncompressed": any(not s["member"] and not s["local_name"].lower().endswith(".gz") for s in stats),
         "comma_delimited": any(s.get("delimiter") == "," for s in stats),
         "no_header_row": any("no_header" in (s.get("layout") or "") for s in stats),
         "trailing_delimiter": any("trailing_delimiter" in (s.get("layout") or "") for s in stats),
         "field2_not_ric": any(s.get("ric_mismatch") == "yes" for s in stats),
         "codes_outside_lists": any(s.get("unlisted_codes") for s in stats),
         "over_240_per_symbol": any(int(s.get("symbols_over_240") or 0) > 0 for s in stats),
         "duplicate_keys": any(int(s.get("dup_key_rows") or 0) > 0 for s in stats),
         "other_month_rows": any(int(s.get("other_month_rows") or 0) > 0 for s in stats),
         "malformed_rows": any(int(s.get("bad_rows") or 0) > 0 for s in stats),
         "header_only": all(s.get("header_only") == "yes" for s in stats),
         "same_file_as_other_ric": any(s["other_ric_source"] for s in stats),
         "macos_metadata": any(m["kind"] == "macos_metadata" for m in ms),
         "summary_csv": any(m["kind"] == "summary" for m in ms),
         "pdf": any(m["kind"] == "pdf" for m in ms)}
    f["any_deviation"] = (not f["name_plan_v"]) or any(f[k] for k in DEVIATION_FLAGS)
    return f


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="Tables for one month of Rule 605 detailed reports.")
    ap.add_argument("--load-dir", required=True)
    ap.add_argument("--manifest", required=True, help="snapshot manifest.csv (ric, url, rtype)")
    ap.add_argument("--prev", default=None, help="CSV ric,status of an earlier observation")
    ap.add_argument("--prev-listed", default=PREV_LISTED, help="statuses of --prev counted as listed")
    ap.add_argument("--prev-label", default="prev")
    ap.add_argument("--timeliness", default=None, help="CSV ric,class")
    ap.add_argument("--now-label", default="snapshot")
    ap.add_argument("--month", required=True, help="YYYYMM")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--force", action="store_true", help="allow a non-empty --out-dir")
    args = ap.parse_args(argv)

    if np is None:
        return fail("numpy, pandas and pyarrow are required")
    if not re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", args.month):
        return fail("--month must be YYYYMM")
    if os.path.isdir(args.out_dir) and os.listdir(args.out_dir) and not args.force:
        return fail("out-dir is not empty: %s (choose a new directory or pass --force)" % args.out_dir)
    paths = {"members": os.path.join(args.load_dir, "members.csv"),
             "outcomes": os.path.join(args.load_dir, "ric_outcomes.csv")}
    for k, p in paths.items():
        if not os.path.exists(p):
            return fail("missing %s (run rule605_load_v3 v1.1 with --manifest)" % p)
    os.makedirs(args.out_dir, exist_ok=True)
    started = utc_now()

    _, members = read_csv(paths["members"])
    _, outcomes = read_csv(paths["outcomes"])
    mf, mrows = read_csv(args.manifest)
    if "ric" not in mf or "url" not in mf:
        return fail("%s needs ric and url columns" % args.manifest)
    url = dict((r["ric"].strip().upper(), r["url"].strip()) for r in mrows)
    mtype = dict((r["ric"].strip().upper(), (r.get("rtype") or "").strip()) for r in mrows)
    prev_listed = set()
    if args.prev:
        listed = set(x.strip() for x in args.prev_listed.split(",") if x.strip())
        _, prows = read_csv(args.prev)
        prev_listed = set(r["ric"].strip().upper() for r in prows if r.get("status", "").strip() in listed)
    lm_before = set()
    if args.timeliness:
        _, trows = read_csv(args.timeliness)
        lm_before = set(r["ric"].strip().upper() for r in trows if r.get("class", "").strip() == "before_deadline")

    by_ric = collections.defaultdict(list)
    by_id = {}
    for m in members:
        for r in m["ric_attr"].split(";"):
            if r:
                by_ric[r].append(m)
        if m.get("id") and m.get("parquet"):
            by_id[m["id"]] = m
    for m in members:
        if m.get("id") and m["id"] not in by_id and m["kind"] in DETAILED and not m.get("dup_of"):
            by_id[m["id"]] = m

    info = collections.OrderedDict()
    for r in outcomes:
        ric = r["ric"].strip().upper()
        o = r["outcome"].strip()
        if o == "zero_orders":
            o = ("zero_header_only" if any(m["kind"] in DETAILED and m.get("header_only") == "yes"
                                           for m in by_ric[ric]) else "zero_notice")
        info[ric] = {"rtype": (r.get("rtype") or mtype.get(ric) or "(none)").strip() or "(none)", "outcome": o,
                     "host": host_group(url.get(ric, ""))}

    # ---------------- T1 accessibility
    def group(o):
        if o in OWN:
            return o
        return "page_no_own" if o in PAGE_NO_OWN else "not_reached"

    t1_cols = ["n", "listed_prev", "listed_prev_or_lm", "listed_now"] + OWN + ["page_no_own", "not_reached"]

    def t1_row(label, rics):
        c = collections.Counter(group(info[r]["outcome"]) for r in rics)
        row = {"group": label, "n": len(rics), "listed_prev": sum(1 for r in rics if r in prev_listed),
               "listed_prev_or_lm": sum(1 for r in rics if r in prev_listed or r in lm_before),
               "listed_now": sum(c[k] for k in OWN)}
        row.update(dict((k, c[k]) for k in OWN + ["page_no_own", "not_reached"]))
        return row

    types = sorted(set(d["rtype"] for d in info.values()), key=type_key)
    t1 = [t1_row(t, [r for r, d in info.items() if d["rtype"] == t]) for t in types]
    t1.append(t1_row("All", list(info)))
    hosts = sorted(set(d["host"] for d in info.values()))
    t1h = [t1_row(h, [r for r, d in info.items() if d["host"] == h]) for h in hosts]
    write_csv(os.path.join(args.out_dir, "t1_access.csv"), t1, ["group"] + t1_cols)
    write_csv(os.path.join(args.out_dir, "t1_access_by_host.csv"), t1h, ["group"] + t1_cols)
    t1_detail = [{"ric": r, "rtype": d["rtype"], "host": d["host"], "outcome": d["outcome"],
                  "listed_prev": "yes" if r in prev_listed else "", "lm_before_deadline": "yes" if r in lm_before else ""}
                 for r, d in info.items()]
    write_csv(os.path.join(args.out_dir, "t1_access_by_ric.csv"), t1_detail)
    own_files = dict((r["ric"].strip().upper(), (r.get("own_files") or "").strip()) for r in mrows)
    order_key = dict((k, i) for i, k in enumerate(OWN + list(PAGE_NO_OWN)))
    manual = [{"ric": r, "rtype": d["rtype"], "host": d["host"], "outcome": d["outcome"], "url": url.get(r, ""),
               "own_files": own_files.get(r, ""), "checked_utc": "", "result": "", "file_url": "", "note": ""}
              for r, d in info.items() if d["outcome"] not in ("data", "zero_header_only", "zero_notice")]
    manual.sort(key=lambda m: (order_key.get(m["outcome"], len(order_key)), m["outcome"], m["ric"]))
    write_csv(os.path.join(args.out_dir, "manual_check.csv"), manual,
              ["ric", "rtype", "host", "outcome", "url", "own_files", "checked_utc", "result", "file_url", "note"])

    # ---------------- T2 file flags
    t2 = []
    for ric in info:
        f = file_flags(ric, by_ric.get(ric, []), args.month, by_id)
        if f:
            f.update(rtype=info[ric]["rtype"], host=info[ric]["host"])
            t2.append(f)
    write_csv(os.path.join(args.out_dir, "t2_files.csv"),
              [dict((k, ("yes" if v is True else "" if v is False else v)) for k, v in r.items()) for r in t2],
              ["ric", "rtype", "host"] + [k for k, _ in FILE_FLAGS] + ["any_deviation"])

    # ---------------- stream selection
    loaded = [m for m in members if m.get("parquet") and m["kind"] in DETAILED]
    ric_streams = collections.defaultdict(list)
    unmatched_rows = 0
    for i, m in enumerate(loaded):
        attr = [x for x in m["ric_attr"].split(";") if x]
        if len(attr) == 1:
            ric_streams[attr[0]].append((int(m.get("rows") or 0), i))
        else:
            codes = pq.read_table(os.path.join(args.load_dir, m["parquet"]), columns=["RprtEntityCd"]).column(0)
            cnt = collections.Counter(map_code(c, attr) for c in codes.to_pylist())
            unmatched_rows += cnt.pop(None, 0)
            for ric in attr:
                if cnt[ric]:
                    ric_streams[ric].append((cnt[ric], i))
    selected = dict((ric, max(lst)[1]) for ric, lst in ric_streams.items())
    multi = [{"ric": ric, "stream_used": loaded[selected[ric]]["id"], "stream_not_used": loaded[i]["id"],
              "rows_not_used": n} for ric, lst in sorted(ric_streams.items()) if len(lst) > 1
             for n, i in lst if i != selected[ric]]
    write_csv(os.path.join(args.out_dir, "multi_stream.csv"), multi,
              ["ric", "stream_used", "stream_not_used", "rows_not_used"])

    # ---------------- per-RIC analysis
    val_rows, rel_rows, fill_rows, comp_rows, ex_rows = [], [], [], [], []
    H, NOT, LOT, TYP, RID = [], [], [], [], []
    ric_index = dict((r, i) for i, r in enumerate(sorted(info)))
    other_month = collections.Counter()
    by_stream = collections.defaultdict(list)
    for ric, i in selected.items():
        by_stream[i].append(ric)
    for i in sorted(by_stream):
        m = loaded[i]
        d = load_stream(os.path.join(args.load_dir, m["parquet"]))
        attr = [x for x in m["ric_attr"].split(";") if x]
        if len(attr) > 1:
            cats = d["code"].cat.categories
            mapping = dict((c, map_code(c, attr) or "") for c in cats)
            owner = d["code"].astype(str).map(mapping)
        else:
            owner = pd.Series(attr[0], index=d.index)
        for ric in by_stream[i]:
            sub = d[owner == ric]
            in_month = sub["rptdate"].astype(str) == args.month
            other_month[ric] += int((~in_month).sum())
            sub = sub[in_month]
            if not len(sub):
                continue
            values, rel, fill, comp, ex, (h, notional, lot_idx, typ_idx) = analyze(ric, sub)
            values["other_month_rows_excluded"] = other_month[ric]
            val_rows.append(values)
            rel_rows.append(rel)
            fill_rows.extend(fill)
            comp_rows.extend(comp)
            ex_rows.extend(ex)
            if ric in ric_index and len(h):
                H.append(h)
                NOT.append(notional)
                LOT.append(lot_idx)
                TYP.append(typ_idx)
                RID.append(np.full(len(h), ric_index[ric], dtype=np.int32))
        del d

    fill_fields = ["ric", "rtype", "field_no", "field", "n_app", "n_fill", "n_app_at", "n_fill_at", "n_app_away",
                   "n_fill_away", "n_outside", "n_outside_nonzero"]
    for rows, name, fields in ((val_rows, "t3_values.csv", None), (rel_rows, "t4_relations.csv", None),
                               (fill_rows, "t5_fill.csv", fill_fields), (comp_rows, "t6_composition.csv", None),
                               (ex_rows, "t7_execution.csv", None)):
        for r in rows:
            if r["ric"] in info:
                r.setdefault("rtype", info[r["ric"]]["rtype"])
        write_csv(os.path.join(args.out_dir, name), rows, fields)

    # ---------------- cross-RIC identical rows
    rics_sorted = sorted(info)
    pairs = collections.Counter()
    eligible = collections.Counter()
    dup_mask = None
    if H:
        h = np.concatenate(H)
        rid = np.concatenate(RID)
        notional = np.concatenate(NOT)
        lot_idx = np.concatenate(LOT)
        typ_idx = np.concatenate(TYP)
        for r, c in zip(*np.unique(rid, return_counts=True)):
            eligible[rics_sorted[r]] = int(c)
        order = np.lexsort((rid, h))
        hs, rs = h[order], rid[order]
        same_h = np.concatenate([[False], hs[1:] == hs[:-1]])
        first_of_h = ~same_h
        grp = np.cumsum(first_of_h) - 1
        dup_sorted = np.zeros(len(hs), dtype=bool)
        # a row repeats when an earlier row with the same hash belongs to another RIC
        first_rid = rs[np.flatnonzero(first_of_h)][grp]
        dup_sorted = same_h & (rs != first_rid)
        dup_mask = np.zeros(len(h), dtype=bool)
        dup_mask[order] = dup_sorted
        starts = np.flatnonzero(first_of_h)
        ends = np.append(starts[1:], len(hs))
        multi_g = np.flatnonzero((ends - starts) > 1)
        for g in multi_g:
            ids = sorted(set(rs[starts[g]:ends[g]].tolist()))
            for a in range(len(ids)):
                for b in range(a + 1, len(ids)):
                    pairs[(ids[a], ids[b])] += 1
    overlap = []
    for (a, b), k in sorted(pairs.items(), key=lambda kv: -kv[1]):
        ra, rb = rics_sorted[a], rics_sorted[b]
        overlap.append({"ric_a": ra, "ric_b": rb, "identical_rows": k, "rows_a": eligible[ra], "rows_b": eligible[rb],
                        "share_of_a": round(k / eligible[ra], 6) if eligible[ra] else "",
                        "share_of_b": round(k / eligible[rb], 6) if eligible[rb] else ""})
    write_csv(os.path.join(args.out_dir, "overlap_pairs.csv"), overlap,
              ["ric_a", "ric_b", "identical_rows", "rows_a", "rows_b", "share_of_a", "share_of_b"])

    # ---------------- summaries
    # T2
    t2_den = len(t2)
    t2_sum = [{"flag": k, "description": desc, "rics": sum(1 for r in t2 if r[k]), "of": t2_den} for k, desc in FILE_FLAGS]
    # T3
    t3_den = len(val_rows)
    t3_items = [("rows_negative", "negative values in fields without the signed note"),
                ("nonwhole_counts", "non-whole values in fields 8 or 52"),
                ("invalid_dsgnt", "DsgntParticipant outside Exhibit A list"),
                ("rows_outside_group", "fields 33-55 filled for order types outside their group"),
                ("rows_outside_group_nonzero", "same, non-zero values")]
    t3_sum = [{"check": k, "description": desc, "rics": sum(1 for r in val_rows if int(r[k]) > 0), "of": t3_den,
               "rows": sum(int(r[k]) for r in val_rows)} for k, desc in t3_items]
    # T4
    t4_sum = []
    for name, desc in (("I1", "FilledOrderCnt <= CvrdOrderCnt"),
                       ("I2", "RegExctdOrderOnXchngQty <= RegExctdOrderQty"),
                       ("I3", "E + W <= CvrdOrderQty"), ("I4", "E + W + CvrdOrderCnclQty <= CvrdOrderQty")):
        tested = [r for r in rel_rows if r[name + "_test"] > 0]
        t4_sum.append({"relation": name, "description": desc, "rics_tested": len(tested),
                       "rics_with_violation": sum(1 for r in tested if r[name + "_viol"] > 0),
                       "rows_tested": sum(r[name + "_test"] for r in tested),
                       "rows_violating": sum(r[name + "_viol"] for r in tested)})
    t4_part = []
    for name, desc in (("P1", "fields 14-21"), ("P2", "fields 37+40+42"), ("P3", "fields 45+47+48")):
        tested = [r for r in rel_rows if r[name + "_n_test"] > 0]
        refs = collections.Counter(r[name + "_reference"] for r in tested)
        t4_part.append({"relation": name, "sum_of": desc, "rics_tested": len(tested), "ref_E": refs["E"],
                        "ref_E+W": refs["E+W"], "ref_neither": refs["neither"],
                        "no_away_executions": refs["no away executions"],
                        "rows_tested": sum(r[name + "_n_test"] for r in tested),
                        "rows_matching_neither": sum(r[name + "_n_test"] - r[name + "_n_match"] for r in tested)})
    write_csv(os.path.join(args.out_dir, "t2_files_summary.csv"), t2_sum)
    write_csv(os.path.join(args.out_dir, "t3_values_summary.csv"), t3_sum)
    write_csv(os.path.join(args.out_dir, "t4_relations_summary.csv"), t4_sum + t4_part,
              ["relation", "description", "sum_of", "rics_tested", "rics_with_violation", "ref_E", "ref_E+W",
               "ref_neither", "no_away_executions", "rows_tested", "rows_violating", "rows_matching_neither"])
    # T5
    t5_sum = []
    by_field = collections.defaultdict(list)
    for r in fill_rows:
        by_field[r["field"]].append(r)
    for f in NUMERIC:
        rs = [r for r in by_field[f] if r["n_app"] > 0]
        shares = [r["n_fill"] / r["n_app"] for r in rs]
        row = {"field_no": FNUM[f], "field": f, "group": ("8-32" if FNUM[f] <= 32 else "33-51" if FNUM[f] <= 51
                                                         else "52-55"),
               "rics_with_applicable_rows": len(rs), "rics_filled_99": sum(1 for s in shares if s >= 0.99),
               "rics_partly": sum(1 for s in shares if 0 < s < 0.99), "rics_empty": sum(1 for s in shares if s == 0),
               "pooled_fill": round(sum(r["n_fill"] for r in rs) / max(1, sum(r["n_app"] for r in rs)), 6),
               "rics_filled_outside_group": sum(1 for r in by_field[f] if r["n_outside"] > 0)}
        if f not in COVER_FIELDS:
            a_app = sum(r.get("n_app_at", 0) for r in rs)
            w_app = sum(r.get("n_app_away", 0) for r in rs)
            row["pooled_fill_at"] = round(sum(r.get("n_fill_at", 0) for r in rs) / a_app, 6) if a_app else ""
            row["pooled_fill_away_only"] = round(sum(r.get("n_fill_away", 0) for r in rs) / w_app, 6) if w_app else ""
        t5_sum.append(row)
    write_csv(os.path.join(args.out_dir, "t5_fill_summary.csv"), t5_sum,
              ["field_no", "field", "group", "rics_with_applicable_rows", "rics_filled_99", "rics_partly",
               "rics_empty", "pooled_fill", "pooled_fill_at", "pooled_fill_away_only", "rics_filled_outside_group"])
    # T6
    t6_sum = []
    share = collections.defaultdict(dict)
    for r in comp_rows:
        if r["share"] != "":
            share[(r["dim"], r["cat"])][r["ric"]] = r["share"]
    pooled_all, pooled_dedup = collections.Counter(), collections.Counter()
    if H:
        keep = ~dup_mask
        for lt in range(len(LOTS)):
            mk = lot_idx == lt
            pooled_all[("lot", LOTS[lt])] = float(notional[mk].sum())
            pooled_dedup[("lot", LOTS[lt])] = float(notional[mk & keep].sum())
        for ty in range(len(TYPES)):
            mk = typ_idx == ty
            pooled_all[("type", TYPES[ty])] = float(notional[mk].sum())
            pooled_dedup[("type", TYPES[ty])] = float(notional[mk & keep].sum())
        tot_all, tot_dedup = float(notional.sum()), float(notional[keep].sum())
    else:
        tot_all = tot_dedup = 0.0
    for dim, cats in (("lot", LOTS), ("type", TYPES)):
        for c in cats:
            for t in ["All"] + types:
                vals = [v for ric, v in share[(dim, c)].items() if t == "All" or info.get(ric, {}).get("rtype") == t]
                med, p25, p75, k = quantiles(vals)
                row = {"dim": dim, "cat": c, "group": t, "rics": k, "median": med, "p25": p25, "p75": p75}
                if t == "All":
                    row["pooled"] = pooled_all[(dim, c)] / tot_all if tot_all else ""
                    row["pooled_dedup"] = pooled_dedup[(dim, c)] / tot_dedup if tot_dedup else ""
                t6_sum.append(row)
    write_csv(os.path.join(args.out_dir, "t6_composition_summary.csv"), t6_sum,
              ["dim", "cat", "group", "rics", "median", "p25", "p75", "pooled", "pooled_dedup"])
    # T7
    t7_sum = []
    for lt in LOTS + ["ALL"]:
        rs = [r for r in ex_rows if r["lot"] == lt and r["exec_shares"] > 0]
        row = {"lot": lt, "rics_with_executions": len(rs)}
        for key in ("eq", "effpct", "pi_share"):
            vals = [r[key] for r in rs if r[key] != ""]
            med, p25, p75, k = quantiles(vals)
            wkey = key + "_weight" if key != "pi_share" else "pi_den"
            wsum = sum(r[wkey] for r in rs if r[key] != "")
            pooled = (sum(r[key] * r[wkey] for r in rs if r[key] != "") / wsum) if wsum else float("nan")
            row.update({key + "_rics": k, key + "_median": med, key + "_p25": p25, key + "_p75": p75,
                        key + "_pooled": pooled})
        t7_sum.append(row)
    write_csv(os.path.join(args.out_dir, "t7_execution_summary.csv"), t7_sum)

    # ---------------- markdown
    L = ["# Rule 605 %s: tables" % args.month, "",
         "- generated %s by %s" % (started, TOOL),
         "- inputs: `%s`, `%s`%s%s" % (args.load_dir, args.manifest,
                                      ", prev `%s`" % args.prev if args.prev else "",
                                      ", timeliness `%s`" % args.timeliness if args.timeliness else ""), ""]
    hdr = ["Group", "n", "listed (%s)" % args.prev_label, "+ Last-Modified", "listed (%s)" % args.now_label,
           "data", "zero: header only", "zero: notice", "summary only", "nonstandard", "listed, not downloadable",
           "page, no own file", "not reached"]

    def t1_md(rows):
        out = []
        for r in rows:
            n = r["n"]
            out.append([r["group"], n] + [pct(r[k], n) for k in t1_cols[1:]])
        return out

    L += ["## Table 1. Own report files at the registered location", "", md_table(hdr, t1_md(t1)), "",
          "### Table 1b. By hosting domain of the registered URL", "", md_table(hdr, t1_md(t1h)), ""]
    L += ["## Table 2. Files of RICs with a detailed report (n = %d)" % t2_den, "",
          md_table(["Flag", "Description", "RICs"], [[r["flag"], r["description"], pct(r["rics"], t2_den)]
                                                    for r in t2_sum], right={2}), ""]
    t2h = []
    for h in sorted(set(r["host"] for r in t2)):
        rs = [r for r in t2 if r["host"] == h]
        t2h.append([h, len(rs), pct(sum(1 for r in rs if r["name_plan_v"]), len(rs)),
                    pct(sum(1 for r in rs if r["any_deviation"]), len(rs))])
    t2h.append(["All", len(t2), pct(sum(1 for r in t2 if r["name_plan_v"]), len(t2)),
                pct(sum(1 for r in t2 if r["any_deviation"]), len(t2))])
    L += ["### Table 2b. By hosting domain of the registered URL", "",
          md_table(["Hosting domain", "RICs with a detailed report", "named per Plan V", "any deviation"], t2h), "",
          "any deviation: not named per Plan V, or any of %s." % ", ".join(DEVIATION_FLAGS), ""]
    L += ["## Table 3. Field values (RICs with rows: %d)" % t3_den, "",
          md_table(["Check", "Description", "RICs", "Rows"],
                   [[r["check"], r["description"], pct(r["rics"], t3_den), r["rows"]] for r in t3_sum], right={2, 3}), ""]
    L += ["## Table 4. Relations between fields", "",
          md_table(["Relation", "Description", "RICs tested", "RICs with a violation", "Rows tested", "Rows violating"],
                   [[r["relation"], r["description"], r["rics_tested"], pct(r["rics_with_violation"], r["rics_tested"]),
                     r["rows_tested"], pct(r["rows_violating"], r["rows_tested"], 2)] for r in t4_sum], right={2, 3, 4, 5}),
          "",
          md_table(["Sum", "Of", "RICs tested", "ref E", "ref E+W", "neither", "no away executions", "Rows tested",
                    "Rows matching neither"],
                   [[r["relation"], r["sum_of"], r["rics_tested"], r["ref_E"], r["ref_E+W"], r["ref_neither"],
                     r["no_away_executions"], r["rows_tested"], pct(r["rows_matching_neither"], r["rows_tested"], 2)]
                    for r in t4_part], right={2, 3, 4, 5, 6, 7, 8}), "",
          "E = CvrdOrderExctdQty, W = CvrdOrderExctdAwayQty; reference assigned when >= %d%% of rows with W > 0 match."
          % int(SHARE_RULE * 100), ""]
    L += ["## Table 5. Fill of fields in applicable rows", "",
          md_table(["#", "Field", "Group", "RICs", ">=99%", "partly", "empty", "pooled", "pooled (E > 0)",
                    "pooled (away only)", "RICs filled outside group"],
                   [[r["field_no"], r["field"], r["group"], r["rics_with_applicable_rows"], r["rics_filled_99"],
                     r["rics_partly"], r["rics_empty"], fnum(r["pooled_fill"], 100, 1) + "%",
                     (fnum(r["pooled_fill_at"], 100, 1) + "%") if r.get("pooled_fill_at") not in ("", None) else "-",
                     (fnum(r["pooled_fill_away_only"], 100, 1) + "%") if r.get("pooled_fill_away_only") not in ("", None)
                     else "-", r["rics_filled_outside_group"]] for r in t5_sum], right=set(range(3, 11))), ""]
    comp_md = []
    for r in t6_sum:
        if r["group"] != "All":
            continue
        comp_md.append([r["dim"], r["cat"], r["rics"],
                        "%s [%s, %s]" % (fnum(r["median"], 100, 1), fnum(r["p25"], 100, 1), fnum(r["p75"], 100, 1)),
                        fnum(r["pooled"], 100, 1) if r["pooled"] != "" else "-",
                        fnum(r["pooled_dedup"], 100, 1) if r["pooled_dedup"] != "" else "-"])
    L += ["## Table 6. Share of notional (CvrdOrderSize), %", "",
          md_table(["Dimension", "Category", "RICs", "median [p25, p75] across RICs", "pooled", "pooled, repeats once"],
                   comp_md, right={2, 3, 4, 5}), ""]
    ex_md = [[r["lot"], r["rics_with_executions"],
              "%s [%s, %s]" % (fnum(r["eq_median"], 100, 1), fnum(r["eq_p25"], 100, 1), fnum(r["eq_p75"], 100, 1)),
              fnum(r["eq_pooled"], 100, 1),
              "%s [%s, %s]" % (fnum(r["effpct_median"], 1e4, 2), fnum(r["effpct_p25"], 1e4, 2),
                               fnum(r["effpct_p75"], 1e4, 2)), fnum(r["effpct_pooled"], 1e4, 2),
              "%s [%s, %s]" % (fnum(r["pi_share_median"], 100, 1), fnum(r["pi_share_p25"], 100, 1),
                               fnum(r["pi_share_p75"], 100, 1)), fnum(r["pi_share_pooled"], 100, 1)]
             for r in t7_sum]
    L += ["## Table 7. Market and marketable limit orders (MXXNN, LYNNN)", "",
          md_table(["Lot", "RICs", "E/Q % median [p25, p75]", "E/Q % pooled", "eff. spread bps median [p25, p75]",
                    "eff. spread bps pooled", "PI share % median [p25, p75]", "PI share % pooled"], ex_md,
                   right=set(range(1, 8))), "",
          "Weights: E + W for E/Q and effective spread; fields 37 + 40 + 42 for the PI share.", ""]
    L += ["## Table 8. RIC pairs with identical rows", "",
          md_table(["RIC a", "RIC b", "identical rows", "% of a", "% of b"],
                   [[r["ric_a"], r["ric_b"], r["identical_rows"], fnum(r["share_of_a"], 100, 1),
                     fnum(r["share_of_b"], 100, 1)] for r in overlap[:30]], right={2, 3, 4}), ""]
    with open(os.path.join(args.out_dir, "tables.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")

    report = {"tool": TOOL, "argv": sys.argv if argv is None else ["rule605_tables.py"] + list(argv),
              "python": sys.version.split()[0], "numpy": np.__version__, "pandas": pd.__version__,
              "pyarrow": pa.__version__, "started_utc": started, "finished_utc": utc_now(), "month": args.month,
              "rics": len(info), "rics_with_rows": len(val_rows), "rows_analyzed": sum(r["rows"] for r in val_rows),
              "rows_other_month_excluded": sum(other_month.values()), "rows_unmatched_in_shared_streams": unmatched_rows,
              "multi_stream_rics": sorted(set(r["ric"] for r in multi)), "overlap_pairs": len(overlap),
              "repeated_rows": int(dup_mask.sum()) if dup_mask is not None else 0}
    with open(os.path.join(args.out_dir, "run.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    # ---------------- console
    all_row = t1[-1]
    print("RICs %d   with rows analyzed %d   rows %d   other-month rows excluded %d   unmatched rows %d"
          % (len(info), len(val_rows), report["rows_analyzed"], report["rows_other_month_excluded"], unmatched_rows))
    print("\nTable 1 (all): listed %s %s   + Last-Modified %s   listed %s %s   data %s"
          % (args.prev_label, pct(all_row["listed_prev"], all_row["n"]), pct(all_row["listed_prev_or_lm"], all_row["n"]),
             args.now_label, pct(all_row["listed_now"], all_row["n"]), pct(all_row["data"], all_row["n"])))
    print("Table 2 (RICs with a detailed report: %d): %s" % (t2_den, "  ".join(
        "%s=%d" % (r["flag"], r["rics"]) for r in t2_sum if r["rics"])))
    print("Table 3: %s" % "  ".join("%s=%d RICs" % (r["check"], r["rics"]) for r in t3_sum))
    print("Table 4: %s" % "  ".join("%s %d/%d RICs" % (r["relation"], r["rics_with_violation"], r["rics_tested"])
                                     for r in t4_sum))
    print("         %s" % "  ".join("%s E=%d E+W=%d neither=%d noaway=%d" % (r["relation"], r["ref_E"], r["ref_E+W"],
                                                                         r["ref_neither"], r["no_away_executions"])
                                     for r in t4_part))
    print("Table 5 (fields 45-49): %s" % "  ".join("%d:%s" % (r["field_no"], fnum(r["pooled_fill"], 100, 1) + "%")
                                                   for r in t5_sum if 45 <= r["field_no"] <= 49))
    print("Table 8: %d RIC pairs with identical rows; repeated rows %d" % (len(overlap), report["repeated_rows"]))
    print("multi-stream RICs: %s" % (", ".join(report["multi_stream_rics"]) or "none"))
    print("manual check list: %d RICs (manual_check.csv)" % len(manual))
    print("wrote %s (tables.md and CSVs)" % args.out_dir)
    print('\nr605log "tables %s (%s): rics=%d with_rows=%d rows=%d; listed %s=%d +LM=%d %s=%d data=%d; '
          'overlap_pairs=%d; out=%s"' % (args.month, started, len(info), len(val_rows), report["rows_analyzed"],
                                         args.prev_label, all_row["listed_prev"], all_row["listed_prev_or_lm"],
                                         args.now_label, all_row["listed_now"], all_row["data"], len(overlap),
                                         os.path.basename(os.path.normpath(args.out_dir))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
