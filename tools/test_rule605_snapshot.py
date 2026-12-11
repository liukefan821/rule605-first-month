#!/usr/bin/env python3
"""
test_rule605_snapshot.py

Offline tests for rule605_snapshot.py. A local HTTP server on 127.0.0.1 stands
in for the report hosts; one case uses an unresolvable .invalid host. Proxies
are bypassed for the curl subprocesses (NO_PROXY=*). Run from the directory
that holds the script:

    python3 -m unittest test_rule605_snapshot -v
"""

import collections
import contextlib
import csv
import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rule605_snapshot as snap  # noqa: E402

ROUTES = {}
HITS = collections.Counter()
LM = "Wed, 30 Sep 2026 21:15:00 GMT"


def zip_bytes(member, text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member, text)
    return buf.getvalue()


def page(*hrefs, extra=""):
    return ("<html><head><title>Index</title></head><body>" +
            "".join('<a href="%s">%s</a><br>' % (h, h) for h in hrefs) + extra + "</body></html>").encode()


class Handler(BaseHTTPRequestHandler):
    def route(self):
        path = self.path.split("?", 1)[0]
        HITS[(self.command, path)] += 1
        r = ROUTES.get(path)
        if callable(r):
            r = r(HITS[(self.command, path)])
        return r or (404, "text/html", b"<html><title>404 Not Found</title></html>", {})

    def reply(self, body_too):
        status, ctype, body, hdrs = self.route()
        try:
            if status == 200 and self.headers.get("Range") == "bytes=0-0" and body:
                self.send_response(206)
                self.send_header("Content-Range", "bytes 0-0/%d" % len(body))
                body = body[:1]
            else:
                self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in hdrs.items():
                self.send_header(k, v)
            self.end_headers()
            if body_too:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        self.reply(True)

    def do_HEAD(self):
        self.reply(False)

    def log_message(self, *a):
        pass

    def log_error(self, *a):
        pass


