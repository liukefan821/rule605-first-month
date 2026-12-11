#!/usr/bin/env python3
"""
test_rule605_load_v3.py (for rule605_load_v3 v1.1)

Offline tests for rule605_load_v3.py on generated report files. Needs pyarrow.
Run from the directory that holds the script:

    python3 -m unittest test_rule605_load_v3 -v
"""

import contextlib
import csv
import gzip
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rule605_load_v3 as lv  # noqa: E402

import pyarrow.parquet as pq  # noqa: E402

EXA = lv.EXA
HEADER = "|".join(EXA)


def row(ric, sym="AAA", lot="ROUND", size="1000", otype="MXXNN", month="202608", nums=None, trailing=True):
    vals = ["%d" % (i + 1) for i in range(48)]
    for k, v in (nums or {}).items():
        vals[EXA.index(k) - 7] = v
    if trailing:
        vals[-1] = ""
    return "|".join(["T", ric, month, sym, lot, size, otype] + vals)


def doc(lines):
    return ("\r\n".join(lines) + "\r\n").encode()


def zbytes(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            zf.writestr(name, data)
    return buf.getvalue()


def run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = lv.main(argv)
    return code, buf.getvalue()


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class Loader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="r605load_")
        raw = cls.raw = os.path.join(cls.tmp, "raw")
        os.makedirs(raw)

        def put(name, data):
            with open(os.path.join(raw, name), "wb") as fh:
                fh.write(data)

        aaaa = doc([HEADER,
                    row("AAAA", "AAA", nums={"AvgRealSprd50millisec": "   ", "CvrdOrderSize": "1234.5"}),
                    row("AAAA", "AAB", nums={"AvgRealSprd50millisec": "abc"}),
                    row("AAAA", "AAC", "ODD", "0", nums={"AvgRealSprd50millisec": "1,234"}),
                    row("AAAA", "AAD", "FRACT", "0", "LYNNN"),
                    row("AAAA", "AAE", nums={"CvrdOrderExctdQty": "-2.5e1"})])
        cls.aaaa_zip = zbytes([("AAAA202608.txt", aaaa)])
        put("AAAA202608.zip", cls.aaaa_zip)
        put("BBBB202608.zip", zbytes([("BBBB202608.txt", doc([HEADER, row("BBBB"), row("BBBB", "BBC")])),
                                      ("BBBB202608.csv", b"RprtEntityCd,Symbol,Sp500\r\nBBBB,AAA,Y\r\n"),
                                      ("BBBB202608.pdf", b"%PDF-1.4 x")]))
        put("LEER202608.gz", gzip.compress(doc([HEADER, row("LEER"), row("LEER", "LEB"), row("LEER", "LEC")])))
        put("CCCC202608.txt", doc([row("CCCC"), row("CCCC", "CCB")]))
        put("DDDD202608.csv", doc([",".join(EXA), row("DDDD").replace("|", ",")]))
        put("TOLD202608.zip", zbytes([("TOLD202608.dat", b"OLDF|202608|ABC|11|100|5|0|0\r\n")]))
        put("EEEE202608.zip", b"PK\x03\x04 this is not a zip archive")
        put("FFFF202608.txt", doc([HEADER, row("FFFF", "FFA"), "T|FFFF|202608|FFB|ROUND|1000|MXXNN|1|2",
                                   row("FFFF", "FFC", month="202607"), row("FFFF", "FFD"), row("FFFF", "FFD"),
                                   row("FFFF", "FFE", lot="XX")]))
        bad_header = list(EXA)
        cls.diff_pos = EXA.index("AvgEffctvSprdPct") + 1
        bad_header[cls.diff_pos - 1] = "AvgEffctvSprdPctt"
        put("GGGG202608.txt", doc(["|".join(bad_header), row("GGGG")]))
        put("HHHH202608.txt", doc([HEADER + "|", row("HHHH", trailing=False) + "|"]))
        put("IIII202608.zip", cls.aaaa_zip)
        put("JJJJ202608.pdf", b"%PDF-1.5 j")
        lines = [HEADER]
        combos = [(l, s, t) for l in ("FRACT", "ODD", "ROUND") for s in sorted(lv.LISTED["OrderSize"], key=int)
                  for t in sorted(lv.LISTED["OrderType"])]
        for l, s, t in combos + [combos[0]]:
            lines.append(row("MMMM", "ZZZ", l, s, t))
        put("MMMM202608.txt", doc(lines))
        put("NNNN202608.txt", doc([HEADER, row("XXXX")]))
        put("SHRD202608.zip", zbytes([("SHRD202608.txt", doc([HEADER, row("SHRA"), row("SHRB", "SHB")]))]))
        # v1.1 cases
        put("MACX202608.zip", zbytes([("MACX202608.txt", doc([HEADER, row("MACX")])),
                                      ("__MACOSX/._MACX202608.txt", b"\x00\x05\x16\x07Mac OS X        ATTR")]))
        put("TNEST202608.zip", zbytes([("NEST202608.zip", zbytes([("NEST202608.txt",
                                                                    doc([HEADER, row("NEST"), row("NEST", "NEB")]))]))]))
        put("ZERO_202608.dat", b"zero - No covered orders for period: 202608\r\n")
        put("EMPT202608.gz", gzip.compress(b""))
        put("HDRA202608.txt", doc([HEADER]))
        put("HDRB202608.txt", doc([HEADER]))
        put("XLSX202608.xlsx", zbytes([("[Content_Types].xml", b"<Types/>")]))
        put("SUMM202608.csv", b"RprtEntityCd,Symbol,Sp500\r\nSUMM,AAA,Y\r\n")
        put("SUMM202608.pdf", b"%PDF-1.4 s")
        put("GZIN202608.zip", zbytes([("GZIN202608.txt.gz", gzip.compress(doc([HEADER, row("GZIN")])))]))

        listing = [("AAAA", "AAAA202608.zip"), ("BBBB", "BBBB202608.zip"), ("LEER", "LEER202608.gz"),
                   ("CCCC", "CCCC202608.txt"), ("DDDD", "DDDD202608.csv"), ("OLDF", "TOLD202608.zip"),
                   ("EEEE", "EEEE202608.zip"), ("FFFF", "FFFF202608.txt"), ("GGGG", "GGGG202608.txt"),
                   ("HHHH", "HHHH202608.txt"), ("IIII", "IIII202608.zip"), ("JJJJ", "JJJJ202608.pdf"),
                   ("KKKK", "KKKK202608.zip"), ("MMMM", "MMMM202608.txt"), ("NNNN", "NNNN202608.txt"),
                   ("SHRA", "SHRD202608.zip"), ("SHRB", "SHRD202608.zip"), ("MACX", "MACX202608.zip"),
                   ("NEST", "TNEST202608.zip"), ("ZERO", "ZERO_202608.dat"), ("EMPT", "EMPT202608.gz"),
                   ("HDRA", "HDRA202608.txt"), ("HDRB", "HDRB202608.txt"), ("XLSX", "XLSX202608.xlsx"),
                   ("SUMM", "SUMM202608.csv"), ("SUMM", "SUMM202608.pdf"), ("GZIN", "GZIN202608.zip")]
        cls.files = os.path.join(cls.tmp, "files.csv")
        with open(cls.files, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ric", "local_name", "action"])
            for ric, name in listing:
                w.writerow([ric, name, "present_head_ok"])
        cls.manifest = os.path.join(cls.tmp, "manifest.csv")
        own = sorted(set(r for r, _ in listing))
        with open(cls.manifest, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ric", "rtype", "status", "own_files"])
            for ric in own:
                w.writerow([ric, "ATS" if ric in ("SHRA", "SHRB", "NEST") else "Broker-Dealer", "own_file", ""])
            w.writerow(["PPPP", "OTC Market Maker", "no_file_links", ""])
            w.writerow(["QQQQ", "OTC Market Maker", "error_curl_6", ""])
        cls.out = os.path.join(cls.tmp, "load_202608")
        cls.code, cls.stdout = run_main(["--files", cls.files, "--raw-dir", raw, "--month", "202608",
                                         "--out-dir", cls.out, "--manifest", cls.manifest])
        cls.m = dict(((r["local_name"], r["member"]), r) for r in read_csv(os.path.join(cls.out, "members.csv")))
        cls.o = dict((r["ric"], r) for r in read_csv(os.path.join(cls.out, "ric_outcomes.csv")))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_exit_and_kinds(self):
        self.assertEqual(self.code, 0, self.stdout)
        want = {("AAAA202608.zip", "AAAA202608.txt"): "detailed",
                ("BBBB202608.zip", "BBBB202608.txt"): "detailed", ("BBBB202608.zip", "BBBB202608.csv"): "summary",
                ("BBBB202608.zip", "BBBB202608.pdf"): "pdf", ("LEER202608.gz", ""): "detailed",
                ("CCCC202608.txt", ""): "detailed_nohdr", ("DDDD202608.csv", ""): "detailed",
                ("TOLD202608.zip", "TOLD202608.dat"): "other", ("EEEE202608.zip", ""): "unreadable",
                ("FFFF202608.txt", ""): "detailed", ("GGGG202608.txt", ""): "detailed",
                ("HHHH202608.txt", ""): "detailed", ("IIII202608.zip", "AAAA202608.txt"): "detailed",
                ("JJJJ202608.pdf", ""): "pdf", ("MMMM202608.txt", ""): "detailed",
                ("NNNN202608.txt", ""): "detailed", ("SHRD202608.zip", "SHRD202608.txt"): "detailed",
                ("MACX202608.zip", "MACX202608.txt"): "detailed",
                ("MACX202608.zip", "__MACOSX/._MACX202608.txt"): "macos_metadata",
                ("TNEST202608.zip", "NEST202608.zip/NEST202608.txt"): "detailed",
                ("ZERO_202608.dat", ""): "zero_notice", ("EMPT202608.gz", ""): "empty",
                ("HDRA202608.txt", ""): "detailed", ("HDRB202608.txt", ""): "detailed",
                ("XLSX202608.xlsx", ""): "spreadsheet", ("SUMM202608.csv", ""): "summary",
                ("SUMM202608.pdf", ""): "pdf", ("GZIN202608.zip", "GZIN202608.txt.gz"): "detailed"}
        self.assertEqual(dict((k, v["kind"]) for k, v in self.m.items()), want)

    def test_counts_and_flags(self):
        m = self.m
        self.assertEqual(m[("AAAA202608.zip", "AAAA202608.txt")]["rows"], "5")
        self.assertEqual(m[("LEER202608.gz", "")]["rows"], "3")
        c = m[("CCCC202608.txt", "")]
        self.assertEqual((c["rows"], c["layout"]), ("2", "no_header"))
        self.assertEqual(m[("DDDD202608.csv", "")]["delimiter"], ",")
        self.assertTrue(m[("TOLD202608.zip", "TOLD202608.dat")]["first_line"].startswith("OLDF|202608|ABC"))
        f = m[("FFFF202608.txt", "")]
        self.assertEqual((f["rows"], f["bad_rows"], f["other_month_rows"], f["dup_key_rows"]), ("5", "1", "1", "1"))
        self.assertIn("LotSizeFlag:XX", f["unlisted_codes"])
        self.assertEqual(m[("GGGG202608.txt", "")]["header_diff"], str(self.diff_pos))
        h = m[("HHHH202608.txt", "")]
        self.assertEqual((h["layout"], h["rows"]), ("trailing_delimiter", "1"))
        i = m[("IIII202608.zip", "AAAA202608.txt")]
        self.assertEqual((i["dup_of"], i["parquet"], i["rows"]), (m[("AAAA202608.zip", "AAAA202608.txt")]["id"], "", "5"))
        mm = m[("MMMM202608.txt", "")]
        self.assertEqual((mm["rows"], mm["max_per_symbol"], mm["symbols_over_240"], mm["dup_key_rows"]),
                         ("241", "241", "1", "1"))
        self.assertEqual(m[("NNNN202608.txt", "")]["ric_mismatch"], "yes")
        s = m[("SHRD202608.zip", "SHRD202608.txt")]
        self.assertEqual((s["ric_attr"], s["rics_in_file"], s["ric_mismatch"]), ("SHRA;SHRB", "SHRA;SHRB", ""))
        n = m[("TNEST202608.zip", "NEST202608.zip/NEST202608.txt")]
        self.assertEqual((n["rows"], n["rics_in_file"]), ("2", "NEST"))
        a, b = m[("HDRA202608.txt", "")], m[("HDRB202608.txt", "")]
        self.assertEqual((a["rows"], a["header_only"], a["parquet"]), ("0", "yes", ""))
        self.assertEqual((b["dup_of"], b["header_only"], b["rows"]), (a["id"], "yes", "0"))
        self.assertEqual(m[("GZIN202608.zip", "GZIN202608.txt.gz")]["rows"], "1")

    def test_parquet_values(self):
        a = self.m[("AAAA202608.zip", "AAAA202608.txt")]
        t = pq.read_table(os.path.join(self.out, a["parquet"]))
        self.assertEqual(t.num_rows, 5)
        self.assertEqual(t.column_names, EXA + ["source_file", "member", "ric_attr"])
        self.assertEqual(str(t.schema.field("Symbol").type), "string")
        self.assertEqual(str(t.schema.field("CvrdOrderSize").type), "double")
        self.assertEqual(t.column("AvgRealSprd50millisec").to_pylist(), [None, None, None, 15.0, 15.0])
        self.assertEqual(t.column("CvrdOrderSize").to_pylist()[0], 1234.5)
        self.assertEqual(t.column("CvrdOrderExctdQty").to_pylist()[4], -25.0)
        self.assertEqual(t.column("FilledOrderWghtdAvgTime").to_pylist(), [None] * 5)
        h = self.m[("HHHH202608.txt", "")]
        th = pq.read_table(os.path.join(self.out, h["parquet"]))
        self.assertEqual(th.column_names, EXA + ["source_file", "member", "ric_attr"])
        self.assertEqual(th.column("FilledOrderWghtdAvgTime").to_pylist(), [48.0])
        n = self.m[("TNEST202608.zip", "NEST202608.zip/NEST202608.txt")]
        tn = pq.read_table(os.path.join(self.out, n["parquet"]))
        self.assertEqual(set(tn.column("member").to_pylist()), {"NEST202608.zip/NEST202608.txt"})

    def test_fill_and_codes(self):
        fill = dict(((r["id"], r["field"]), r) for r in read_csv(os.path.join(self.out, "fill.csv")))
        aid = self.m[("AAAA202608.zip", "AAAA202608.txt")]["id"]
        f = fill[(aid, "AvgRealSprd50millisec")]
        self.assertEqual((f["rows"], f["non_empty"], f["non_numeric"]), ("5", "4", "2"))
        loaded = [r for r in read_csv(os.path.join(self.out, "members.csv")) if r["parquet"]]
        self.assertEqual(len(read_csv(os.path.join(self.out, "fill.csv"))), 55 * len(loaded))
        codes = [r for r in read_csv(os.path.join(self.out, "codes.csv")) if r["id"] == aid and r["field"] == "LotSizeFlag"]
        self.assertEqual(dict((r["value"], r["n"]) for r in codes), {"ROUND": "3", "ODD": "1", "FRACT": "1"})

    def test_outcomes(self):
        want = {"AAAA": "data", "BBBB": "data", "LEER": "data", "CCCC": "data", "DDDD": "data", "OLDF": "nonstandard",
                "EEEE": "nonstandard", "FFFF": "data", "GGGG": "data", "HHHH": "data", "IIII": "data",
                "JJJJ": "summary_only", "KKKK": "not_retrieved", "MMMM": "data", "NNNN": "data", "SHRA": "data",
                "SHRB": "data", "MACX": "data", "NEST": "data", "ZERO": "zero_orders", "EMPT": "zero_orders",
                "HDRA": "zero_orders", "HDRB": "zero_orders", "XLSX": "nonstandard", "SUMM": "summary_only",
                "GZIN": "data", "PPPP": "no_file_links", "QQQQ": "error_curl_6"}
        self.assertEqual(dict((k, v["outcome"]) for k, v in self.o.items()), want)
        self.assertEqual(self.o["NNNN"]["ric_mismatch"], "yes")
        self.assertEqual(self.o["CCCC"]["layouts"], "no_header")
        self.assertEqual(self.o["SHRA"]["detailed_rows"], "2")
        self.assertIn("outcome by reporter type", self.stdout)
        self.assertIn("ATS", self.stdout)

    def test_run_summary(self):
        with open(os.path.join(self.out, "run.json")) as fh:
            rep = json.load(fh)
        self.assertEqual(rep["files_missing"], ["KKKK202608.zip"])
        self.assertEqual(rep["detailed_streams_loaded"], 14)
        self.assertEqual(rep["rows_loaded"], 5 + 2 + 3 + 2 + 1 + 5 + 1 + 1 + 241 + 1 + 2 + 1 + 2 + 1)
        self.assertEqual(len(rep["header_only_streams"]), 2)
        self.assertEqual(rep["content_outcomes"], {"data": 16, "nonstandard": 3, "summary_only": 2,
                                                   "not_retrieved": 1, "zero_orders": 4})
        self.assertIn("MISSING     KKKK KKKK202608.zip", self.stdout)
        self.assertIn("OTHER       TOLD202608.zip TOLD202608.dat", self.stdout)
        self.assertIn("SAME_AS   HDRB202608.txt  ->", self.stdout)
        self.assertNotIn("__MACOSX", self.stdout)
        self.assertIn('r605log "load_v3 v1.1 202608 (', self.stdout)

    def test_only_and_guard(self):
        out2 = os.path.join(self.tmp, "only")
        code, stdout = run_main(["--files", self.files, "--raw-dir", self.raw, "--month", "202608",
                                 "--out-dir", out2, "--only", "LEER"])
        self.assertEqual(code, 0, stdout)
        self.assertEqual([r["local_name"] for r in read_csv(os.path.join(out2, "members.csv"))], ["LEER202608.gz"])
        code, _ = run_main(["--files", self.files, "--raw-dir", self.raw, "--month", "202608", "--out-dir", out2])
        self.assertEqual(code, 1)


class Classify(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(lv.classify(HEADER, "202608")[:4], ("detailed", "|", True, 55))
        self.assertEqual(lv.classify(HEADER.lower(), "202608")[0], "detailed")
        self.assertEqual(lv.classify(HEADER + "|", "202608")[3], 56)
        self.assertEqual(lv.classify(row("X"), "202608")[0], "detailed_nohdr")
        self.assertEqual(lv.classify(row("X", month="202607"), "202608")[0], "other")
        self.assertEqual(lv.classify("RprtEntityCd,Symbol,Sp500", "202608")[0], "summary")
        self.assertEqual(lv.classify("king - No covered orders for period: 202608", "202608")[0], "zero_notice")
        self.assertEqual(lv.classify("Zero Covered Orders", "202608")[0], "zero_notice")
        self.assertEqual(lv.classify("hello", "202608")[0], "other")


if __name__ == "__main__":
    unittest.main()
