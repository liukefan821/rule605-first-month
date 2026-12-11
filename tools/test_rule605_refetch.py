#!/usr/bin/env python3
"""
test_rule605_refetch.py

Offline tests for rule605_refetch.py. A local HTTP server on 127.0.0.1 stands in
for the report hosts; no external request is made. Run from the directory that
holds the script:

    python3 -m unittest test_rule605_refetch -v
"""

import collections
import contextlib
import csv
import gzip
import hashlib
import io
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rule605_refetch as rf  # noqa: E402

ROUTES = {}
HITS = collections.Counter()
MFIELDS = ["ric", "url", "url_source", "http_status", "index_bytes", "files_total", "target_count",
           "target_files", "downloaded", "sha256", "bytes", "other_month_hrefs", "fetched_at_utc", "note"]


def zip_bytes(member, text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member, text)
    return buf.getvalue()


def note(names):
    return " | ".join("download failed %s: HTTP Error 404: http error" % n for n in names)


def report_files(ric):
    return {"%s202608.zip" % ric: zip_bytes("%s202608.txt" % ric, "DsgntParticipant|RprtEntityCd\r\nT|%s\r\n" % ric),
            "%s202608.csv" % ric: ("RprtEntityCd,Symbol\r\n%s,AAA\r\n" % ric).encode(),
            "%s202608.pdf" % ric: b"%PDF-1.4 stub"}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        HITS[path] += 1
        r = ROUTES.get(path)
        if callable(r):
            r = r(HITS[path])
        if r is None:
            r = (404, "text/html", b"<html><title>404 Not Found</title></html>", 0)
        status, ctype, body, delay = r
        if delay:
            time.sleep(delay)
        try:
            if status == 200 and self.headers.get("Range") == "bytes=0-0" and body:
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Range", "bytes 0-0/%d" % len(body))
                self.send_header("Content-Length", "1")
                self.end_headers()
                self.wfile.write(body[:1])
                return
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # client gave up (curl --max-time) before a delayed response

    def log_message(self, *a):
        pass

    def log_error(self, *a):
        pass


