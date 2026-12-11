#!/usr/bin/env python3
"""
rule605_probe.py

Reads one Rule 605 detailed report file (plain text, .zip, or .gz), splits each
record on '|', and prints a structural summary.

When records have 55 fields, extra checks run against field positions and value
sets transcribed from Exhibit A of the amended Rule 605 NMS Plan:
    https://www.sec.gov/files/rules/sro/nms/2025/34-103939-appendix.pdf
Positions and value sets in SCHEMA below were transcribed by hand and should be
re-checked against that PDF before being relied on.

Usage:
    python3 rule605_probe.py PATH [--expect-ric XXXX] [--expect-month YYYYMM] [--json OUT.json]

Exit codes:
    0  file read and at least one non-empty record found
    1  usage or I/O error
    2  file read but no non-empty records
"""

import argparse
import collections
import gzip
import json
import os
import sys
import zipfile

# ---- Exhibit A transcription (1-based positions). Re-check against the PDF. ----
SCHEMA = {
    "field_count": 55,
    "positions": {
        "DsgntParticipant": 1,
        "RprtEntityCd": 2,
        "RptDate": 3,
        "Symbol": 4,
        "LotSizeFlag": 5,
        "OrderSize": 6,
        "OrderType": 7,
    },
    "lot_size_flags": {"FRACT", "ODD", "ROUND"},
    "order_types": {
        "MXXNN", "LYNNN", "LYNYN", "LNYNN", "LNYYN",
        "LNNNN", "LNNYN", "MXXNY", "LYNNY", "LNNNY",
    },
    "max_records_per_symbol": 240,
    "first_numeric_position": 8,
}

TOP_N = 10


def pick_member(members):
    """Selects the detailed-report member of an archive.

    Archives are observed holding the detailed .txt alongside the summary .csv and
    its .pdf rendering, so extension order decides which member is read.
    """
    for ext in (".txt", ".dat"):
        hits = [n for n in members if n.lower().endswith(ext)]
        if hits:
            return max(hits, key=lambda n: n.lower())
    others = [n for n in members if not n.lower().endswith((".csv", ".pdf"))]
    return (others or members)[0]


