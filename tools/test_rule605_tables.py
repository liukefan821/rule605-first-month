#!/usr/bin/env python3
"""
test_rule605_tables.py

End-to-end tests: generated report files -> rule605_load_v3 (v1.1, --manifest)
-> rule605_tables. Needs numpy, pandas and pyarrow, and rule605_load_v3.py in
the same directory. Run from that directory:

    python3 -m unittest test_rule605_tables -v
"""

import contextlib
import csv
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
import rule605_tables as tb  # noqa: E402

EXA = lv.EXA
HEADER = "|".join(EXA)


def mkrow(ric, sym, lot, size, otype, vals, month="202608", dp="T"):
    rec = [dp, ric, month, sym, lot, size, otype] + [""] * 48
    for k, v in vals.items():
        rec[EXA.index(k)] = str(v)
    return "|".join(rec)


def doc(lines):
    return ("\r\n".join(lines) + "\r\n").encode()


def zbytes(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            zf.writestr(name, data)
    return buf.getvalue()


def quiet(fn, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fn(argv)
    return code, buf.getvalue()


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def buckets(first, second=0):
    v = dict((f, 0) for f in EXA[13:21])
    v[EXA[13]], v[EXA[14]] = first, second
    return v


BASE = {"CvrdOrderCnclQty": 0}
R1 = dict(BASE, CvrdOrderCnt=10, CvrdOrderSize=5000, CvrdOrderQty=100, CvrdOrderExctdQty=60, CvrdOrderExctdAwayQty=40,
          ExctdPIOrdersQty=30, ExctdOrderAtQuotQty=20, ExctdOrderOutQuotQty=10, ExctdPIOrderRltvBestPrQty=30,
          ExctdOrderAtBestPrQty=20, ExctdOrderOutBestPrQty=10, AvgEFQPct=0.5, AvgEffctvSprdPct=0.001,
          FilledOrderCnt=7, **buckets(60))
R2 = dict(BASE, CvrdOrderCnt=5, CvrdOrderSize=1000, CvrdOrderQty=50, CvrdOrderExctdQty=0, CvrdOrderExctdAwayQty=50,
          ExctdPIOrdersQty=0, ExctdOrderAtQuotQty=0, ExctdOrderOutQuotQty=0, ExctdPIOrderRltvBestPrQty=0,
          ExctdOrderAtBestPrQty=0, ExctdOrderOutBestPrQty=0, AvgEFQPct=0.3, AvgEffctvSprdPct=0.002, **buckets(0))
R3 = dict(CvrdOrderCnt=4, CvrdOrderSize=100, CvrdOrderQty=2.5, CvrdOrderCnclQty=1, CvrdOrderExctdQty=1,
          CvrdOrderExctdAwayQty=0.5, AvgEFQPct=0, FilledOrderCnt=3, RegExctdOrderQty=10, RegExctdOrderOnXchngQty=5,
          FilledOrderWghtdAvgTime=1.5, **buckets(1))
R4 = dict(BASE, CvrdOrderCnt=2, CvrdOrderSize=8000, CvrdOrderQty=10, CvrdOrderExctdQty=8, CvrdOrderExctdAwayQty=5,
          ExctdPIOrdersQty=8, ExctdOrderAtQuotQty=0, ExctdOrderOutQuotQty=0, ExctdPIOrderRltvBestPrQty=8,
          ExctdOrderAtBestPrQty=0, ExctdOrderOutBestPrQty=0, AvgEFQPct=0.4, AvgEffctvSprdPct=0.0015, **buckets(8))
R5 = dict(CvrdOrderCnt=1.5, CvrdOrderSize=100, CvrdOrderQty=1, CvrdOrderCnclQty=1, CvrdOrderExctdQty=0,
          CvrdOrderExctdAwayQty=0, ExctdOrderMidPtAvg=-1, AvgEffctvSprd=-0.01, **buckets(0))


class Tables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="r605tab_")
        raw = os.path.join(cls.tmp, "raw")
        os.makedirs(raw)

        def put(name, data):
            with open(os.path.join(raw, name), "wb") as fh:
                fh.write(data)

        aaaa = [mkrow("AAAA", "X", "ROUND", "1000", "MXXNN", R1), mkrow("AAAA", "Y", "ODD", "0", "LYNNN", R2),
                mkrow("AAAA", "Z", "FRACT", "0", "LNNNN", R3), mkrow("AAAA", "W", "ROUND", "5000", "MXXNN", R4),
                mkrow("AAAA", "V", "ROUND", "1000", "LYNNN", R5)]
        put("AAAA202608.zip", zbytes([("AAAA202608.txt", doc([HEADER] + aaaa))]))
        b1 = dict(BASE, CvrdOrderCnt=3, CvrdOrderSize=3000, CvrdOrderQty=30, CvrdOrderExctdQty=10,
                  CvrdOrderExctdAwayQty=20, ExctdPIOrdersQty=15, ExctdOrderAtQuotQty=10, ExctdOrderOutQuotQty=5,
                  AvgEFQPct=0.6, AvgEffctvSprdPct=0.003, **buckets(30))
        b2 = dict(BASE, CvrdOrderCnt=2, CvrdOrderSize=500, CvrdOrderQty=10, CvrdOrderExctdQty=4,
                  CvrdOrderExctdAwayQty=6, ExctdPIOrdersQty=5, ExctdOrderAtQuotQty=5, ExctdOrderOutQuotQty=0,
                  AvgEFQPct=0.2, AvgEffctvSprdPct=0.001, **buckets(4, 6))
        put("TBBBB202608.zip", zbytes([("BBBB202608.txt", doc([HEADER, mkrow("BBBB", "A1", "ROUND", "1000.0", "MXXNN", b1),
                                                               mkrow("BBBB", "A2", "ODD", "250", "LYNNN", b2)]))]))
        c1 = dict(BASE, CvrdOrderCnt=1, CvrdOrderSize=100, CvrdOrderQty=1, CvrdOrderExctdQty=1, CvrdOrderExctdAwayQty=0,
                  **buckets(1))
        d2 = dict(BASE, CvrdOrderCnt=1, CvrdOrderSize=400, CvrdOrderQty=5, CvrdOrderExctdQty=5, CvrdOrderExctdAwayQty=0,
                  **buckets(5))
        put("CCCC202608.zip", zbytes([("CCCC202608.txt", doc([
            HEADER, mkrow("CCCC", "C1", "ROUND", "1000", "MXXNN", c1), mkrow("DDDD", "X", "ROUND", "1000", "MXXNN", R1),
            mkrow("DDDD", "D2", "ROUND", "1000", "MXXNN", d2), mkrow("XXXX", "Q9", "ROUND", "1000", "MXXNN", c1)]))]))
        e1 = dict(BASE, CvrdOrderCnt=1, CvrdOrderSize=50, CvrdOrderQty=0.5, CvrdOrderExctdQty=0.5,
                  CvrdOrderExctdAwayQty=0, **buckets(0.5))
        put("EEEE202608.txt", doc([HEADER, mkrow("TEEEE", "E1", "FRACT", "0", "MXXNN", e1)]))
        f = dict(BASE, CvrdOrderCnt=1, CvrdOrderSize=10, CvrdOrderQty=1, CvrdOrderExctdQty=1, CvrdOrderExctdAwayQty=0,
                 FilledOrderCnt=1, **buckets(1))
        put("FFFF202608.zip", zbytes([("FFFF202608.txt", doc([HEADER] + [mkrow("FFFF", s, "ROUND", "1000", "LNNNN", f)
                                                                         for s in ("F1", "F2", "F3")]))]))
        put("FFFF202608.txt", doc([HEADER, mkrow("FFFF", "F9", "ODD", "0", "LNNNN", f)]))
        put("GGGG202608.zip", zbytes([("GGGG202608.txt", doc([HEADER, mkrow("GGGG", "G1", "ROUND", "1000", "MXXNN", c1),
                                                              mkrow("GGGG", "G2", "ROUND", "1000", "MXXNN", c1,
                                                                    month="202607")]))]))
        put("HHHH202608.zip", zbytes([("HHHH202608.txt", doc([HEADER]))]))
        put("IIII_202608.dat", b"iiii - No covered orders for period: 202608\r\n")
        put("JJJJ202608.csv", b"RprtEntityCd,Symbol,Sp500\r\nJJJJ,AAA,Y\r\n")
        put("JJJJ202608.pdf", b"%PDF-1.4 j")

        listing = [("AAAA", "AAAA202608.zip"), ("BBBB", "TBBBB202608.zip"), ("CCCC", "CCCC202608.zip"),
                   ("DDDD", "CCCC202608.zip"), ("EEEE", "EEEE202608.txt"), ("FFFF", "FFFF202608.zip"),
                   ("FFFF", "FFFF202608.txt"), ("GGGG", "GGGG202608.zip"), ("HHHH", "HHHH202608.zip"),
                   ("IIII", "IIII_202608.dat"), ("JJJJ", "JJJJ202608.csv"), ("JJJJ", "JJJJ202608.pdf"),
                   ("KKKK", "KKKK202608.zip")]
        cls.files = os.path.join(cls.tmp, "files.csv")
        with open(cls.files, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ric", "local_name"])
            w.writerows(listing)
        vista = "https://vrs.vista-one-solutions.com/sec605rule.aspx"
        man = [("AAAA", "Broker-Dealer", "own_file", "https://public.s3.com/rule605/aaaa/"),
               ("BBBB", "OTC Market Maker", "own_file", vista),
               ("CCCC", "Broker-Dealer", "own_file", "https://disclosure.bestxstats.com/cccc/"),
               ("DDDD", "Broker-Dealer", "own_file", "https://disclosure.bestxstats.com/cccc/"),
               ("EEEE", "ATS", "own_file", "https://www.eeee.example/605"),
               ("FFFF", "ATS", "own_file", "https://www.example.com/f"),
               ("GGGG", "Broker-Dealer", "own_file", "https://www.example.com/g"),
               ("HHHH", "Broker-Dealer", "own_file", "https://www.example.com/h"),
               ("IIII", "OTC Market Maker", "own_file", "https://www.example.com/i"),
               ("JJJJ", "OTC Market Maker", "own_file", "https://www.example.com/j"),
               ("KKKK", "Broker-Dealer", "own_file", "https://www.example.com/k"),
               ("LLLL", "ATS", "no_file_links", ""),
               ("MMMM", "Broker-Dealer", "challenge", "https://www.example.com/m"),
               ("NNNN", "OTC Market Maker", "error_curl_6", vista)]
        cls.manifest = os.path.join(cls.tmp, "manifest.csv")
        with open(cls.manifest, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ric", "rtype", "status", "url", "own_files"])
            for ric, t, st, u in man:
                w.writerow([ric, t, st, u, ""])
        cls.prev = os.path.join(cls.tmp, "coverage_prev.csv")
        with open(cls.prev, "w", newline="") as fh:
            fh.write("ric,status\nAAAA,own_fetched\nBBBB,own_listed_fetch_failed\nCCCC,no_file_links\n"
                     "DDDD,no_file_links\nLLLL,no_file_links\n")
        cls.tim = os.path.join(cls.tmp, "timeliness.csv")
        with open(cls.tim, "w", newline="") as fh:
            fh.write("ric,class\nCCCC,before_deadline\nDDDD,after_v3\nEEEE,before_deadline\n")
        cls.load = os.path.join(cls.tmp, "load")
        code, out = quiet(lv.main, ["--files", cls.files, "--raw-dir", raw, "--month", "202608",
                                    "--manifest", cls.manifest, "--out-dir", cls.load])
        assert code == 0, out
        cls.out = os.path.join(cls.tmp, "tables")
        cls.code, cls.stdout = quiet(tb.main, ["--load-dir", cls.load, "--manifest", cls.manifest, "--prev", cls.prev,
                                               "--timeliness", cls.tim, "--month", "202608", "--out-dir", cls.out,
                                               "--prev-label", "10/1", "--now-label", "10/19"])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def csv(self, name):
        return read_csv(os.path.join(self.out, name))

    def test_exit_and_run(self):
        self.assertEqual(self.code, 0, self.stdout)
        with open(os.path.join(self.out, "run.json")) as fh:
            rep = json.load(fh)
        self.assertEqual((rep["rics"], rep["rics_with_rows"], rep["rows_analyzed"]), (14, 7, 15))
        self.assertEqual((rep["rows_other_month_excluded"], rep["rows_unmatched_in_shared_streams"]), (1, 1))
        self.assertEqual((rep["multi_stream_rics"], rep["overlap_pairs"], rep["repeated_rows"]), (["FFFF"], 1, 1))
        self.assertIn('r605log "tables 202608 (', self.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.out, "tables.md")))

    def test_t1(self):
        rows = dict((r["group"], r) for r in self.csv("t1_access.csv"))
        a = rows["All"]
        got = dict((k, int(a[k])) for k in ("n", "listed_prev", "listed_prev_or_lm", "listed_now", "data",
                                            "zero_header_only", "zero_notice", "summary_only", "nonstandard",
                                            "not_retrieved", "page_no_own", "not_reached"))
        self.assertEqual(got, {"n": 14, "listed_prev": 2, "listed_prev_or_lm": 4, "listed_now": 11, "data": 7,
                               "zero_header_only": 1, "zero_notice": 1, "summary_only": 1, "nonstandard": 0,
                               "not_retrieved": 1, "page_no_own": 1, "not_reached": 2})
        self.assertEqual((rows["ATS"]["n"], rows["ATS"]["data"], rows["ATS"]["page_no_own"]), ("3", "2", "1"))
        host = dict((r["group"], r) for r in self.csv("t1_access_by_host.csv"))
        v = host["vista-one-solutions.com"]
        self.assertEqual((v["n"], v["data"], v["not_reached"]), ("2", "1", "1"))
        self.assertEqual(host["bestxstats.com/bxstech.com"]["data"], "2")
        self.assertEqual(host["(no url)"]["page_no_own"], "1")

    def test_t2(self):
        t2 = dict((r["ric"], r) for r in self.csv("t2_files.csv"))
        self.assertEqual(sorted(t2), ["AAAA", "BBBB", "CCCC", "DDDD", "EEEE", "FFFF", "GGGG", "HHHH"])
        flag = lambda k: sorted(r for r, v in t2.items() if v[k] == "yes")  # noqa: E731
        self.assertEqual(flag("name_plan_v"), ["AAAA", "CCCC", "FFFF", "GGGG", "HHHH"])
        self.assertEqual(flag("t_prefix_name"), ["BBBB"])
        self.assertEqual(flag("uncompressed"), ["EEEE", "FFFF"])
        self.assertEqual(flag("field2_not_ric"), ["CCCC", "DDDD", "EEEE"])
        self.assertEqual(flag("codes_outside_lists"), ["BBBB"])
        self.assertEqual(flag("other_month_rows"), ["GGGG"])
        self.assertEqual(flag("header_only"), ["HHHH"])
        self.assertEqual(flag("any_deviation"), ["BBBB", "CCCC", "DDDD", "EEEE", "FFFF", "GGGG"])

    def test_t3_values(self):
        t3 = dict((r["ric"], r) for r in self.csv("t3_values.csv"))
        a = t3["AAAA"]
        self.assertEqual((a["rows_negative"], a["negative_fields"], a["nonwhole_counts"]), ("1", "32:1", "1"))
        self.assertEqual((a["rows_outside_group"], a["rows_outside_group_nonzero"]), ("2", "1"))
        self.assertEqual(a["outside_fields"], "36:1;52:1")
        self.assertEqual(t3["BBBB"]["rows"], "2")
        self.assertEqual(t3["GGGG"]["other_month_rows_excluded"], "1")
        self.assertEqual(t3["EEEE"]["rows"], "1")
        self.assertEqual(t3["DDDD"]["rows"], "2")

    def test_t4_relations(self):
        t4 = dict((r["ric"], r) for r in self.csv("t4_relations.csv"))
        a = t4["AAAA"]
        self.assertEqual((a["I1_test"], a["I1_viol"], a["I2_test"], a["I2_viol"]), ("1", "0", "1", "0"))
        self.assertEqual((a["I3_test"], a["I3_viol"], a["I4_test"], a["I4_viol"]), ("5", "1", "5", "1"))
        self.assertEqual((a["P1_n_test"], a["P1_n_disc"], a["P1_n_disc_E"], a["P1_reference"]), ("5", "4", "4", "E"))
        self.assertEqual((a["P2_n_test"], a["P2_reference"], a["P3_reference"]), ("3", "E", "E"))
        b = t4["BBBB"]
        self.assertEqual((b["P1_reference"], b["P2_reference"], b["P3_reference"]), ("E+W", "E+W", "not testable"))
        self.assertEqual(t4["CCCC"]["P1_reference"], "no away executions")
        s = dict((r["relation"], r) for r in self.csv("t4_relations_summary.csv"))
        self.assertEqual((s["I3"]["rics_tested"], s["I3"]["rics_with_violation"]), ("7", "1"))
        self.assertEqual((s["P1"]["ref_E"], s["P1"]["ref_E+W"], s["P1"]["no_away_executions"]), ("2", "1", "4"))
        self.assertEqual((s["P2"]["rics_tested"], s["P3"]["rics_tested"]), ("3", "2"))

    def test_t5_fill(self):
        fill = dict(((r["ric"], r["field"]), r) for r in self.csv("t5_fill.csv"))
        r = fill[("AAAA", "ExctdPIOrderRltvBestPrQty")]
        self.assertEqual((r["n_app"], r["n_fill"], r["n_app_at"], r["n_fill_at"], r["n_app_away"], r["n_fill_away"]),
                         ("3", "3", "2", "2", "1", "1"))
        e = fill[("AAAA", "AvgEFQPct")]
        self.assertEqual((e["n_app"], e["n_fill"], e["n_outside"], e["n_outside_nonzero"]), ("3", "3", "1", "0"))
        f52 = fill[("AAAA", "FilledOrderCnt")]
        self.assertEqual((f52["n_app"], f52["n_fill"], f52["n_outside"], f52["n_outside_nonzero"]), ("1", "1", "1", "1"))
        s = dict((r["field"], r) for r in self.csv("t5_fill_summary.csv"))
        b = s["ExctdPIOrderRltvBestPrQty"]
        self.assertEqual((b["rics_with_applicable_rows"], b["rics_filled_99"], b["rics_partly"], b["rics_empty"]),
                         ("6", "1", "1", "4"))
        self.assertAlmostEqual(float(b["pooled_fill"]), 0.4)

    def test_t6_composition(self):
        comp = dict(((r["ric"], r["dim"], r["cat"]), r) for r in self.csv("t6_composition.csv"))
        self.assertAlmostEqual(float(comp[("AAAA", "lot", "ROUND")]["share"]), 13100 / 14200)
        self.assertAlmostEqual(float(comp[("AAAA", "lot", "FRACT")]["share"]), 100 / 14200)
        self.assertAlmostEqual(float(comp[("AAAA", "type", "MXXNN")]["share"]), 13000 / 14200)
        s = dict(((r["dim"], r["cat"], r["group"]), r) for r in self.csv("t6_composition_summary.csv"))
        all_round = s[("lot", "ROUND", "All")]
        self.assertEqual(all_round["rics"], "7")
        tot_all = 14200 + 3500 + 100 + 5400 + 50 + 30 + 100
        tot_dedup = tot_all - 5000
        round_all = 13100 + 3000 + 100 + 5400 + 30 + 100
        self.assertAlmostEqual(float(all_round["pooled"]), round_all / tot_all)
        self.assertAlmostEqual(float(all_round["pooled_dedup"]), (round_all - 5000) / tot_dedup)

    def test_t7_execution(self):
        ex = dict(((r["ric"], r["lot"]), r) for r in self.csv("t7_execution.csv"))
        r = ex[("AAAA", "ROUND")]
        self.assertAlmostEqual(float(r["eq"]), 55.2 / 113)
        self.assertAlmostEqual(float(r["effpct"]), 0.1195 / 113)
        self.assertAlmostEqual(float(r["pi_share"]), 38 / 68)
        self.assertEqual(ex[("AAAA", "ODD")]["pi_share"], "")
        self.assertAlmostEqual(float(ex[("AAAA", "ALL")]["eq"]), 70.2 / 163)
        self.assertEqual((ex[("AAAA", "FRACT")]["rows"], ex[("AAAA", "FRACT")]["exec_shares"]), ("0", "0.0"))

    def test_overlap_and_multi(self):
        ov = self.csv("overlap_pairs.csv")
        self.assertEqual([(r["ric_a"], r["ric_b"], r["identical_rows"]) for r in ov], [("AAAA", "DDDD", "1")])
        self.assertAlmostEqual(float(ov[0]["share_of_a"]), 0.2)
        self.assertAlmostEqual(float(ov[0]["share_of_b"]), 0.5)
        ms = self.csv("multi_stream.csv")
        self.assertEqual([(r["ric"], r["rows_not_used"]) for r in ms], [("FFFF", "1")])
        self.assertIn("FFFF202608.zip", ms[0]["stream_used"])

    def test_manual_list(self):
        rows = self.csv("manual_check.csv")
        self.assertEqual([(r["ric"], r["outcome"]) for r in rows],
                         [("JJJJ", "summary_only"), ("KKKK", "not_retrieved"), ("LLLL", "no_file_links"),
                          ("MMMM", "challenge"), ("NNNN", "error_curl_6")])
        self.assertEqual(rows[-1]["url"], "https://vrs.vista-one-solutions.com/sec605rule.aspx")
        self.assertIn("manual check list: 5 RICs", self.stdout)

    def test_markdown(self):
        with open(os.path.join(self.out, "tables.md"), encoding="utf-8") as fh:
            md = fh.read()
        self.assertIn("| All | 14 | 2 (14.3%) | 4 (28.6%) | 11 (78.6%) | 7 (50.0%) |", md)
        self.assertIn("## Table 8. RIC pairs with identical rows", md)
        self.assertIn("| AAAA | DDDD | 1 | 20.0 | 50.0 |", md)
        self.assertIn("| bestxstats.com/bxstech.com | 2 | 1 (50.0%) | 2 (100.0%) |", md)
        self.assertIn("| All | 8 | 5 (62.5%) | 6 (75.0%) |", md)

    def test_guard(self):
        code, _ = quiet(tb.main, ["--load-dir", self.load, "--manifest", self.manifest, "--month", "202608",
                                  "--out-dir", self.out])
        self.assertEqual(code, 1)
        code, _ = quiet(tb.main, ["--load-dir", self.tmp, "--manifest", self.manifest, "--month", "202608",
                                  "--out-dir", os.path.join(self.tmp, "x")])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
