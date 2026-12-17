#!/usr/bin/env python3
"""
test_rule605_followup_checks.py

End-to-end tests: generated report files -> rule605_load_v3 (v1.1) ->
rule605_followup_checks. Needs numpy and pyarrow. Run from this directory:

    python3 -m unittest test_rule605_followup_checks -v
"""

import csv
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rule605_followup_checks as fc  # noqa: E402
import rule605_load_v3 as lv  # noqa: E402
from test_rule605_tables import HEADER, doc, mkrow, quiet, read_csv, zbytes  # noqa: E402


def row(q, e, w, eff=0.01, qs=0.02, mid=50.0, eq=0.5, pct=0.0002):
    return {"CvrdOrderCnt": 1, "CvrdOrderSize": 1000, "CvrdOrderQty": q, "CvrdOrderCnclQty": 0, "CvrdOrderExctdQty": e,
            "CvrdOrderExctdAwayQty": w, "ExctdOrderMidPtAvg": mid, "ExctdOrderAvgQuotSprd": qs, "AvgEffctvSprd": eff,
            "AvgEFQPct": eq, "AvgEffctvSprdPct": pct}


class Followup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="r605fu_")
        raw = os.path.join(cls.tmp, "raw")
        os.makedirs(raw)
        reports = {
            "AAAA": [("X", "MXXNN", row(100, 60, 40)), ("Y", "LYNNN", row(100, 60, 40.5)),
                     ("Z", "LNNNN", row(10, 8, 5)), ("V", "MXXNN", row(10, 0, 0))],
            "PPPP": [("X", "MXXNN", row(100, 0, 100, eq=50, pct=0.02)), ("Y", "MXXNN", row(10, 0, 10, eq=50, pct=0.02))],
            "IIII": [("X", "MXXNN", row(100, 100, 100)), ("Y", "MXXNN", row(100, 90, 70)), ("Z", "LYNNN", row(5, 5, 0))]}
        files = os.path.join(cls.tmp, "files.csv")
        with open(files, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ric", "local_name"])
            for ric, rows in reports.items():
                name = ric + "202608.zip"
                lines = [HEADER] + [mkrow(ric, s, "ROUND", "1000", t, v) for s, t, v in rows]
                with open(os.path.join(raw, name), "wb") as out:
                    out.write(zbytes([(ric + "202608.txt", doc(lines))]))
                w.writerow([ric, name])
        cls.load = os.path.join(cls.tmp, "load")
        code, out = quiet(lv.main, ["--files", files, "--raw-dir", raw, "--month", "202608", "--out-dir", cls.load])
        assert code == 0, out
        cls.out = os.path.join(cls.tmp, "out")
        cls.code, cls.stdout = quiet(fc.main, ["--load-dir", cls.load, "--month", "202608", "--out-dir", cls.out])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def table(self, name):
        return dict((r["ric"], r) for r in read_csv(os.path.join(self.out, name)))

    def test_scale(self):
        self.assertEqual(self.code, 0)
        s = self.table("followup_scale.csv")
        self.assertEqual((s["AAAA"]["n_eq"], float(s["AAAA"]["r_eq_median"]), float(s["AAAA"]["r_eff_median"])),
                         ("2", 1.0, 1.0))
        self.assertEqual((float(s["PPPP"]["r_eq_median"]), float(s["PPPP"]["r_eff_median"])), (100.0, 100.0))
        self.assertIn("PPPP n=2 median=100", self.stdout)

    def test_excess(self):
        e = self.table("followup_excess.csv")
        a, i = e["AAAA"], e["IIII"]
        self.assertEqual((a["rows"], a["rows_excess"], a["rows_excess_lt_1"], a["rows_excess_each_within"]),
                         ("4", "2", "1", "2"))
        self.assertEqual(float(a["excess_max"]), 3.0)
        self.assertEqual((i["rows_excess"], i["rows_away"], i["rows_away_le_at"], i["rows_away_eq_at"]),
                         ("2", "2", "2", "1"))
        self.assertEqual(e["PPPP"]["rows_excess"], "0")

    def test_refuses_non_empty_out_dir(self):
        err, sys.stderr = sys.stderr, open(os.devnull, "w")
        try:
            self.assertEqual(fc.main(["--load-dir", self.load, "--month", "202608", "--out-dir", self.out]), 1)
        finally:
            sys.stderr.close()
            sys.stderr = err


if __name__ == "__main__":
    unittest.main()