def run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = snap.main(argv)
    return code, buf.getvalue()


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class Snapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["NO_PROXY"] = "*"
        os.environ["no_proxy"] = "*"
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        B = cls.B = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        H, Z = "text/html", "application/zip"
        ROUTES.clear()
        HITS.clear()
        cls.files = {}

        def f(path, name, body, ctype=Z):
            ROUTES[path] = (200, ctype, body, {"Last-Modified": LM})
            cls.files[name] = body

        ROUTES["/r/aaaa"] = (200, H, page("AAAA202608.zip", "AAAA202608.csv", "AAAA202607.zip"), {})
        f("/r/aaaa/AAAA202608.zip", "AAAA202608.zip", zip_bytes("AAAA202608.txt", "T|AAAA\r\n"))
        f("/r/aaaa/AAAA202608.csv", "AAAA202608.csv", b"RprtEntityCd\r\nAAAA\r\n", "text/csv")
        ROUTES["/b/"] = (200, H, b"<html><a href='BBBB202608.zip'>Aug</a></html>", {})
        f("/b/BBBB202608.zip", "BBBB202608.zip", zip_bytes("b.txt", "T|BBBB\r\n"))
        js = ('<html><script>var files=["%s\\/c\\/files\\/CCCC202608.zip"];</script></html>'
              % B.replace("/", "\\/")).encode()
        ROUTES["/c/page"] = (200, H, js, {})
        f("/c/files/CCCC202608.zip", "CCCC202608.zip", zip_bytes("c.txt", "T|CCCC\r\n"))
        ROUTES["/d/"] = (200, H, b"<html><table><tr><td>DDDD202608</td><td><button>get</button></td></tr></table></html>", {})
        ROUTES["/s/"] = (200, H, page("EEEE202608.zip", "FFFF202608.zip"), {})
        f("/s/EEEE202608.zip", "EEEE202608.zip", zip_bytes("e.txt", "T|EEEE\r\n"))
        f("/s/FFFF202608.zip", "FFFF202608.zip", zip_bytes("f.txt", "T|FFFF\r\n"))
        ROUTES["/h/"] = (200, H, page("HHHH202607.zip"), {})
        ROUTES["/i/"] = (200, H, b"<html><body>Rule 605 reports are available on request. Download the .zip file.</body></html>", {})
        ROUTES["/k/"] = (403, H, b"<html><head><title>Just a moment...</title></head></html>", {})
        ROUTES["/l"] = (301, H, b"", {"Location": "/l/list/"})
        ROUTES["/l/list/"] = (200, H, page("LLLL202608.zip"), {})
        f("/l/list/LLLL202608.zip", "LLLL202608.zip", zip_bytes("l.txt", "T|LLLL\r\n"))
        ROUTES["/m/page.html"] = (200, H, b'<html><head><base href="/m/files/"></head><a href="MMMM202608.zip">z</a></html>', {})
        f("/m/files/MMMM202608.zip", "MMMM202608.zip", zip_bytes("m.txt", "T|MMMM\r\n"))
        ROUTES["/n/"] = (200, H, page("Rule605_202608.zip"), {})
        ROUTES["/o/disclosure.pdf"] = (200, "application/pdf", b"%PDF-1.4 disclosure", {})
        ROUTES["/p/"] = (200, H, page("PPPP202608.zip"), {})
        ROUTES["/p/PPPP202608.zip"] = (200, H, b"<html>temporarily unavailable</html>", {})
        ROUTES["/r2/"] = (200, H, page("RRRR202608.csv"), {})
        f("/r2/RRRR202608.csv", "RRRR202608.csv", b"RprtEntityCd\r\nRRRR\r\n", "text/csv")
        ROUTES["/g/"] = (200, H, page("TSSSS202608.zip", "SSSS_Aug2026.pdf", "TSSSS202607.zip"), {})
        f("/g/TSSSS202608.zip", "TSSSS202608.zip", zip_bytes("s.txt", "T|SSSS\r\n"))
        f("/g/SSSS_Aug2026.pdf", "SSSS_Aug2026.pdf", b"%PDF-1.5 ssss", "application/pdf")
        ROUTES["/u/"] = (200, H, b'<html><a href="get.aspx?id=1&amp;f=UUUU202608.zip">August 2026</a></html>', {})
        f("/u/get.aspx", "UUUU202608.zip", zip_bytes("u.txt", "T|UUUU\r\n"))
        ROUTES["/v/"] = (200, H, b"<html><a href=VVVV202608.zip>v</a></html>", {})
        f("/v/VVVV202608.zip", "VVVV202608.zip", zip_bytes("v.txt", "T|VVVV\r\n"))
        listing_w = page("WWWW202608.zip")
        ROUTES["/x/XXXX202608.zip"] = (200, "application/zip", zip_bytes("x.txt", "T|XXXX\r\n"), {})
        ROUTES["/w/"] = lambda n: (503, H, b"busy", {}) if n == 1 else (200, H, listing_w, {})
        f("/w/WWWW202608.zip", "WWWW202608.zip", zip_bytes("w.txt", "T|WWWW\r\n"))

        urls = collections.OrderedDict([
            ("AAAA", "/r/aaaa"), ("BBBB", "/b/"), ("CCCC", "/c/page"), ("DDDD", "/d/"), ("EEEE", "/s/"),
            ("FFFF", "/s/"), ("GGGG", "/s/"), ("HHHH", "/h/"), ("IIII", "/i/"), ("JJJJ", "/j/"), ("KKKK", "/k/"),
            ("LLLL", "/l"), ("MMMM", "/m/page.html"), ("NNNN", "/n/"), ("OOOO", "/o/disclosure.pdf"),
            ("PPPP", "/p/"), ("QQQQ", None), ("RRRR", "/r2/"), ("SSSS", "/g/"), ("TTTT", "http://nonexistent.invalid/x"),
            ("UUUU", "/u/"), ("VVVV", "/v/"), ("WWWW", "/w/"),
            ("XXXX", "/x/XXXX202608.zip")])
        cls.tmp = tempfile.mkdtemp(prefix="r605snap_")
        cls.rics = os.path.join(cls.tmp, "firms_universe.csv")
        with open(cls.rics, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ric", "firm", "type"])
            for ric in urls:
                w.writerow([ric, "Firm " + ric, "ATS" if ric in ("EEEE", "FFFF", "GGGG") else "Broker-Dealer"])
            w.writerow(["AAAA", "Firm AAAA", "OTC Market Maker"])
        cls.ovr = os.path.join(cls.tmp, "overrides.csv")
        with open(cls.ovr, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ric", "url"])
            for ric, u in urls.items():
                if u:
                    w.writerow([ric, u if u.startswith("http") else B + u])
        cls.prev = os.path.join(cls.tmp, "coverage_prev.csv")
        with open(cls.prev, "w", newline="") as fh:
            fh.write("ric,status\nAAAA,own_listed_fetch_failed\nCCCC,no_file_links\nDDDD,no_file_links\n"
                     "GGGG,other_ric_only\n")
        cls.fetch = os.path.join(cls.tmp, "raw")
        os.makedirs(cls.fetch)
        with open(os.path.join(cls.fetch, "RRRR202608.csv"), "wb") as fh:
            fh.write(cls.files["RRRR202608.csv"])
        cls.out = os.path.join(cls.tmp, "snapshot_202608")
        cls.code, cls.stdout = run_main(["--rics", cls.rics, "--overrides", cls.ovr, "--month", "202608",
                                         "--out-dir", cls.out, "--fetch", cls.fetch, "--head", "--prev", cls.prev,
                                         "--sleep", "0", "--retries", "1", "--timeout", "5"])
        cls.hits_shared = HITS[("GET", "/s/")]
        cls.man = dict((r["ric"], r) for r in read_csv(os.path.join(cls.out, "manifest.csv")))
        cls.frows = read_csv(os.path.join(cls.out, "files.csv"))

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_exit_and_outputs(self):
        self.assertEqual(self.code, 0, self.stdout)
        for name in ("manifest.csv", "files.csv", "pages.csv", "run.json", "crosstab.csv"):
            self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)
        self.assertFalse(os.path.exists(os.path.join(self.out, ".tmp")))
        self.assertIn('r605log "snapshot 202608 (', self.stdout)

    def test_statuses(self):
        want = {"AAAA": "own_file", "BBBB": "own_file", "CCCC": "own_file", "DDDD": "own_mention",
                "EEEE": "own_file", "FFFF": "own_file", "GGGG": "other_ric_only", "HHHH": "no_month_files",
                "IIII": "no_file_links", "JJJJ": "error_http_404", "KKKK": "challenge", "LLLL": "own_file",
                "MMMM": "own_file", "NNNN": "unattributed", "OOOO": "registered_pdf", "PPPP": "own_file",
                "QQQQ": "no_url", "RRRR": "own_file", "SSSS": "own_file", "TTTT": "error_curl_6",
                "UUUU": "own_file", "VVVV": "own_file", "WWWW": "own_file", "XXXX": "registered_file"}
        self.assertEqual(dict((k, v["status"]) for k, v in self.man.items()), want)

    def test_anchor_flag_and_details(self):
        self.assertEqual(self.man["AAAA"]["anchor_own"], "yes")
        self.assertEqual(self.man["BBBB"]["anchor_own"], "yes")
        self.assertEqual(self.man["VVVV"]["anchor_own"], "yes")
        self.assertEqual(self.man["CCCC"]["anchor_own"], "")
        self.assertEqual(self.man["AAAA"]["rtype"], "Broker-Dealer; OTC Market Maker")
        self.assertEqual(self.man["AAAA"]["own_files"], "AAAA202608.zip;AAAA202608.csv")
        self.assertEqual(self.man["GGGG"]["other_rics"], "EEEE;FFFF")
        self.assertEqual(self.man["EEEE"]["same_page_rics"], "FFFF;GGGG")
        self.assertEqual(self.man["SSSS"]["own_flags"], "T_prefix,nonstandard_name")
        self.assertEqual(self.man["RRRR"]["own_flags"], "no_zip")
        self.assertEqual(self.man["NNNN"]["n_unattributed"], "1")

    def test_pages_fetched_once_and_archived(self):
        self.assertEqual(self.hits_shared, 1)
        pages = read_csv(os.path.join(self.out, "pages.csv"))
        self.assertEqual(len(pages), 21)
        p = [x for x in pages if x["url"].endswith("/s/")][0]
        self.assertEqual(p["rics"], "EEEE;FFFF;GGGG")
        with gzip.open(os.path.join(self.out, "pages", p["body_file"]), "rb") as fh:
            body = fh.read()
        self.assertEqual(hashlib.sha256(body).hexdigest(), p["sha256"])
        w = [x for x in pages if x["url"].endswith("/w/")][0]
        self.assertEqual(w["attempts"], "http_503 | http_200")
        lp = [x for x in pages if x["url"].endswith("/l")][0]
        self.assertTrue(lp["final_url"].endswith("/l/list/"))

    def test_files(self):
        by = dict(((r["ric"], r["local_name"]), r) for r in self.frows)
        B = self.B
        expect_url = {("AAAA", "AAAA202608.zip"): B + "/r/aaaa/AAAA202608.zip",
                      ("CCCC", "CCCC202608.zip"): B + "/c/files/CCCC202608.zip",
                      ("LLLL", "LLLL202608.zip"): B + "/l/list/LLLL202608.zip",
                      ("MMMM", "MMMM202608.zip"): B + "/m/files/MMMM202608.zip",
                      ("UUUU", "UUUU202608.zip"): B + "/u/get.aspx?id=1&f=UUUU202608.zip",
                      ("SSSS", "TSSSS202608.zip"): B + "/g/TSSSS202608.zip"}
        for k, u in expect_url.items():
            self.assertEqual((by[k]["action"], by[k]["url_used"]), ("downloaded", u), k)
            self.assertEqual(by[k]["last_modified"], LM, k)
            self.assertEqual(by[k]["sha256"], hashlib.sha256(self.files[k[1]]).hexdigest(), k)
        self.assertEqual(by[("PPPP", "PPPP202608.zip")]["action"], "failed")
        self.assertIn("content_not_zip", by[("PPPP", "PPPP202608.zip")]["attempts"])
        self.assertFalse(os.path.exists(os.path.join(self.fetch, "PPPP202608.zip")))
        r = by[("RRRR", "RRRR202608.csv")]
        self.assertEqual((r["action"], r["last_modified"], r["attempts"]), ("present_head_ok", LM, "head ok"))
        self.assertEqual(HITS[("HEAD", "/r2/RRRR202608.csv")], 1)
        self.assertEqual([x for x in os.listdir(self.fetch) if x.endswith(".part")], [])
        self.assertNotIn(("DDDD", "DDDD202608"), by)

    def test_status_by_type(self):
        rows = dict((r["rtype"], r) for r in read_csv(os.path.join(self.out, "status_by_type.csv")))
        self.assertEqual((rows["ATS"]["n"], rows["ATS"]["own_file"], rows["ATS"]["other_ric_only"]), ("3", "2", "1"))
        self.assertEqual(rows["Broker-Dealer; OTC Market Maker"]["own_file"], "1")
        self.assertIn("status by reporter type", self.stdout)

    def test_crosstab(self):
        xt = dict(((r["prev_status"], r["status"]), r) for r in read_csv(os.path.join(self.out, "crosstab.csv")))
        self.assertEqual(xt[("no_file_links", "own_file")]["rics"], "CCCC")
        self.assertEqual(xt[("no_file_links", "own_mention")]["rics"], "DDDD")
        self.assertEqual(xt[("own_listed_fetch_failed", "own_file")]["rics"], "AAAA")
        self.assertEqual(xt[("(absent)", "own_file")]["n"], str(11))

    def test_run_json(self):
        with open(os.path.join(self.out, "run.json")) as fh:
            rep = json.load(fh)
        self.assertEqual(rep["rics"], 24)
        self.assertEqual(rep["distinct_pages"], 21)
        self.assertEqual(rep["status_counts"]["own_file"], 13)

    def test_reparse_matches(self):
        out2 = os.path.join(self.tmp, "reparse")
        before = sum(HITS.values())
        code, stdout = run_main(["--rics", self.rics, "--month", "202608", "--reparse", self.out,
                                 "--out-dir", out2])
        self.assertEqual(code, 0, stdout)
        self.assertEqual(sum(HITS.values()), before)
        m2 = dict((r["ric"], r["status"]) for r in read_csv(os.path.join(out2, "manifest.csv")))
        self.assertEqual(m2, dict((k, v["status"]) for k, v in self.man.items()))
        self.assertTrue(all(r["action"] == "listed" for r in read_csv(os.path.join(out2, "files.csv"))))

    def test_only_and_guard(self):
        out3 = os.path.join(self.tmp, "only")
        before = HITS[("GET", "/s/")]
        code, stdout = run_main(["--rics", self.rics, "--overrides", self.ovr, "--month", "202608",
                                 "--out-dir", out3, "--only", "EEEE,GGGG", "--sleep", "0", "--timeout", "5"])
        self.assertEqual(code, 0, stdout)
        self.assertEqual(HITS[("GET", "/s/")], before + 1)
        m3 = dict((r["ric"], r["status"]) for r in read_csv(os.path.join(out3, "manifest.csv")))
        self.assertEqual(m3, {"EEEE": "own_file", "GGGG": "other_ric_only"})
        code, _ = run_main(["--rics", self.rics, "--overrides", self.ovr, "--month", "202608", "--out-dir", out3])
        self.assertEqual(code, 1)
        code, _ = run_main(["--rics", self.rics, "--month", "202608", "--out-dir", os.path.join(self.tmp, "x")])
        self.assertEqual(code, 1)


class Parsing(unittest.TestCase):
    def test_month_forms(self):
        mre = snap.month_re("202608")
        for s in ("APRT202608.zip", "x_2026-08.csv", "x_2026_08.csv", "x_08-2026.pdf", "EDJO_Aug2026.zip",
                  "r_August-2026.pdf", "x20260831.zip"):
            self.assertIsNotNone(mre.search(s), s)
        for s in ("x202607.zip", "x2026081.zip9", "1202608.zip", "Augusta2026x"):
            self.assertIsNone(mre.search(s), s)
        self.assertIsNotNone(snap.month_re("202609").search("rep_Sept2026.zip"))

    def test_codes(self):
        u = {"GSCO", "TPMR", "LEER", "EDJO"}
        self.assertEqual(snap.codes_in("TGSCO202608.zip", u), {"GSCO": True})
        self.assertEqual(snap.codes_in("TPMR202608.zip", u), {"TPMR": False})
        self.assertEqual(snap.codes_in("ttpmr202608.dat", u), {"TPMR": True})
        self.assertEqual(snap.codes_in("605_leer_202608.csv", u), {"LEER": False})
        self.assertEqual(snap.codes_in("edjox202608.zip", u), {})

    def test_expand_and_file_refs(self):
        self.assertEqual(snap.expand("<a href=X202608.zip>", 8, 14), "X202608.zip")
        self.assertEqual(snap.expand('"url":"https://h/a/X202608.zip",', 15, 21), "https://h/a/X202608.zip")
        self.assertTrue(snap.is_file_ref("get?f=a.csv&y=1"))
        self.assertFalse(snap.is_file_ref(".zip"))
        self.assertFalse(snap.is_file_ref("x.zip/download"))

    def test_headers(self):
        t = "HTTP/1.1 301 Moved\r\nLocation: /x/\r\n\r\nHTTP/1.1 200 OK\r\nLast-Modified: %s\r\nETag: \"a1\"\r\n\r\n" % LM
        self.assertEqual(snap.parse_headers(t), {"last-modified": LM, "etag": '"a1"'})


if __name__ == "__main__":
    unittest.main()