def run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = rf.main(argv)
    return code, buf.getvalue()


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(dict((f, r.get(f, "")) for f in fields))


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Functions(unittest.TestCase):
    def test_fail_re_on_harvest_notes(self):
        n = ("download failed 605_leer_202608.csv: HTTP Error 404: http error | download failed "
             "605_leer_202608.pdf: HTTP Error 404: http error | download failed LEER202608.gz: HTTP Error 404: http error")
        self.assertEqual(rf.FAIL_RE.findall(n), ["605_leer_202608.csv", "605_leer_202608.pdf", "LEER202608.gz"])
        self.assertEqual(rf.FAIL_RE.findall("OSError: curl exit 6: curl: (6) Could not resolve host: x"), [])

    def test_slash_base(self):
        self.assertEqual(rf.slash_base("https://public.s3.com/rule605/aprt"), "https://public.s3.com/rule605/aprt/")
        self.assertEqual(rf.slash_base("http://disclosure.bestxstats.com/leer/605"),
                         "http://disclosure.bestxstats.com/leer/605/")
        self.assertIsNone(rf.slash_base("https://public.s3.com/rule605/vndm/"))
        self.assertIsNone(rf.slash_base("https://vrs.vista-one-solutions.com/sec605rule.aspx"))
        self.assertIsNone(rf.slash_base("https://x.example"))

    def test_content_check(self):
        d = tempfile.mkdtemp(prefix="r605cc_")
        try:
            cases = [("a.zip", zip_bytes("a.txt", "x" * 100), "ok"), ("b.zip", b"<html>no</html>", "not_zip"),
                     ("c.pdf", b"%PDF-1.7", "ok"), ("d.pdf", b"<html>", "not_pdf"),
                     ("e.gz", gzip.compress(b"T|LEER\r\n"), "ok"), ("f.gz", b"T|LEER", "not_gzip"),
                     ("g.csv", b"\xef\xbb\xbfRprtEntityCd,Symbol\r\n", "ok"), ("h.csv", b"  <!DOCTYPE html>", "markup"),
                     ("i.csv", b"<?xml version='1.0'?><Error/>", "markup"), ("j.csv", b"", "empty"),
                     ("k.bin", b"\x00\x01", "unchecked")]
            for name, body, want in cases:
                p = os.path.join(d, name)
                with open(p, "wb") as fh:
                    fh.write(body)
                self.assertEqual(rf.content_check(p, name), want, name)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
                zf.writestr("z.txt", "y" * 5000)
            good = buf.getvalue()
            i = good.find(b"y" * 8)
            self.assertGreater(i, 0)
            p = os.path.join(d, "crc.zip")
            with open(p, "wb") as fh:
                fh.write(good[:i] + b"Z" + good[i + 1:])
            self.assertEqual(rf.content_check(p, "crc.zip"), "zip_crc_error")
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Refetch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        B = cls.B = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        H, Z = "text/html", "application/zip"
        ROUTES.clear()
        HITS.clear()
        cls.bodies = {}

        def serve(dirpath, files):
            for name, body in files.items():
                ctype = Z if name.endswith(".zip") else ("application/pdf" if name.endswith(".pdf") else "text/plain")
                ROUTES["%s/%s" % (dirpath, name)] = (200, ctype, body, 0)
                cls.bodies[name] = body

        serve("/r/aaaa", report_files("AAAA"))
        serve("/r/pair", dict(list(report_files("PAIA").items())[:1] + list(report_files("PAIB").items())[:1]))
        serve("/leer/605", {"605_leer_202608.csv": b"RprtEntityCd\r\nLEER\r\n",
                            "LEER202608.gz": gzip.compress(b"T|LEER|202608\r\n")})
        ROUTES["/r/soft/SOFT202608.zip"] = (200, H, b"<html><body>Not found</body></html>", 0)
        flak = zip_bytes("FLAK202608.txt", "T|FLAK\r\n")
        ROUTES["/r/flak/FLAK202608.zip"] = lambda n: (503, H, b"busy", 0) if n == 1 else (200, Z, flak, 0)
        cls.bodies["FLAK202608.zip"] = flak
        serve("/r/good", {"GOOD202608.zip": zip_bytes("GOOD202608.txt", "T|GOOD\r\n")})
        ROUTES["/r/slow/SLOW202608.zip"] = (200, Z, zip_bytes("s.txt", "s"), 3)
        vnd = zip_bytes("VNDX202608.txt", "T|VNDX\r\n")
        ROUTES["/r/vnd/VNDX202608.zip"] = (200, Z, vnd, 0)
        serve("/r/diff", {"DIFF202608.zip": zip_bytes("DIFF202608.txt", "T|DIFF\r\n")})

        cls.tmp = tempfile.mkdtemp(prefix="r605rf_")
        cls.fetch = os.path.join(cls.tmp, "raw")
        os.makedirs(cls.fetch)
        with open(os.path.join(cls.fetch, "VNDX202608.zip"), "wb") as fh:
            fh.write(vnd)
        a, pa, pb = (list(report_files(x)) for x in ("AAAA", "PAIA", "PAIB"))
        rows = [
            {"ric": "OKOK", "url": B + "/r/okok/", "note": ""},
            {"ric": "AAAA", "url": B + "/r/aaaa", "note": note(a)},
            {"ric": "PAIA", "url": B + "/r/pair", "note": note([pa[0], pb[0]])},
            {"ric": "ERRR", "url": B + "/r/errr", "note": "OSError: curl exit 6: curl: (6) Could not resolve host"},
            {"ric": "LEER", "url": B + "/leer/605", "note": note(["605_leer_202608.csv", "LEER202608.gz"])},
            {"ric": "SOFT", "url": B + "/r/soft", "note": note(["SOFT202608.zip"])},
            {"ric": "FLAK", "url": B + "/r/flak", "note": note(["FLAK202608.zip"])},
            {"ric": "GOOD", "url": B + "/r/good/", "note": note(["GOOD202608.zip"])},
            {"ric": "SLOW", "url": B + "/r/slow", "note": note(["SLOW202608.zip"])},
            {"ric": "WABX", "url": B + "/r/vnd", "note": note(["VNDX202608.zip"])},
            {"ric": "DIFF", "url": B + "/r/diff", "note": note(["DIFF202608.zip"])},
            {"ric": "PAIB", "url": B + "/r/pair", "note": note([pa[0], pb[0]])},
            {"ric": "NOPG", "url": "", "note": note(["NOPG202608.zip"])},
        ]
        cls.manifest = os.path.join(cls.tmp, "manifest_202608_v3.csv")
        write_csv(cls.manifest, MFIELDS, rows)
        cls.ovr_rows = [{"ric": r["ric"], "url": r["url"]} for r in rows if r["ric"] not in ("NOPG",)]
        for r in cls.ovr_rows:
            if r["ric"] == "DIFF":
                r["url"] = "https://example.invalid/diff"
        cls.ovr_rows.append({"ric": "ZZZZ", "url": B + "/z/zzzz"})
        cls.ovr_in = os.path.join(cls.tmp, "overrides_universe_v3.csv")
        write_csv(cls.ovr_in, ["ric", "url"], cls.ovr_rows)
        cls.out = os.path.join(cls.tmp, "refetch.csv")
        cls.ovr_out = os.path.join(cls.tmp, "overrides_universe_v3_slash.csv")
        cls.code, cls.stdout = run_main(["--manifest", cls.manifest, "--fetch", cls.fetch, "--out", cls.out,
                                         "--overrides-in", cls.ovr_in, "--overrides-out", cls.ovr_out,
                                         "--sleep", "0", "--retries", "1", "--timeout", "1"])
        cls.rows = read_csv(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def by(self, ric):
        return [r for r in self.rows if r["ric"] == ric]

    def test_exit_and_counts(self):
        self.assertEqual(self.code, 0, self.stdout)
        self.assertEqual(len(self.rows), 16)
        self.assertIn("files: 16   downloaded: 10   already present: 3   failed: 3   content mismatches: 0", self.stdout)
        self.assertIn('r605log "refetch 202608 (', self.stdout)
        self.assertIn("files=16 downloaded=10 present=3 failed=3 content_mismatch=0 overrides_slash=6", self.stdout)
        self.assertNotIn("OKOK", {r["ric"] for r in self.rows})
        self.assertNotIn("ERRR", {r["ric"] for r in self.rows})

    def test_slash_downloads_and_hashes(self):
        for r in self.by("AAAA"):
            self.assertEqual(r["status"], "ok")
            self.assertEqual(r["url_used"], self.B + "/r/aaaa/" + r["name"])
            self.assertEqual(r["attempts"], "slash ok")
            self.assertEqual(r["sha256"], sha(self.bodies[r["name"]]))
            self.assertEqual(r["content_check"], "ok")
        self.assertEqual(HITS["/r/AAAA202608.zip"], 0)
        leer = dict((r["name"], r) for r in self.by("LEER"))
        self.assertEqual(leer["LEER202608.gz"]["url_used"], self.B + "/leer/605/LEER202608.gz")
        self.assertEqual(leer["LEER202608.gz"]["content_check"], "ok")

    def test_shared_directory(self):
        self.assertEqual([r["status"] for r in self.by("PAIA")], ["ok", "ok"])
        paib = self.by("PAIB")
        self.assertEqual([r["status"] for r in paib], ["exists", "exists"])
        self.assertTrue(all(r["attempts"] == "slash range ok" for r in paib))
        self.assertTrue(all(r["sha256"] for r in paib))

    def test_failures(self):
        soft = self.by("SOFT")[0]
        self.assertEqual(soft["status"], "http_404")
        self.assertEqual(soft["attempts"], "slash content_not_zip | plain http_404")
        self.assertFalse(os.path.exists(os.path.join(self.fetch, "SOFT202608.zip")))
        slow = self.by("SLOW")[0]
        self.assertEqual(slow["attempts"], "slash curl_28 (tries 2) | plain http_404")
        self.assertEqual(self.by("NOPG")[0]["status"], "no_page_url")
        self.assertEqual([f for f in os.listdir(self.fetch) if f.endswith(".part")], [])
        self.assertIn("FAILED  SOFT SOFT202608.zip: slash content_not_zip | plain http_404", self.stdout)

    def test_retry_and_plain_only(self):
        flak = self.by("FLAK")[0]
        self.assertEqual((flak["status"], flak["attempts"]), ("ok", "slash ok (tries 2)"))
        good = self.by("GOOD")[0]
        self.assertEqual((good["status"], good["attempts"]), ("ok", "plain ok"))
        wabx = self.by("WABX")[0]
        self.assertEqual((wabx["status"], wabx["attempts"]), ("exists", "slash range ok"))

    def test_overrides_out(self):
        got = dict((r["ric"], r["url"]) for r in read_csv(self.ovr_out))
        B = self.B
        self.assertEqual(len(got), len(self.ovr_rows))
        for ric, path in (("AAAA", "/r/aaaa/"), ("PAIA", "/r/pair/"), ("PAIB", "/r/pair/"),
                          ("LEER", "/leer/605/"), ("FLAK", "/r/flak/"), ("WABX", "/r/vnd/")):
            self.assertEqual(got[ric], B + path, ric)
        for ric, url in (("SOFT", B + "/r/soft"), ("SLOW", B + "/r/slow"), ("GOOD", B + "/r/good/"),
                         ("DIFF", "https://example.invalid/diff"), ("ZZZZ", B + "/z/zzzz")):
            self.assertEqual(got[ric], url, ric)
        self.assertIn("overrides changed to slash form: 6", self.stdout)
        self.assertIn("kept DIFF https://example.invalid/diff", self.stdout)

    def test_output_guard(self):
        code, _ = run_main(["--manifest", self.manifest, "--fetch", self.fetch, "--out", self.out])
        self.assertEqual(code, 1)

    def test_only_and_overrides_page_urls(self):
        m2 = os.path.join(self.tmp, "manifest_no_url.csv")
        write_csv(m2, ["ric", "note"], [{"ric": "AAAA", "note": note(["AAAA202608.pdf"])},
                                        {"ric": "FLAK", "note": note(["FLAK202608.zip"])}])
        fetch2 = os.path.join(self.tmp, "raw2")
        out2 = os.path.join(self.tmp, "refetch_only.csv")
        code, stdout = run_main(["--manifest", m2, "--fetch", fetch2, "--out", out2, "--only", "AAAA",
                                 "--overrides-in", self.ovr_in, "--sleep", "0", "--retries", "0", "--timeout", "2"])
        self.assertEqual(code, 0, stdout)
        rows = read_csv(out2)
        self.assertEqual([(r["ric"], r["status"], r["url_used"]) for r in rows],
                         [("AAAA", "ok", self.B + "/r/aaaa/AAAA202608.pdf")])
        code, _ = run_main(["--manifest", m2, "--fetch", fetch2, "--out", os.path.join(self.tmp, "x.csv")])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
