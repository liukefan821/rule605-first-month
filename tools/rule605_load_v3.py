#!/usr/bin/env python3
"""
rule605_load_v3.py (v1.1)

Loads the detailed reports of one report month into one Parquet file per
detailed stream, with per-stream checks, and (with --manifest) one outcome per
RIC.

Input files
  The own files listed in a snapshot's files.csv (columns ric, local_name) that
  exist in --raw-dir. A file listed under several RICs is read once. Each file
  is opened as
    .zip          members are examined; zip members are opened in turn (two
                  levels), .gz members are decompressed; members under
                  __MACOSX/ or named ._* are recorded as macos_metadata
    .gz           the decompressed stream
    .pdf          recorded, not read
    .xlsx / .xls  recorded as spreadsheet, not read
    otherwise     the file itself
  and each examined stream is classified:
    empty           0 bytes
    detailed        a first line of 55 fields split on | or , whose names equal
                    the Exhibit A field names (34-103939 appendix) position by
                    position, ignoring case; streams where 50-54 positions match
                    are loaded with the Exhibit A names and the differing
                    positions are recorded in header_diff
    detailed_nohdr  a first line of 55 |-separated fields whose third field
                    (RptDate) is the month; read with the Exhibit A names
    summary         a comma-separated first line that holds RprtEntityCd and
                    has fewer than 55 fields
    zero_notice     a first line containing "no covered orders" or "zero
                    covered orders" (case-insensitive)
    other           anything else; the first line is kept (truncated)
  A first line with one extra, empty trailing field is read as 55 fields.
  A stream whose bytes equal an earlier stream is not read again (dup_of); its
  row count is taken from that stream.

Reading
  pyarrow CSV reader, all fields as strings; fields are trimmed; fields 1-7
  stay strings; fields 8-55 become float64 (empty -> null; non-numeric ->
  null, counted). Rows whose field count differs are skipped and counted.

Outcome per RIC (--manifest: a snapshot manifest.csv with ric, status, rtype)
  RICs whose snapshot status is not own_file keep that status. For own_file
  RICs, from their own files (first that applies):
    data             a detailed stream with at least one row
    zero_orders      a detailed stream with no rows, a zero_notice or an empty stream
    nonstandard      a spreadsheet or an other stream
    summary_only     summary, pdf or macos_metadata streams only
    not_retrieved    none of the listed files is in --raw-dir

Outputs in --out-dir
  parquet/<id>.parquet  the 55 fields plus source_file, member, ric_attr
  members.csv           one row per stream or recorded member
  fill.csv              per detailed stream and field: rows, non_empty, non_numeric
  codes.csv             per detailed stream: value counts of LotSizeFlag,
                        OrderSize, OrderType, RprtEntityCd, RptDate,
                        DsgntParticipant
  ric_outcomes.csv      with --manifest
  run.json

Exit codes: 0 done; 1 input or usage error
"""

import argparse
import collections
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import sys
import zipfile

try:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.csv as pacsv
    import pyarrow.parquet as pq
except ImportError:  # reported in main()
    pa = None

TOOL = "rule605_load_v3 v1.1"
# Exhibit A column order, https://www.sec.gov/files/rules/sro/nms/2025/34-103939-appendix.pdf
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
KEY_N = 7
CODE_FIELDS = ("LotSizeFlag", "OrderSize", "OrderType", "RprtEntityCd", "RptDate", "DsgntParticipant")
# value lists as transcribed in HANDOFF v2 section 1
LISTED = {"LotSizeFlag": {"FRACT", "ODD", "ROUND"},
          "OrderSize": {"0", "250", "1000", "5000", "10000", "20000", "50000", "200000"},
          "OrderType": {"MXXNN", "LYNNN", "LYNYN", "LNYNN", "LNYYN", "LNNNN", "LNNYN", "MXXNY", "LYNNY",
                        "LNNNY"}}