def read_payload(path):
    """Return (raw_bytes, container_info). Handles zip, gzip, and plain files."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            members = [n for n in zf.namelist() if not n.endswith("/")]
            if not members:
                raise ValueError("zip archive contains no files")
            member = pick_member(members)
            return zf.read(member), {"container": "zip", "member": member, "members": members}
    with open(path, "rb") as f:
        magic = f.read(2)
    if magic == b"\x1f\x8b":
        with gzip.open(path, "rb") as f:
            return f.read(), {"container": "gzip"}
    with open(path, "rb") as f:
        return f.read(), {"container": "plain"}


def byte_profile(raw):
    """Counts line-ending styles and non-ASCII bytes."""
    crlf = raw.count(b"\r\n")
    lf_total = raw.count(b"\n")
    return {
        "bytes": len(raw),
        "crlf_line_endings": crlf,
        "lf_only_line_endings": lf_total - crlf,
        "non_ascii_bytes": sum(1 for b in raw if b > 0x7F),
    }


def top_values(counter, n=TOP_N):
    return [[k, v] for k, v in counter.most_common(n)]


def positional_preview(rows, max_pos=7):
    """Distinct-value counts for the first max_pos positions, with no schema assumed."""
    out = {}
    for pos in range(1, max_pos + 1):
        c = collections.Counter(r[pos - 1] for r in rows if len(r) >= pos)
        out[f"pos{pos}"] = {"distinct": len(c), "top": top_values(c)}
    return out


def is_number(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


def exhibit_a_checks(rows, expect_ric=None, expect_month=None):
    """Checks applied only to records with SCHEMA['field_count'] fields."""
    p = SCHEMA["positions"]

    def col(name):
        return [r[p[name] - 1] for r in rows]

    out = {}
    for name in ("DsgntParticipant", "RprtEntityCd", "RptDate", "LotSizeFlag", "OrderSize", "OrderType"):
        c = collections.Counter(col(name))
        out[name] = {"distinct": len(c), "top": top_values(c)}

    lot = col("LotSizeFlag")
    otype = col("OrderType")
    out["lot_size_flag_outside_set"] = sum(1 for v in lot if v not in SCHEMA["lot_size_flags"])
    out["order_type_outside_set"] = sum(1 for v in otype if v not in SCHEMA["order_types"])

    if expect_ric is not None:
        out["rprt_entity_cd_mismatch"] = sum(1 for v in col("RprtEntityCd") if v != expect_ric)
    if expect_month is not None:
        out["rpt_date_mismatch"] = sum(1 for v in col("RptDate") if v != expect_month)

    per_symbol = collections.Counter(col("Symbol"))
    over = {s: n for s, n in per_symbol.items() if n > SCHEMA["max_records_per_symbol"]}
    out["symbols"] = len(per_symbol)
    out["max_records_per_symbol_observed"] = max(per_symbol.values()) if per_symbol else 0
    out["symbols_over_max_records"] = len(over)
    out["symbols_over_max_records_examples"] = sorted(over.items(), key=lambda kv: -kv[1])[:5]

    # Numeric fields: count empty, numeric, and non-numeric cells per position.
    start = SCHEMA["first_numeric_position"]
    numeric_summary = {}
    for pos in range(start, SCHEMA["field_count"] + 1):
        empty = numeric = 0
        bad_examples = []
        for r in rows:
            v = r[pos - 1].strip()
            if v == "":
                empty += 1
            elif is_number(v):
                numeric += 1
            elif len(bad_examples) < 3:
                bad_examples.append(v)
        non_numeric = len(rows) - empty - numeric
        if non_numeric or empty:
            numeric_summary[f"pos{pos}"] = {
                "empty": empty,
                "numeric": numeric,
                "non_numeric": non_numeric,
                "non_numeric_examples": bad_examples,
            }
    out["numeric_fields_with_empty_or_non_numeric"] = numeric_summary
    return out


def probe(path, expect_ric=None, expect_month=None):
    size_on_disk = os.path.getsize(path)
    raw, container = read_payload(path)
    profile = byte_profile(raw)

    text = raw.decode("ascii", errors="replace")
    lines = text.splitlines()
    non_empty = [ln for ln in lines if ln.strip() != ""]
    blank_lines = len(lines) - len(non_empty)
    rows = [ln.split("|") for ln in non_empty]

    # A first record whose leading field equals the Exhibit A field name is treated
    # as a header line and held out of the value checks.
    header = None
    if rows and rows[0] and rows[0][0].strip().lower() == "dsgntparticipant":
        header = rows[0]
        rows = rows[1:]
        non_empty = non_empty[1:]

    field_counts = collections.Counter(len(r) for r in rows)
    trailing_pipe = sum(1 for ln in non_empty if ln.endswith("|"))

    report = {
        "path": os.path.abspath(path),
        "size_on_disk_bytes": size_on_disk,
        "container": container,
        "payload": profile,
        "lines_total": len(lines),
        "lines_empty": blank_lines,
        "records_non_empty": len(rows),
        "lines_ending_with_pipe": trailing_pipe,
        "field_count_distribution": sorted(field_counts.items()),
        "preview_first_lines": [ln[:200] for ln in non_empty[:3]],
        "header_row_detected": header is not None,
        "header_field_count": len(header) if header else None,
        "header_fields": header,
    }

    target = SCHEMA["field_count"]
    matching = [r for r in rows if len(r) == target]
    report["records_with_exhibit_a_field_count"] = len(matching)

    if header and len(header) == target:
        named = {SCHEMA["positions"][k]: k for k in SCHEMA["positions"]}
        mismatch = [(pos, name, header[pos - 1])
                    for pos, name in sorted(named.items())
                    if header[pos - 1].strip() != name]
        report["header_vs_transcription_mismatch"] = mismatch

    if matching:
        report["exhibit_a_checks"] = exhibit_a_checks(matching, expect_ric, expect_month)
    if rows:
        report["positional_preview"] = positional_preview(rows)
    return report


def print_report(rep):
    print(f"file                 : {rep['path']}")
    print(f"size on disk (bytes) : {rep['size_on_disk_bytes']}")
    c = rep["container"]
    extra = f" member={c['member']} ({len(c['members'])} member(s))" if c["container"] == "zip" else ""
    print(f"container            : {c['container']}{extra}")
    pl = rep["payload"]
    print(f"payload bytes        : {pl['bytes']}")
    print(f"line endings         : CRLF={pl['crlf_line_endings']} LF-only={pl['lf_only_line_endings']}")
    print(f"non-ASCII bytes      : {pl['non_ascii_bytes']}")
    print(f"lines total / empty  : {rep['lines_total']} / {rep['lines_empty']}")
    hdr = "yes" if rep.get("header_row_detected") else "no"
    hf = rep.get("header_field_count")
    print(f"header row detected  : {hdr}" + (f" ({hf} names)" if hf else ""))
    print(f"data records         : {rep['records_non_empty']}")
    print(f"lines ending with '|': {rep['lines_ending_with_pipe']}")
    print(f"field counts         : {rep['field_count_distribution']}")
    print(f"records with {SCHEMA['field_count']} fields: {rep['records_with_exhibit_a_field_count']}")
    print("first lines (<=200 chars each):")
    for ln in rep["preview_first_lines"]:
        print(f"  {ln}")

    if "header_vs_transcription_mismatch" in rep:
        mm = rep["header_vs_transcription_mismatch"]
        print(f"header vs transcribed field names: {len(mm)} mismatch(es)")
        for pos, name, got in mm[:10]:
            print(f"   pos{pos}: transcribed={name} file={got}")

    if "exhibit_a_checks" in rep:
        ck = rep["exhibit_a_checks"]
        print("\n-- checks on records with the Exhibit A field count --")
        for name in ("DsgntParticipant", "RprtEntityCd", "RptDate", "LotSizeFlag", "OrderSize", "OrderType"):
            print(f"{name:<17}: distinct={ck[name]['distinct']} top={ck[name]['top']}")
        print(f"LotSizeFlag outside set : {ck['lot_size_flag_outside_set']}")
        print(f"OrderType outside set   : {ck['order_type_outside_set']}")
        if "rprt_entity_cd_mismatch" in ck:
            print(f"RprtEntityCd != expected: {ck['rprt_entity_cd_mismatch']}")
        if "rpt_date_mismatch" in ck:
            print(f"RptDate != expected     : {ck['rpt_date_mismatch']}")
        print(f"symbols                 : {ck['symbols']}")
        print(f"max records per symbol  : {ck['max_records_per_symbol_observed']}")
        print(f"symbols over {SCHEMA['max_records_per_symbol']}        : {ck['symbols_over_max_records']}")
        nf = ck["numeric_fields_with_empty_or_non_numeric"]
        print(f"numeric-range positions with empty or non-numeric cells: {len(nf)}")
        for pos, d in list(nf.items())[:10]:
            print(f"  {pos}: empty={d['empty']} numeric={d['numeric']} "
                  f"non_numeric={d['non_numeric']} examples={d['non_numeric_examples']}")
    elif "positional_preview" in rep:
        print("\n-- positional preview (no schema applied) --")
        for pos, d in rep["positional_preview"].items():
            print(f"{pos}: distinct={d['distinct']} top={d['top'][:5]}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Structural probe for one Rule 605 report file.")
    ap.add_argument("path")
    ap.add_argument("--expect-ric", default=None, help="Reporter Identification Code, e.g. CHAS")
    ap.add_argument("--expect-month", default=None, help="Report month as YYYYMM, e.g. 202608")
    ap.add_argument("--json", default=None, help="Also write the full summary to this JSON file")
    args = ap.parse_args(argv)

    try:
        rep = probe(args.path, args.expect_ric, args.expect_month)
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print_report(rep)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(rep, f, indent=2)
        print(f"\njson written: {args.json}")
    return 0 if rep["records_non_empty"] > 0 else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        # stdout was closed early (e.g. output piped into `head`); silence the flush at exit.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        sys.exit(1)
