#!/usr/bin/env python3
"""
rule605_refetch.py (v1)

Re-downloads report files that a harvest manifest lists for the month but whose
download failed (the "download failed <name>: ..." entries of the note column).

Each failed name is joined to the page URL. When the page URL is directory-like
and has no trailing slash, the join against the slash form is tried first and
the plain join second. A response is kept only when its content matches the
file extension: zip = readable archive with valid CRCs, pdf = %PDF header,
gz = gzip magic bytes, csv/txt/dat = not an HTML or XML page.

Inputs
  --manifest       harvest manifest; columns ric and note, and url when present
  --overrides-in   overrides file (ric,url); gives the page URL of rows whose
                   manifest url is empty, and is the base of --overrides-out
Outputs
  --fetch          download directory. A non-empty file already there is not
                   downloaded again; it is hashed and checked, and its
                   slash-form URL is requested with a one-byte range.
  --out            one row per (ric, file name)
  --overrides-out  copy of --overrides-in in which the URL of each RIC whose
                   failed files were all confirmed through the slash form is
                   replaced by the slash form

Exit codes: 0 done; 1 input or usage error
"""

import argparse
import collections
import csv
import datetime as dt
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
import zlib
from urllib.parse import urljoin, urlsplit, urlunsplit

TOOL = "rule605_refetch v1"
FAIL_RE = re.compile(r"download failed (\S+): ")
RETRY_CURL = (7, 28, 52, 55, 56, 92)
RETRY_HTTP = (408, 429, 500, 502, 503, 504)
KEEP = ("ok", "unchecked")
MARKUP = (b"<!doctype", b"<html", b"<?xml", b"<head", b"<body")


def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def slash_base(url):
    """The URL with a trailing slash added when its path is directory-like and
    lacks one; None otherwise."""
    p = urlsplit(url)
    path = p.path or "/"
    if path.endswith("/") or "." in path.rsplit("/", 1)[-1]:
        return None
    return urlunsplit((p.scheme, p.netloc, path + "/", p.query, ""))


def local_name(name):
    return name.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]


def content_check(path, name):
    base = local_name(name).lower()
    ext = base.rsplit(".", 1)[-1] if "." in base else ""
    with open(path, "rb") as fh:
        head = fh.read(64)
    if ext == "zip":
        try:
            with zipfile.ZipFile(path) as zf:
                return "ok" if zf.testzip() is None else "zip_crc_error"
        except (zipfile.BadZipFile, EOFError, OSError):
            return "not_zip"
        except (zlib.error, NotImplementedError, ValueError):
            return "zip_corrupt"
    if ext == "pdf":
        return "ok" if head.startswith(b"%PDF") else "not_pdf"
    if ext == "gz":
        return "ok" if head[:2] == b"\x1f\x8b" else "not_gzip"
    if ext in ("csv", "txt", "dat"):
        lead = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if not lead:
            return "empty"
        return "markup" if lead.startswith(MARKUP) else "ok"
    return "unchecked"


class Fetcher(object):
    def __init__(self, sleep, retries, timeout):
        self.sleep, self.retries, self.timeout = sleep, retries, timeout
        self.requests, self.last = 0, 0.0

    def get(self, url, dest, one_byte=False):
        """Returns (status, tries); status is 'ok', 'http_NNN' or 'curl_N'."""
        status = ""
        for i in range(self.retries + 1):
            if self.requests:
                gap = self.sleep * (2 ** i) - (time.monotonic() - self.last)
                if gap > 0:
                    time.sleep(gap)
            cmd = ["curl", "-sS", "-g", "-L", "--fail", "--connect-timeout", "30",
                   "--max-time", str(self.timeout), "-o", dest, "-w", "%{http_code}"]
            if one_byte:
                cmd += ["-r", "0-0"]
            cmd.append(url)
            try:
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout + 60)
                rc, out = p.returncode, (p.stdout or "").strip()
            except subprocess.TimeoutExpired:
                rc, out = 28, ""
            self.requests += 1
            self.last = time.monotonic()
            if rc == 0:
                return "ok", i + 1
            code = int(out) if out.isdigit() else 0
            status = "http_%d" % code if rc == 22 else "curl_%d" % rc
            if not (rc in RETRY_CURL or (rc == 22 and code in RETRY_HTTP)):
                return status, i + 1
        return status, self.retries + 1