NUM_RE = r"^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$"
ZERO_RE = re.compile(r"\b(?:no|zero)\s+covered\s+orders?\b", re.I)
MAX_PER_SYMBOL = 240  # 10 order types x 24 size/lot cells, HANDOFF v2 section 1
EXTRA = ["source_file", "member", "ric_attr"]
DETAILED = ("detailed", "detailed_nohdr")
OUTCOMES = ["data", "zero_orders", "nonstandard", "summary_only", "not_retrieved"]
ABBR = {"data": "DATA", "zero_orders": "ZERO", "nonstandard": "NSTD", "summary_only": "SUMM",
        "not_retrieved": "NRET", "other_ric_only": "OTHR", "unattributed": "UNAT", "no_month_files": "NOMF",
        "no_file_links": "NOFL", "registered_pdf": "PDF", "registered_file": "FILE", "challenge": "CHAL",
        "no_url": "NURL", "own_mention": "MENT"}


def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


def abbr(status):
    if status in ABBR:
        return ABBR[status]
    m = re.match(r"error_(curl|http)_(\d+)$", status)
    return ("C" if m.group(1) == "curl" else "H") + m.group(2) if m else status[:5]


def safe_id(*parts):
    s = "__".join(p for p in parts if p)
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s)[:150]


class GzOver(object):
    """Context manager: gzip stream over an already opened binary stream."""

    def __init__(self, raw):
        self.raw = raw
        self.gz = gzip.GzipFile(fileobj=raw)

    def __enter__(self):
        return self.gz

    def __exit__(self, *exc):
        self.gz.close()
        self.raw.close()


def first_line(opener):
    with opener() as fh:
        raw = fh.readline(1 << 16)
    return raw.decode("latin-1").lstrip("﻿\xef\xbb\xbf").rstrip("\r\n")


def classify(line, month):
    """(kind, delimiter, has_header, n_fields, header_diff)"""
    for delim in ("|", ","):
        parts = [p.strip().strip('"') for p in line.split(delim)]
        n = len(parts)
        if n == 56 and parts[-1] == "":
            parts, n = parts[:55], 56
        if len(parts) != 55:
            continue
        diff = [i + 1 for i, (a, b) in enumerate(zip(parts, EXA)) if a.lower() != b.lower()]
        if len(diff) <= 5:
            return "detailed", delim, True, n, diff
        if delim == "|" and parts[2] == month:
            return "detailed_nohdr", delim, False, n, []
    if "," in line and "rprtentitycd" in line.lower() and len(line.split(",")) < 55:
        return "summary", ",", True, len(line.split(",")), []
    if ZERO_RE.search(line):
        return "zero_notice", "", False, 0, []
    return "other", "", False, 0, []


def stream_digest(opener):
    h, n = hashlib.sha256(), 0
    with opener() as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            n += len(chunk)
    return h.hexdigest(), n


def zip_streams(zf, prefix, depth, out, keep):
    """Appends (member, kind, opener_or_note) for the members of an open ZipFile."""
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = prefix + info.filename
        base = info.filename.rsplit("/", 1)[-1]
        low = base.lower()
        if "__MACOSX/" in info.filename or base.startswith("._"):
            out.append((name, "macos_metadata", None))
        elif low.endswith(".pdf"):
            out.append((name, "pdf", None))
        elif low.endswith((".xlsx", ".xls")):
            out.append((name, "spreadsheet", None))
        elif low.endswith(".zip") and depth < 2:
            try:
                inner = zipfile.ZipFile(io.BytesIO(zf.read(info)))
            except (zipfile.BadZipFile, OSError, EOFError) as e:
                out.append((name, "unreadable", "%s: %s" % (type(e).__name__, e)))
                continue
            keep.append(inner)
            zip_streams(inner, name + "/", depth + 1, out, keep)
        elif low.endswith(".gz"):
            out.append((name, "stream", (lambda z=zf, i=info: GzOver(z.open(i)))))
        else:
            out.append((name, "stream", (lambda z=zf, i=info: z.open(i))))


