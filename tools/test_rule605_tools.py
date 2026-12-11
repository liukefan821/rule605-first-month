#!/usr/bin/env python3
"""
test_rule605_tools.py

Offline tests for rule605_adjudicate.py and rule605_weighted_summary.py.
A local HTTP server on 127.0.0.1 stands in for the report hosts; no external
request is made. Run from the directory that holds the two scripts:

    python3 -m unittest test_rule605_tools -v
"""

import base64
import collections
import contextlib
import csv
import gzip
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rule605_adjudicate as adj  # noqa: E402
import rule605_weighted_summary as ws  # noqa: E402

ROUTES = {}


def listing(*names):
    return ("<html><head><title>Index</title></head><body>" +
            "".join('<a href="%s">%s</a>' % (n, n) for n in names) + "</body></html>").encode()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        r = ROUTES.get(self.path.split("?", 1)[0])
        if r is None:
            r = (404, "text/html", b"<html><title>404 Not Found</title></html>", 0)
        status, ctype, body, delay = r
        if delay:
            time.sleep(delay)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # client gave up (curl --max-time) before a delayed response

    def log_message(self, *a):
        pass

    def log_error(self, *a):
        pass


def run_main(mod, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = mod.main(argv)
    return code, buf.getvalue()


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ------------------------------------------------------------------ unit tests

class UrlFunctions(unittest.TestCase):
    def test_split_keeps_urldefense_v3_semicolon(self):
        f = ("https://urldefense.com/v3/__https://public.s3.com/rule605/avnu/__;!!AbC!dEf$;"
             "https://public.s3.com/rule605/fors/")
        self.assertEqual(adj.split_candidates(f), [
            "https://urldefense.com/v3/__https://public.s3.com/rule605/avnu/__;!!AbC!dEf$",
            "https://public.s3.com/rule605/fors/"])

    def test_urldefense_versions(self):
        self.assertEqual(adj.urldefense_decode(
            "https://urldefense.proofpoint.com/v1/url?u=http://www.example.com/rule605/&k=abc")[0],
            "http://www.example.com/rule605/")
        self.assertEqual(adj.urldefense_decode(
            "https://urldefense.proofpoint.com/v2/url?u=https-3A__public.s3.com_rule605_vgrd_&d=DwMF&c=x")[0],
            "https://public.s3.com/rule605/vgrd/")
        self.assertEqual(adj.urldefense_decode(
            "https://urldefense.com/v3/__https://public.s3.com/rule605/avnu/__;!!AbC!dEf$")[0],
            "https://public.s3.com/rule605/avnu/")
        enc = base64.urlsafe_b64encode(b"&ab").decode().rstrip("=")
        self.assertEqual(adj.urldefense_decode(
            "https://urldefense.com/v3/__http://h.example/x?a=1*b=2&c=**A__;%s!!q!r$" % enc)[0],
            "http://h.example/x?a=1&b=2&c=ab")
        self.assertIsNone(adj.urldefense_decode("https://urldefense.com/v3/__http://h/x*y__;!!q$")[0])

    def test_safelinks_and_redaction(self):
        s = ("https://nam11.safelinks.protection.outlook.com/?url=https%3A%2F%2Fdisclosure.bestxstats.com"
             "%2Fcant%2F605%2F&data=05%7C02%7Cjohn.doe%40example.com%7Cabc&sdata=x&reserved=0")
        url, flags, _ = adj.clean_url(s)
        self.assertEqual(url, "https://disclosure.bestxstats.com/cant/605/")
        self.assertIn("safelinks", flags)
        self.assertNotIn("john.doe", adj.redact(s))

    def test_whitespace_cut(self):
        url, flags, notes = adj.clean_url("https://public.s3.com/rule605/vgrd/ [public.s3.com]")
        self.assertEqual(url, "https://public.s3.com/rule605/vgrd/")
        self.assertEqual(flags, ["ws_ctrl"])

    def test_file_stem_boundary(self):
        new_re, old_re = adj.stem_res("SBSH", "202608")
        text = "TSBSH202608.dat /x/SBSH202608.zip >sbsh202608.pdf<"
        self.assertEqual(sorted(set(m.group(0) for m in new_re.finditer(text))),
                         ["SBSH202608.zip", "sbsh202608.pdf"])
        self.assertEqual([m.group(0) for m in old_re.finditer(text)], ["TSBSH202608.dat"])

    def test_collapse_rules(self):
        rics = {"AVNU", "FORS"}
        raws = ["http://public.s3.com/rule605/avnu", "https://public.s3.com/rule605/avnu/",
                "https://public.s3.com/rule605/AVNU/", "https://public.s3.com/rule605/",
                "https://s3.com/"]
        cands, groups, remaining = adj.collapse("AVNU", raws, rics)
        self.assertEqual([g.rep for g in remaining],
                         ["https://public.s3.com/rule605/avnu/", "https://public.s3.com/rule605/AVNU/",
                          "https://s3.com/"])
        self.assertTrue(all("case_variant" in g.flags for g in remaining[:2]))
        self.assertIn("homepage", remaining[2].flags)
        dropped = dict((g.rep, g.dropped) for g in groups if g.dropped)
        self.assertIn("https://public.s3.com/rule605/", dropped)
        self.assertNotIn("https://s3.com/", dropped)  # different host: not an ancestor
        self.assertEqual([c.role for c in cands][:2], ["variant", "rep"])


# ------------------------------------------------------------------ adjudicator end to end

class Adjudicator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        port = cls.srv.server_address[1]
        B = cls.B = "http://127.0.0.1:%d" % port
        H = "text/html"
        ROUTES.clear()
        ROUTES.update({
            "/aaaa/": (200, H, listing("AAAA202608.zip"), 0),
            "/eeee-old/": (200, H, listing("EEEE202607.zip"), 0),
            "/eeee/": (200, H, listing("EEEE202607.zip", "EEEE202608.zip", "EEEE202608.pdf"), 0),
            "/ffff/a/": (200, H, b"<html><title>FFFF disclosures</title></html>", 0),
            "/gggg/": (200, H, listing("GGGG202608.zip"), 0),
            "/GGGG/": (200, H, listing("GGGG202608.zip"), 0),
            "/hhhh/": (200, H, listing("HHHH202608.zip"), 0),
            "/HHHH/": (200, H, listing("HHHH202608.zip", "HHHH202608.pdf"), 0),
            "/kkkk/sec-rule-605-disclosure.pdf": (200, "application/pdf", b"%PDF-1.4 stub", 0),
            "/kkkk/disclosures-sec-606": (200, H, b"<html><title>Rule 606 Reports</title></html>", 0),
            "/kkkk/605/": (200, H, listing("KKKK202608.zip", "OTHR202608.zip"), 0),
            "/llll/a/": (403, H, b"<html><head><title>Just a moment...</title></head></html>", 0),
            "/llll/b/": (503, H, b"busy", 0),
            "/mmmm/slow/": (200, H, listing("MMMM202608.zip"), 3),
            "/mmmm/ok/": (200, H, listing("MMMM202607.zip"), 0),
            "/nnnn/": (200, H, listing("NNNN202608.zip"), 0),
            "/oooo/": (200, H, listing("TOOOO202608.dat", "OOOO202607.zip"), 0),
            "/rrrr": (200, H, listing("RRRR202608.zip"), 0),
            "/xaaa/": (200, H, listing("XAAA202608.zip", "YBBB202608.zip"), 0),
        })
        enc = base64.urlsafe_b64encode(b"&").decode().rstrip("=")
        v3 = "https://urldefense.com/v3/__%s/nnnn/?a=1*b=2__;%s!!Org!Hash$" % (B, enc)
        v2 = "https://urldefense.proofpoint.com/v2/url?u=%s&d=DwMF&c=x" % (
            (B + "/aaaa/").replace("-", "-2D").replace(":", "-3A").replace("/", "_"))
        sl = ("https://nam11.safelinks.protection.outlook.com/?url=%s&data=05%%7C02%%7Cjane.roe%%40example.com"
              "%%7Cabc&sdata=x&reserved=0" % (B + "/bbbb/").replace(":", "%3A").replace("/", "%2F"))
        sl_bad = "https://nam11.safelinks.protection.outlook.com/?data=05%7Cabc&reserved=0"
        https = B.replace("http://", "https://")
        reg = [
            ("AAAA", [B + "/aaaa/"]),
            ("BBBB", [sl]),
            ("CCCC", [B + "/cccc", B + "/cccc/"]),
            ("DDDD", [B + "/", B + "/dddd/"]),
            ("EEEE", [B + "/eeee-old/", B + "/eeee/"]),
            ("FFFF", [B + "/ffff/a/", B + "/ffff-b/"]),
            ("GGGG", [B + "/gggg/", B + "/GGGG/"]),
            ("HHHH", [B + "/hhhh/", B + "/HHHH/"]),
            ("IIII", [v2]),
            ("JJJJ", [B + "/jjjj/ [127.0.0.1]"]),
            ("KKKK", [B + "/kkkk/sec-rule-605-disclosure.pdf", B + "/kkkk/disclosures-sec-606", B + "/kkkk/605/"]),
            ("LLLL", [B + "/llll/a/", B + "/llll/b/"]),
            ("MMMM", [B + "/mmmm/slow/", B + "/mmmm/ok/"]),
            ("NNNN", [v3, B + "/nnnn-x/"]),
            ("OOOO", [B + "/oooo/", B + "/oooo2/"]),
            ("PPPP", [B + "/pppp/", B + "/pppp2/"]),
            ("QQQQ", []),
            ("RRRR", [https + "/rrrr/", B + "/rrrr", B + "/rrrr-x/"]),
            ("TTTT", ["ftp://127.0.0.1/tttt/"]),
            ("UUUU", [B + "/uuuu/"]),
            ("VVVV", [B + "/vvvv/ [127.0.0.1]"]),
            ("WWWW", [sl_bad]),
            ("XAAA", [B + "/xaaa/"]),
            ("YBBB", [B + "/xaaa/"]),
        ]
        cls.tmp = tempfile.mkdtemp(prefix="r605t_")
        cls.registered = os.path.join(cls.tmp, "registered_urls_universe.csv")
        fields = ["ric", "firm", "detail_url", "page_file", "action", "http_status", "page_bytes",
                  "challenge", "n_candidates", "candidates", "checked_at_utc"]
        with open(cls.registered, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            for ric, cands in reg:
                w.writerow({"ric": ric, "firm": "Firm %s, Inc." % ric, "page_file": ric + ".html",
                            "action": "error" if ric == "QQQQ" else "cached", "challenge": "",
                            "n_candidates": 3 if ric == "UUUU" else len(cands),
                            "candidates": ";".join(cands)})
        cls.universe = os.path.join(cls.tmp, "firms_universe.csv")
        with open(cls.universe, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ric", "firm", "type"])
            for ric, _ in reg:
                w.writerow([ric, "Firm %s, Inc." % ric, "OTC Market Maker" if ric < "M" else "ATS"])
            w.writerow(["SSSS", "Firm SSSS", "ATS"])
        cls.overrides = os.path.join(cls.tmp, "overrides_universe_merged.csv")
        with open(cls.overrides, "w", newline="") as fh:
            fh.write("ric,url\nAAAA,%s/aaaa/\nPPPP,%s/pppp2/\nVVVV,%s/vvvv/ [127.0.0.1]\nPPPP,%s/pppp/\n"
                     % (B, B, B, B))
        cls.out = os.path.join(cls.tmp, "adj_run")
        t0 = time.monotonic()
        cls.code, cls.stdout = run_main(adj, [
            "run", "--registered", cls.registered, "--overrides", cls.overrides, "--universe", cls.universe,
            "--month", "202608", "--out-dir", cls.out, "--sleep", "0", "--retries", "1", "--timeout", "1",
            "--deadline-utc", "2999-01-01T00:00:00Z"])
        cls.elapsed = time.monotonic() - t0
        cls.dec = dict((r["ric"], r) for r in read_csv(os.path.join(cls.out, "decisions.csv")))

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_exit_code_and_outputs(self):
        self.assertEqual(self.code, 0, self.stdout)
        for f in ("candidates.csv", "decisions.csv", "overrides_auto.csv", "manual_check.csv",
                  "manual_check.md", "pathology_counts.csv", "run.json"):
            self.assertTrue(os.path.exists(os.path.join(self.out, f)), f)

    def test_decisions(self):
        want = {
            "AAAA": ("HAS_OVERRIDE", "AUTO_MECH_SINGLE"), "BBBB": ("AUTO_MECH_SINGLE", None),
            "CCCC": ("AUTO_MECH_SINGLE", None), "DDDD": ("AUTO_MECH_SINGLE", None),
            "EEEE": ("AUTO_UNIQUE_HIT", None), "FFFF": ("MANUAL_NO_HIT", None),
            "GGGG": ("AUTO_IDENTICAL_HITS", None), "HHHH": ("MANUAL_MULTI_HIT", None),
            "IIII": ("MANUAL_FOREIGN_RIC_PATH", None), "JJJJ": ("AUTO_MECH_SINGLE", None),
            "KKKK": ("AUTO_UNIQUE_HIT", None), "LLLL": ("RETRY_PROBE", None), "MMMM": ("RETRY_PROBE", None),
            "NNNN": ("AUTO_UNIQUE_HIT", None), "OOOO": ("MANUAL_NO_HIT", None),
            "PPPP": ("HAS_OVERRIDE", "MANUAL_NOT_PROBED"), "QQQQ": ("DETAIL_UNAVAILABLE", None),
            "RRRR": ("AUTO_UNIQUE_HIT", None), "SSSS": ("NOT_HARVESTED", None),
            "TTTT": ("MANUAL_NO_VALID", None), "UUUU": ("AUTO_MECH_SINGLE", None),
            "VVVV": ("HAS_OVERRIDE", "AUTO_MECH_SINGLE"), "WWWW": ("MANUAL_UNWRAP_FAILED", None),
            "XAAA": ("AUTO_MECH_SINGLE", None), "YBBB": ("AUTO_UNIQUE_HIT", None),
        }
        got = dict((k, (v["decision"], v["basis_decision"])) for k, v in self.dec.items())
        for ric, (d, basis) in want.items():
            self.assertEqual(got[ric][0], d, ric)
            if basis:
                self.assertEqual(got[ric][1], basis, ric)

    def test_picks(self):
        B = self.B
        auto = dict((r["ric"], r["url"]) for r in read_csv(os.path.join(self.out, "overrides_auto.csv")))
        self.assertEqual(auto, {
            "BBBB": B + "/bbbb/", "CCCC": B + "/cccc/", "DDDD": B + "/dddd/", "EEEE": B + "/eeee/",
            "GGGG": B + "/gggg/", "JJJJ": B + "/jjjj/", "KKKK": B + "/kkkk/605/",
            "NNNN": B + "/nnnn/?a=1&b=2", "RRRR": B + "/rrrr", "UUUU": B + "/uuuu/",
            "XAAA": B + "/xaaa/", "YBBB": B + "/xaaa/"})

    def test_override_checks(self):
        self.assertEqual(self.dec["AAAA"]["override_check"], "agree")
        self.assertEqual(self.dec["VVVV"]["override_check"], "agree")
        self.assertEqual(self.dec["PPPP"]["override_check"], "among_remaining")

    def test_manual_checklist(self):
        rows = read_csv(os.path.join(self.out, "manual_check.csv"))
        self.assertEqual([r["ric"] for r in rows], ["IIII", "WWWW", "HHHH", "TTTT", "FFFF", "OOOO"])
        oooo = [r for r in rows if r["ric"] == "OOOO"][0]
        self.assertIn("old=TOOOO202608.dat", oooo["c1_info"])
        self.assertEqual(oooo["probe_before_deadline"], "yes")
        md = read_text(os.path.join(self.out, "manual_check.md"))
        self.assertIn("## A. 需人工判定：6", md)
        self.assertIn("detail/IIII.html", md)
        self.assertIn("`ftp://127.0.0.1/tttt/` — invalid", md)
        self.assertIn("## B. 需重跑 probe：2", md)
        self.assertIn("## C. 详情页不可用或未收录：2", md)

    def test_candidates_and_privacy(self):
        rows = read_csv(os.path.join(self.out, "candidates.csv"))
        text = read_text(os.path.join(self.out, "candidates.csv"))
        self.assertNotIn("jane.roe", text)
        k = [r for r in rows if r["ric"] == "KKKK"]
        flags = ",".join(r["cand_flags"] + "," + r["probe_flags"] for r in k)
        for f in ("static_pdf", "rule606", "pdf_content", "title_rule606", "lists_other_ric_files"):
            self.assertIn(f, flags)
        r = [x for x in rows if x["ric"] == "RRRR" and x["role"] == "rep"][0]
        self.assertRegex(r["attempts"], r"^https://127\.0\.0\.1:[0-9]+/rrrr/ -> (error|retryable)")
        self.assertEqual(r["probe_url"], self.B + "/rrrr")
        m = [x for x in rows if x["ric"] == "MMMM" and x["role"] == "rep"][0]
        self.assertIn("tries=2", m["attempts"])

    def test_run_report(self):
        rep = read_json(os.path.join(self.out, "run.json"))
        self.assertEqual(rep["n_candidates_mismatch"], [["UUUU", 3, 1]])
        self.assertEqual(rep["overrides"]["unique_rics"], 3)
        self.assertEqual(len(rep["overrides"]["conflicting_duplicates"]), 1)
        self.assertEqual([d["ric"] for d in rep["overrides"]["dirty_urls"]], ["VVVV"])
        self.assertEqual(rep["pending_rics"], 22)
        self.assertIn('r605log "adjudicate 202608', self.stdout)
        self.assertNotIn("<n>", self.stdout)

    def test_pathology_counts(self):
        rows = dict(((r["flag"], r["level"]), r) for r in read_csv(os.path.join(self.out, "pathology_counts.csv")))
        self.assertEqual(rows[("safelinks", "candidate")]["rics"], "BBBB;WWWW")
        self.assertEqual(rows[("urldefense&path_other_ric", "group")]["rics"], "IIII")
        self.assertEqual(rows[("ws_ctrl", "candidate")]["rics"], "JJJJ;VVVV")
        self.assertEqual(rows[("case_variant", "group")]["rics"], "GGGG;HHHH")
        self.assertEqual(rows[("parent_dir", "group")]["rics"], "DDDD")
        self.assertEqual(rows[("homepage", "candidate")]["category"], "P7")

    def test_out_dir_guard(self):
        code, _ = run_main(adj, ["run", "--registered", self.registered, "--month", "202608",
                                 "--out-dir", self.out, "--probe-scope", "none"])
        self.assertEqual(code, 1)

    def test_merge(self):
        B = self.B
        rows = read_csv(os.path.join(self.out, "manual_check.csv"))
        picks = {"HHHH": "2", "FFFF": "1", "OOOO": "NONE", "IIII": B + "/iiii/"}
        filled = os.path.join(self.tmp, "manual_filled.csv")
        with open(filled, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            for r in rows:
                r["pick"] = picks.get(r["ric"], "")
                w.writerow(r)
        out = os.path.join(self.tmp, "overrides_v3.csv")
        code, stdout = run_main(adj, ["merge", "--overrides", self.overrides,
                                      "--auto", os.path.join(self.out, "overrides_auto.csv"),
                                      "--manual", filled, "--registered", self.registered,
                                      "--out", out, "--clean-existing"])
        self.assertEqual(code, 0, stdout)
        merged = [(r["ric"], r["url"]) for r in read_csv(out)]
        d = dict(merged)
        self.assertEqual(len(merged), len(d))
        self.assertEqual(len(d), 18)
        self.assertEqual(d["PPPP"], B + "/pppp/")
        self.assertEqual(d["VVVV"], B + "/vvvv/")
        self.assertEqual(d["HHHH"], B + "/HHHH/")
        self.assertEqual(d["FFFF"], B + "/ffff/a/")
        self.assertEqual(d["IIII"], B + "/iiii/")
        self.assertNotIn("OOOO", d)
        self.assertEqual([r["ric"] for r in read_csv(os.path.join(self.tmp, "overrides_v3_none.csv"))], ["OOOO"])
        self.assertEqual([r["ric"] for r in read_csv(os.path.join(self.tmp, "overrides_v3_changes.csv"))], ["VVVV"])
        self.assertIn("registry RICs without an override row (NONE excluded): 5", stdout)

        second = os.path.join(self.tmp, "manual_second.csv")
        with open(second, "w", newline="") as fh:
            fh.write("ric,pick,c1_url\nTTTT,%s/tttt/,\nHHHH,1,%s/HHHH/\n" % (B, B))
        out3 = os.path.join(self.tmp, "overrides_two_files.csv")
        code, stdout = run_main(adj, ["merge", "--overrides", self.overrides,
                                      "--auto", os.path.join(self.out, "overrides_auto.csv"),
                                      "--manual", filled, "--manual", second, "--out", out3])
        self.assertEqual(code, 0, stdout)
        d3 = dict((r["ric"], r["url"]) for r in read_csv(out3))
        self.assertEqual(d3["TTTT"], B + "/tttt/")
        self.assertEqual(d3["HHHH"], B + "/HHHH/")

        bad = os.path.join(self.tmp, "manual_conflict.csv")
        with open(bad, "w", newline="") as fh:
            fh.write("ric,pick,c1_url\nAAAA,1,%s/other/\n" % B)
        out2 = os.path.join(self.tmp, "overrides_conflict.csv")
        code, stdout = run_main(adj, ["merge", "--overrides", self.overrides, "--manual", bad, "--out", out2])
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(out2))


# ------------------------------------------------------------------ weighted summary

HEADER = (["DsgntParticipant", "RprtEntityCd", "RptDate", "Symbol", "LotSizeFlag", "OrderSize", "OrderType",
           "CvrdOrderCnt", "CvrdOrderSize", "CvrdOrderQty", "CvrdOrderCnclQty", "CvrdOrderExctdQty"]
          + ["F%d" % i for i in range(13, 56)] + ["source_file"])

ROWS = (
    # ric, symbol, lot, order size, order type, executed qty, file
    [("XXAA", "A", "FRACT", "0", "MXXNN", "4", "XXAA202608.zip"),
     ("XXAA", "B", "FRACT", "0", "LYNNN", "6", "XXAA202608.zip"),
     ("XXAA", "A", "ODD", "0", "MXXNN", "30", "XXAA202608.zip"),
     ("XXAA", "A", "ROUND", "1000", "MXXNN", "60", "XXAA202608.zip"),
     ("XXAA", "B", "ROUND", "1000", "LNNNN", " ", "XXAA202608.zip"),
     ("XXAA", "C", "ROUND", "1000", "LNNNN", "abc", "XXAA202608.zip"),
     ("XXAA", "D", "ROUND", "1000", "LNNNN", "-5", "XXAA202608.zip"),
     ("XXBB", "A", "ODD", "0", "MXXNN", "0", "XXBB202608.zip"),
     ("XXBB", "B", "ODD", "0", "MXXNN", "0", "XXBB202608.zip"),
     ("XXCC", "E", "ROUND", "1000", "MXXNN", "10", "XXCC202608.zip"),
     ("XXCC", "E", "ROUND", "1000", "MXXNN", "30", "XXCC202608.zip"),
     ("XXCC", "F", "ROUND", "1000", "ZZZZZ", "60", "XXCC202608_b.zip")]
    + [("XXDD", "G", "ROUND", str(k), "MXXNN", "1", "XXDD202608.zip") for k in range(241)])


def tidy_rows():
    for ric, sym, lot, osz, otype, q, f in ROWS:
        r = ["T", ric, "202608", sym, lot, osz, otype, "1", "100", "100", "0", q] + ["1"] * 43 + [f]
        assert len(r) == len(HEADER)
        yield r


def load_v2_style_summary(path):
    """Record shares per file rounded to 6 decimals, as rule605_load_v2.py writes them."""
    per = collections.OrderedDict()
    for r in tidy_rows():
        per.setdefault(r[-1], []).append(r)
    keys, out = ["file", "RprtEntityCd", "RptDate", "records", "symbols"], []
    for f, rows in per.items():
        s = {"file": f, "RprtEntityCd": rows[0][1], "RptDate": "202608", "records": len(rows),
             "symbols": len(set(x[3] for x in rows))}
        for name, i in (("LotSizeFlag", 4), ("OrderType", 6)):
            c = collections.Counter(x[i] for x in rows)
            for k, n in c.most_common():
                s["%s:%s" % (name, k)] = round(n / len(rows), 6)
        for k in s:
            if k not in keys:
                keys.append(k)
        out.append(s)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(out)


class WeightedSummary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="r605w_")
        cls.tidy = os.path.join(cls.tmp, "tidy_202608.csv.gz")
        with gzip.open(cls.tidy, "wt", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(HEADER)
            for r in tidy_rows():
                w.writerow(r)
        cls.summary = os.path.join(cls.tmp, "summary_202608.csv")
        load_v2_style_summary(cls.summary)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_ws(self, tidy, tag, summary=None):
        p = lambda n: os.path.join(self.tmp, "%s_%s" % (tag, n))
        argv = ["--tidy", tidy, "--wide", p("wide.csv"), "--long", p("long.csv"), "--md", p("t.md"),
                "--qc", p("qc.json")]
        if summary:
            argv += ["--summary-in", summary, "--summary-out", p("summary_qtyw.csv")]
        code, out = run_main(ws, argv)
        self.assertEqual(code, 0, out)
        wide = dict((r["ric"], r) for r in read_csv(p("wide.csv")))
        return wide, read_json(p("qc.json")), p, out

    def test_hand_computed_shares(self):
        wide, qc, p, _ = self.run_ws(self.tidy, "csv", self.summary)
        a = wide["XXAA"]
        self.assertAlmostEqual(float(a["qtyw:LotSizeFlag:FRACT"]), 0.10)
        self.assertAlmostEqual(float(a["qtyw:LotSizeFlag:ODD"]), 0.30)
        self.assertAlmostEqual(float(a["qtyw:LotSizeFlag:ROUND"]), 0.60)
        self.assertAlmostEqual(float(a["qtyw:OrderType:MXXNN"]), 0.94)
        self.assertAlmostEqual(float(a["qtyw:OrderType:LYNNN"]), 0.06)
        self.assertEqual(float(a["qtyw:OrderType:LNNNN"]), 0.0)
        self.assertEqual((a["weight_blank"], a["weight_nonnum"], a["weight_negative"]), ("1", "1", "1"))
        self.assertEqual(float(a["weight_sum"]), 100.0)
        self.assertEqual(wide["XXBB"]["qtyw:LotSizeFlag:ODD"], "")          # total weight 0 -> undefined
        self.assertEqual(wide["XXBB"]["weight_zero_rows"], "2")
        c = wide["XXCC"]
        self.assertAlmostEqual(float(c["qtyw:OrderType:MXXNN"]), 0.40)
        self.assertAlmostEqual(float(c["qtyw:OrderType:ZZZZZ"]), 0.60)
        self.assertEqual(c["source_files"], "XXCC202608.zip;XXCC202608_b.zip")
        self.assertEqual(c["dup_key_rows"], "1")
        self.assertEqual(wide["XXDD"]["symbols_over_240"], "1")
        self.assertEqual(qc["unlisted_codes"]["OrderType"], ["ZZZZZ"])
        for ric in ("XXAA", "XXCC", "XXDD"):
            for d in ("LotSizeFlag", "OrderType"):
                self.assertAlmostEqual(qc["per_ric"][ric]["qtyw_sum_check"][d], 1.0)

    def test_record_share_check_against_summary(self):
        _, qc, p, _ = self.run_ws(self.tidy, "chk", self.summary)
        s = qc["summary_check"]
        self.assertGreater(s["values_compared"], 0)
        self.assertLessEqual(s["max_abs_diff"], 1e-6)
        self.assertEqual(s["n_above_tolerance"], 0)
        out = read_csv(p("summary_qtyw.csv"))
        self.assertFalse(any(k.startswith("LotSizeFlag:") for k in out[0]))
        per_file = dict((r["file"], r) for r in out)
        self.assertAlmostEqual(float(per_file["XXCC202608.zip"]["qtyw:OrderType:MXXNN"]), 1.0)
        self.assertAlmostEqual(float(per_file["XXCC202608_b.zip"]["qtyw:OrderType:ZZZZZ"]), 1.0)

        rows = read_csv(self.summary)
        rows[0]["LotSizeFlag:FRACT"] = str(float(rows[0]["LotSizeFlag:FRACT"]) + 0.01)
        bad = os.path.join(self.tmp, "summary_bad.csv")
        with open(bad, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        _, qc2, _, _ = self.run_ws(self.tidy, "bad", bad)
        self.assertEqual(qc2["summary_check"]["n_above_tolerance"], 1)

    def test_markdown(self):
        _, _, p, _ = self.run_ws(self.tidy, "md")
        md = read_text(p("t.md"))
        self.assertIn("| XXAA | 7 | 100 | 1/1/1 | 10.00% | 30.00% | 60.00% |", md)
        self.assertIn("| XXBB | 2 | 0 | 0/0/0 | n/a | n/a | n/a |", md)

    @unittest.skipUnless(importlib.util.find_spec("pyarrow") is not None, "pyarrow not installed")
    def test_parquet_matches_csv(self):
        import pyarrow.csv as pv
        import pyarrow.parquet as pq
        pqt = os.path.join(self.tmp, "tidy_202608.parquet")
        pq.write_table(pv.read_csv(self.tidy), pqt)  # the same call rule605_load_v2.py makes
        w_csv, _, _, _ = self.run_ws(self.tidy, "c2")
        w_pq, _, _, _ = self.run_ws(pqt, "pq")
        self.assertEqual(w_csv, w_pq)


if __name__ == "__main__":
    unittest.main()