def tries_note(n):
    return "" if n == 1 else " (tries %d)" % n


def main(argv=None):
    ap = argparse.ArgumentParser(description="Re-download listed report files whose download failed.")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--fetch", required=True, help="download directory")
    ap.add_argument("--out", required=True, help="per-file result CSV")
    ap.add_argument("--overrides-in", default=None)
    ap.add_argument("--overrides-out", default=None)
    ap.add_argument("--only", default="", help="comma-separated RICs")
    ap.add_argument("--sleep", type=float, default=2.0, help="seconds between requests")
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--timeout", type=int, default=300, help="curl --max-time per request")
    ap.add_argument("--force", action="store_true", help="allow replacing --out / --overrides-out")
    args = ap.parse_args(argv)

    if args.overrides_out and not args.overrides_in:
        return fail("--overrides-out needs --overrides-in")
    if args.overrides_out and os.path.abspath(args.overrides_out) == os.path.abspath(args.overrides_in):
        return fail("--overrides-out must differ from --overrides-in")
    for p in (args.out, args.overrides_out):
        if p and os.path.exists(p) and not args.force:
            return fail("output exists: %s (pass --force to replace it)" % p)
    if shutil.which("curl") is None:
        return fail("curl not found on PATH")

    with open(args.manifest, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        cols, rows = rd.fieldnames or [], list(rd)
    missing = [c for c in ("ric", "note") if c not in cols]
    if missing:
        return fail("manifest lacks %s; available: %s" % (missing, ", ".join(cols)))

    ofields, orows, ovr = [], [], {}
    if args.overrides_in:
        with open(args.overrides_in, newline="", encoding="utf-8-sig") as fh:
            rd = csv.DictReader(fh)
            ofields, orows = rd.fieldnames or [], list(rd)
        if "ric" not in ofields or "url" not in ofields:
            return fail("%s needs ric and url columns" % args.overrides_in)
        for r in orows:
            ovr[r["ric"].strip().upper()] = r["url"].strip()
    if "url" not in cols and not ovr:
        return fail("manifest has no url column; pass --overrides-in for the page URLs")

    only = set(x.strip().upper() for x in args.only.split(",") if x.strip())
    work = []
    for r in rows:
        ric = (r.get("ric") or "").strip().upper()
        names = list(dict.fromkeys(FAIL_RE.findall(r.get("note") or "")))
        if not ric or not names or (only and ric not in only):
            continue
        page = (r.get("url") or "").strip() if "url" in cols else ""
        work.append((ric, page or ovr.get(ric, ""), names))

    os.makedirs(args.fetch, exist_ok=True)
    fetcher = Fetcher(args.sleep, args.retries, args.timeout)
    started = utc_now()
    out_rows, pages = [], {}
    slash_hit, slash_miss = collections.Counter(), collections.Counter()
    print("manifest rows with failed downloads: %d" % len(work), flush=True)

    for ric, page, names in work:
        pages[ric] = page
        base = slash_base(page) if page else None
        tally = collections.Counter()
        for name in names:
            rec = {"ric": ric, "page_url": page, "name": name, "attempts": "", "url_used": "",
                   "status": "", "bytes": "", "sha256": "", "content_check": "", "utc": utc_now()}
            if not page:
                rec["status"] = "no_page_url"
                out_rows.append(rec)
                tally["failed"] += 1
                continue
            dest = os.path.join(args.fetch, local_name(name))
            slashed = urljoin(base, name) if base else None
            plain = urljoin(page, name)
            trail = []
            if os.path.isfile(dest) and os.path.getsize(dest) > 0:
                rec["status"] = "exists"
                if slashed:
                    st, n = fetcher.get(slashed, os.devnull, one_byte=True)
                    trail.append("slash range %s%s" % (st, tries_note(n)))
                    if st == "ok":
                        rec["url_used"] = slashed
            else:
                part = dest + ".part"
                for label, u in ([("slash", slashed)] if slashed else []) + [("plain", plain)]:
                    st, n = fetcher.get(u, part)
                    if st == "ok":
                        chk = content_check(part, name)
                        if chk in KEEP:
                            os.replace(part, dest)
                            rec.update(status="ok", url_used=u)
                            trail.append("%s ok%s" % (label, tries_note(n)))
                            break
                        st = "content_" + chk
                    trail.append("%s %s%s" % (label, st, tries_note(n)))
                    rec["status"] = st
                    if os.path.exists(part):
                        os.remove(part)
                if os.path.exists(part):
                    os.remove(part)
            if rec["status"] in ("ok", "exists"):
                rec["bytes"] = os.path.getsize(dest)
                rec["sha256"] = sha256_file(dest)
                rec["content_check"] = content_check(dest, name)
                tally["ok" if rec["status"] == "ok" else "present"] += 1
            else:
                tally["failed"] += 1
            if slashed:
                if rec["url_used"] == slashed and rec["content_check"] in KEEP:
                    slash_hit[ric] += 1
                else:
                    slash_miss[ric] += 1
            rec["attempts"] = " | ".join(trail)
            out_rows.append(rec)
        confirmed = slash_hit[ric] and not slash_miss[ric]
        print("  %-5s files %d: downloaded %d, present %d, failed %d%s"
              % (ric, len(names), tally["ok"], tally["present"], tally["failed"],
                 "   slash form confirmed" if confirmed else ""), flush=True)

    fields = ["ric", "page_url", "name", "attempts", "url_used", "status", "bytes", "sha256",
              "content_check", "utc"]
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(out_rows)

    changes, kept = [], []
    if args.overrides_out:
        for r in orows:
            ric = r["ric"].strip().upper()
            if not (slash_hit[ric] and not slash_miss[ric]):
                continue
            cur = r["url"].strip()
            new = slash_base(cur)
            if new and new == slash_base(pages.get(ric, "")):
                changes.append((ric, cur, new))
                r["url"] = new
            elif new is not None or cur != slash_base(pages.get(ric, "")):
                kept.append((ric, cur))
        with open(args.overrides_out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=ofields)
            w.writeheader()
            w.writerows(orows)

    n_ok = sum(1 for r in out_rows if r["status"] == "ok")
    n_present = sum(1 for r in out_rows if r["status"] == "exists")
    n_failed = len(out_rows) - n_ok - n_present
    bad = [r for r in out_rows if r["status"] in ("ok", "exists") and r["content_check"] not in KEEP]
    print("\nfiles: %d   downloaded: %d   already present: %d   failed: %d   content mismatches: %d   requests: %d"
          % (len(out_rows), n_ok, n_present, n_failed, len(bad), fetcher.requests))
    for r in out_rows:
        if r["status"] not in ("ok", "exists"):
            print("  FAILED  %s %s: %s" % (r["ric"], r["name"], r["attempts"] or r["status"]))
    for r in bad:
        print("  CONTENT %s %s: %s" % (r["ric"], r["name"], r["content_check"]))
    if args.overrides_out:
        print("overrides changed to slash form: %d -> %s" % (len(changes), args.overrides_out))
        for ric, old, new in changes:
            print("  %s %s -> %s" % (ric, old, new))
        for ric, cur in kept:
            print("  kept %s %s (differs from the manifest page URL)" % (ric, cur))
    print("wrote %s" % args.out)
    print('\nr605log "refetch 202608 (%s): files=%d downloaded=%d present=%d failed=%d content_mismatch=%d '
          'overrides_slash=%s; out=%s"' % (started, len(out_rows), n_ok, n_present, n_failed, len(bad),
                                           len(changes) if args.overrides_out else "n/a",
                                           os.path.basename(args.out)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