class Stats(object):
    def __init__(self):
        self.rows = 0
        self.fill = collections.Counter()
        self.non_numeric = collections.Counter()
        self.codes = dict((f, collections.Counter()) for f in CODE_FIELDS)
        self.symbols = collections.Counter()
        self.keys = []
        self.bad = 0
        self.bad_examples = []


def add_counts(counter, arr):
    vc = pc.value_counts(arr)
    for v, c in zip(vc.field("values").to_pylist(), vc.field("counts").to_pylist()):
        counter[v] += c


def read_detailed(opener, delim, has_header, n_fields, out_path, extra_vals, st):
    names = EXA + (["_trailing"] if n_fields == 56 else [])

    def on_bad(row):
        st.bad += 1
        if len(st.bad_examples) < 3:
            st.bad_examples.append("row %s: %s fields" % (getattr(row, "number", "?"),
                                                           getattr(row, "actual_columns", "?")))
        return "skip"

    ro = pacsv.ReadOptions(column_names=names, skip_rows=1 if has_header else 0, block_size=1 << 22)
    po = pacsv.ParseOptions(delimiter=delim, quote_char=False if delim == "|" else '"',
                            invalid_row_handler=on_bad)
    co = pacsv.ConvertOptions(column_types=dict((n, pa.string()) for n in names), strings_can_be_null=False)
    null_str = pa.scalar(None, pa.string())
    writer = None
    try:
        with opener() as raw:
            reader = pacsv.open_csv(raw, read_options=ro, parse_options=po, convert_options=co)
            for batch in reader:
                n = batch.num_rows
                if n == 0:
                    continue
                arrays = []
                for i, name in enumerate(EXA):
                    col = pc.utf8_trim_whitespace(batch.column(i))
                    nonempty = pc.not_equal(col, "")
                    st.fill[name] += pc.sum(pc.cast(nonempty, pa.int64())).as_py() or 0
                    if i < KEY_N:
                        arrays.append(col)
                    else:
                        valid = pc.match_substring_regex(col, NUM_RE)
                        st.non_numeric[name] += pc.sum(pc.cast(pc.and_(nonempty, pc.invert(valid)),
                                                               pa.int64())).as_py() or 0
                        arrays.append(pc.cast(pc.if_else(valid, col, null_str), pa.float64()))
                for f in CODE_FIELDS:
                    add_counts(st.codes[f], arrays[EXA.index(f)])
                add_counts(st.symbols, arrays[3])
                st.keys.append(pc.binary_join_element_wise(arrays[1], arrays[3], arrays[4], arrays[5],
                                                           arrays[6], "|"))
                for v in extra_vals:
                    arrays.append(pa.array([v] * n, pa.string()))
                tbl = pa.Table.from_arrays(arrays, names=EXA + EXTRA)
                if writer is None:
                    writer = pq.ParquetWriter(out_path, tbl.schema, compression="zstd")
                writer.write_table(tbl)
                st.rows += n
    finally:
        if writer is not None:
            writer.close()
    return writer is not None


def ric_outcome(streams, n_listed, n_missing):
    """Outcome for one own_file RIC from the streams of its files."""
    kinds = [m["kind"] for m in streams]
    if any(m["kind"] in DETAILED and int(m.get("rows") or 0) > 0 for m in streams):
        return "data"
    if any(m["kind"] in DETAILED or m["kind"] in ("zero_notice", "empty") for m in streams):
        return "zero_orders"
    if any(k in ("spreadsheet", "other", "unreadable") for k in kinds):
        return "nonstandard"
    if streams:
        return "summary_only"
    return "not_retrieved" if n_missing == n_listed else "summary_only"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Load Rule 605 detailed reports of one month into Parquet.")
    ap.add_argument("--files", required=True, help="snapshot files.csv (columns ric, local_name)")
    ap.add_argument("--raw-dir", required=True)
    ap.add_argument("--month", required=True, help="YYYYMM")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--manifest", default=None, help="snapshot manifest.csv (ric, status, rtype) for ric_outcomes.csv")
    ap.add_argument("--only", default="", help="comma-separated RICs")
    ap.add_argument("--force", action="store_true", help="allow a non-empty --out-dir")
    args = ap.parse_args(argv)

    if pa is None:
        return fail("pyarrow is required (pip install pyarrow)")
    if int(pa.__version__.split(".")[0]) < 7:
        return fail("pyarrow >= 7 is required, found %s" % pa.__version__)
    if not re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", args.month):
        return fail("--month must be YYYYMM")
    if os.path.isdir(args.out_dir) and os.listdir(args.out_dir) and not args.force:
        return fail("out-dir is not empty: %s (choose a new directory or pass --force)" % args.out_dir)
    with open(args.files, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        cols, rows = rd.fieldnames or [], list(rd)
    if "ric" not in cols or "local_name" not in cols:
        return fail("%s needs ric and local_name columns" % args.files)
    manifest = []
    if args.manifest:
        with open(args.manifest, newline="", encoding="utf-8-sig") as fh:
            rd = csv.DictReader(fh)
            if "ric" not in (rd.fieldnames or []) or "status" not in (rd.fieldnames or []):
                return fail("%s needs ric and status columns" % args.manifest)
            manifest = list(rd)
    only = set(x.strip().upper() for x in args.only.split(",") if x.strip())
    owners = collections.OrderedDict()
    for r in rows:
        ric, name = r["ric"].strip().upper(), r["local_name"].strip()
        if not ric or not name or (only and ric not in only):
            continue
        owners.setdefault(name, [])
        if ric not in owners[name]:
            owners[name].append(ric)
    pq_dir = os.path.join(args.out_dir, "parquet")
    os.makedirs(pq_dir, exist_ok=True)
    started = utc_now()

    members, fills, codes = [], [], []
    missing, seen_sha, sha_rows = [], {}, {}
    for name, rics in owners.items():
        path = os.path.join(args.raw_dir, name)
        ric_attr = ";".join(rics)
        base = {"ric_attr": ric_attr, "local_name": name}
        if not os.path.isfile(path):
            missing.append((ric_attr, name))
            continue
        low = name.lower()
        entries, keep = [], []
        if low.endswith(".pdf"):
            entries.append(("", "pdf", None))
        elif low.endswith((".xlsx", ".xls")):
            entries.append(("", "spreadsheet", None))
        elif low.endswith(".zip"):
            try:
                zf = zipfile.ZipFile(path)
            except (zipfile.BadZipFile, OSError, EOFError) as e:
                entries.append(("", "unreadable", "%s: %s" % (type(e).__name__, e)))
            else:
                keep.append(zf)
                zip_streams(zf, "", 0, entries, keep)
        elif low.endswith(".gz"):
            entries.append(("", "stream", (lambda p=path: gzip.open(p, "rb"))))
        else:
            entries.append(("", "stream", (lambda p=path: open(p, "rb"))))
        try:
            for member, kind0, opener in entries:
                rec = dict(base, member=member)
                if kind0 != "stream":
                    rec["kind"] = kind0
                    if kind0 == "unreadable":
                        rec["first_line"] = (opener or "")[:200]
                    members.append(rec)
                    continue
                try:
                    sha, nbytes = stream_digest(opener)
                    line = first_line(opener) if nbytes else ""
                    if nbytes == 0:
                        kind, delim, has_header, n_fields, diff = "empty", "", False, 0, []
                    else:
                        kind, delim, has_header, n_fields, diff = classify(line, args.month)
                except Exception as e:  # recorded per stream; the run continues
                    rec.update(kind="unreadable", first_line=("%s: %s" % (type(e).__name__, e))[:200])
                    members.append(rec)
                    continue
                layout = ";".join(x for x in ("trailing_delimiter" if n_fields == 56 else "",
                                              "no_header" if kind == "detailed_nohdr" else "") if x)
                rec.update(kind=kind, delimiter=delim, header_diff=",".join(map(str, diff)), bytes=nbytes,
                           sha256=sha, layout=layout)
                if kind not in DETAILED:
                    rec["first_line"] = line[:200]
                    if sha in seen_sha:
                        rec["dup_of"] = seen_sha[sha]
                    seen_sha.setdefault(sha, safe_id(ric_attr, name, member))
                    members.append(rec)
                    continue
                mid = safe_id(ric_attr, name, member or "file")
                rec["id"] = mid
                if sha in seen_sha:
                    rows_src = sha_rows.get(sha, 0)
                    rec.update(dup_of=seen_sha[sha], rows=rows_src, header_only="yes" if rows_src == 0 else "")
                    members.append(rec)
                    continue
                seen_sha[sha] = mid
                st = Stats()
                out_path = os.path.join(pq_dir, mid + ".parquet")
                try:
                    wrote = read_detailed(opener, delim, has_header, n_fields, out_path,
                                          [name, member, ric_attr], st)
                except Exception as e:  # recorded per stream; the run continues
                    rec.update(kind="unreadable", first_line=("%s: %s" % (type(e).__name__, e))[:200])
                    if os.path.exists(out_path):
                        os.remove(out_path)
                    members.append(rec)
                    continue
                sha_rows[sha] = st.rows
                n_unique = len(pc.unique(pa.chunked_array(st.keys, pa.string()))) if st.keys else 0
                month_rows = st.codes["RptDate"].get(args.month, 0)
                unlisted = []
                for f, allowed in LISTED.items():
                    extra = sorted(v for v in st.codes[f] if v not in allowed)
                    if extra:
                        unlisted.append("%s:%s" % (f, "/".join(map(str, extra[:5]))))
                in_file = sorted(str(v) for v in st.codes["RprtEntityCd"])
                rec.update(parquet=("parquet/" + mid + ".parquet") if wrote else "", rows=st.rows,
                           header_only="yes" if st.rows == 0 else "",
                           bad_rows=st.bad, bad_examples="; ".join(st.bad_examples),
                           rics_in_file=";".join(in_file),
                           ric_mismatch="" if set(in_file) <= set(rics) else "yes",
                           rptdates=";".join(sorted(str(v) for v in st.codes["RptDate"])),
                           other_month_rows=st.rows - month_rows,
                           dsgnt=";".join(sorted(str(v) for v in st.codes["DsgntParticipant"])),
                           n_symbols=len(st.symbols), max_per_symbol=max(st.symbols.values()) if st.symbols else 0,
                           symbols_over_240=sum(1 for c in st.symbols.values() if c > MAX_PER_SYMBOL),
                           dup_key_rows=st.rows - n_unique, unlisted_codes=" ".join(unlisted))
                members.append(rec)
                if st.rows:
                    for f in EXA:
                        fills.append({"id": mid, "ric_attr": ric_attr, "field": f, "rows": st.rows,
                                      "non_empty": st.fill[f],
                                      "non_numeric": st.non_numeric[f] if f not in EXA[:KEY_N] else ""})
                    for f in CODE_FIELDS:
                        for v, c in sorted(st.codes[f].items(), key=lambda kv: (-kv[1], str(kv[0]))):
                            codes.append({"id": mid, "ric_attr": ric_attr, "field": f, "value": v, "n": c})
        finally:
            for z in reversed(keep):
                z.close()

    mfields = ["ric_attr", "local_name", "member", "kind", "layout", "delimiter", "rows", "header_only", "bad_rows",
               "bad_examples", "rics_in_file", "ric_mismatch", "rptdates", "other_month_rows", "dsgnt",
               "n_symbols", "max_per_symbol", "symbols_over_240", "dup_key_rows", "unlisted_codes",
               "header_diff", "dup_of", "bytes", "sha256", "id", "parquet", "first_line"]
    for path, fields, data in ((os.path.join(args.out_dir, "members.csv"), mfields, members),
                               (os.path.join(args.out_dir, "fill.csv"),
                                ["id", "ric_attr", "field", "rows", "non_empty", "non_numeric"], fills),
                               (os.path.join(args.out_dir, "codes.csv"),
                                ["id", "ric_attr", "field", "value", "n"], codes)):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(data)

    kinds = collections.Counter(m["kind"] for m in members)
    detailed = [m for m in members if m["kind"] in DETAILED]
    loaded = [m for m in detailed if m.get("parquet")]
    dups = [m for m in detailed if m.get("dup_of")]
    header_only = [m for m in detailed if m.get("header_only")]
    rows_total = sum(int(m["rows"]) for m in loaded)
    listed_rics = set(r for rs in owners.values() for r in rs)

    by_ric = collections.defaultdict(list)
    for m in members:
        for r in m["ric_attr"].split(";"):
            by_ric[r].append(m)
    n_listed = collections.Counter(r for rs in owners.values() for r in rs)
    n_missing = collections.Counter(r for ra, _ in missing for r in ra.split(";"))
    content = dict((r, ric_outcome(by_ric.get(r, []), n_listed[r], n_missing[r])) for r in listed_rics)

    out_rows = []
    if manifest:
        for r in manifest:
            ric = r["ric"].strip().upper()
            st = r["status"].strip()
            outcome = content.get(ric, "not_retrieved") if st == "own_file" else st
            ms = by_ric.get(ric, [])
            out_rows.append({"ric": ric, "rtype": r.get("rtype", ""), "snapshot_status": st, "outcome": outcome,
                             "detailed_rows": sum(int(m.get("rows") or 0) for m in ms if m["kind"] in DETAILED
                                                  and m.get("parquet")),
                             "detailed_streams": sum(1 for m in ms if m["kind"] in DETAILED),
                             "layouts": ";".join(sorted(set(m.get("layout") or "header" for m in ms
                                                            if m["kind"] in DETAILED))),
                             "ric_mismatch": "yes" if any(m.get("ric_mismatch") for m in ms) else "",
                             "kinds": ";".join("%s=%d" % kv for kv in sorted(collections.Counter(
                                 m["kind"] for m in ms).items())),
                             "own_files": r.get("own_files", "")})
        with open(os.path.join(args.out_dir, "ric_outcomes.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out_rows[0]) if out_rows else ["ric"])
            w.writeheader()
            w.writerows(out_rows)

    report = {"tool": TOOL, "argv": sys.argv if argv is None else ["rule605_load_v3.py"] + list(argv),
              "python": sys.version.split()[0], "pyarrow": pa.__version__, "started_utc": started,
              "finished_utc": utc_now(), "month": args.month, "files_listed": len(owners),
              "files_missing": [m[1] for m in missing], "stream_kinds": dict(kinds),
              "detailed_streams_loaded": len(loaded), "detailed_same_content": [m["id"] for m in dups],
              "header_only_streams": [m["id"] for m in header_only], "rows_loaded": rows_total,
              "rics_listed": len(listed_rics),
              "content_outcomes": dict(collections.Counter(content.values())),
              "ric_outcomes": dict(collections.Counter(r["outcome"] for r in out_rows))}
    with open(os.path.join(args.out_dir, "run.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    print("pyarrow %s   files listed: %d   missing in raw dir: %d" % (pa.__version__, len(owners), len(missing)))
    print("streams: %s" % "   ".join("%s %d" % kv for kv in sorted(kinds.items())))
    print("detailed streams with rows loaded: %d   rows: %d   header only: %d   same content as an earlier stream: %d"
          % (len(loaded), rows_total, len(header_only), len(dups)))
    co = collections.Counter(content.values())
    print("own-file RICs by content (%d): %s" % (len(listed_rics), "   ".join(
        "%s %d" % (k, co[k]) for k in OUTCOMES if co[k])))
    for k in OUTCOMES[1:]:
        rl = sorted(r for r, v in content.items() if v == k)
        if rl:
            print("  %-13s %s" % (k, " ".join(rl)))
    checks = [("bad_rows", lambda m: int(m.get("bad_rows") or 0) > 0, lambda m: m.get("bad_examples", "")),
              ("ric_mismatch", lambda m: m.get("ric_mismatch"), lambda m: "in file: " + m.get("rics_in_file", "")),
              ("other_month_rows", lambda m: int(m.get("other_month_rows") or 0) > 0,
               lambda m: "%s rows; RptDate %s" % (m.get("other_month_rows"), m.get("rptdates"))),
              ("symbols_over_240", lambda m: int(m.get("symbols_over_240") or 0) > 0,
               lambda m: "%s symbols; max %s" % (m.get("symbols_over_240"), m.get("max_per_symbol"))),
              ("dup_key_rows", lambda m: int(m.get("dup_key_rows") or 0) > 0, lambda m: str(m.get("dup_key_rows"))),
              ("unlisted_codes", lambda m: m.get("unlisted_codes"), lambda m: m.get("unlisted_codes", "")),
              ("header_diff", lambda m: m.get("header_diff"), lambda m: "positions " + m.get("header_diff", ""))]
    for label, test, show in checks:
        hit = [m for m in loaded if test(m)]
        if hit:
            print("  %s: %d streams" % (label, len(hit)))
            for m in hit[:10]:
                print("    %s  %s" % (m["id"], show(m)))
            if len(hit) > 10:
                print("    ...")
    for m in dups:
        print("  SAME_AS   %s %s -> %s%s" % (m["local_name"], m["member"], m["dup_of"],
                                            " (header only)" if m.get("header_only") else ""))
    for m in members:
        if m["kind"] in ("other", "unreadable", "spreadsheet"):
            print("  %-11s %s %s: %s" % (m["kind"].upper(), m["local_name"], m["member"],
                                         (m.get("first_line") or "")[:80].encode("ascii", "replace").decode()))
    for ric, name in missing:
        print("  MISSING     %s %s" % (ric, name))
    if out_rows:
        types = sorted(set(r["rtype"] or "(none)" for r in out_rows))
        keys = [k for k in OUTCOMES if any(r["outcome"] == k for r in out_rows)]
        keys += sorted(set(r["outcome"] for r in out_rows) - set(OUTCOMES))
        print("\noutcome by reporter type")
        print("  %-30s %4s  %s" % ("type", "n", " ".join("%5s" % abbr(k) for k in keys)))
        for t in types:
            rs = [r for r in out_rows if (r["rtype"] or "(none)") == t]
            c = collections.Counter(r["outcome"] for r in rs)
            print("  %-30s %4d  %s" % (t[:30], len(rs), " ".join("%5d" % c[k] for k in keys)))
        c = collections.Counter(r["outcome"] for r in out_rows)
        print("  %-30s %4d  %s" % ("all", len(out_rows), " ".join("%5d" % c[k] for k in keys)))
        print("  " + "  ".join("%s=%s" % (abbr(k), k) for k in keys))
    print("wrote %s" % args.out_dir)
    print('\nr605log "load_v3 v1.1 %s (%s): detailed with rows=%d rows=%d header_only=%d; content %s%s; out=%s"' % (
        args.month, started, len(loaded), rows_total, len(header_only),
        " ".join("%s=%d" % (k, co[k]) for k in OUTCOMES if co[k]),
        ("; outcomes " + " ".join("%s=%d" % kv for kv in sorted(collections.Counter(
            r["outcome"] for r in out_rows).items()))) if out_rows else "",
        os.path.basename(os.path.normpath(args.out_dir))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
