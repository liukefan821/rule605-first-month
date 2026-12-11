#!/usr/bin/env python3
"""
rule605_snapshot.py (v1)

One snapshot of the registered Rule 605 report locations for one report month.

Pages
  Each distinct registered URL (--overrides, one per RIC in --rics) is fetched
  once with curl (redirects followed) and archived in --out-dir/pages/ as a
  gzip body plus the response headers.

References
  The page text is searched for references dated in the month, not only
  <a href> values: HTML entities and JSON-escaped slashes are decoded first,
  and the token around every occurrence of the month (bounded by whitespace,
  quotes, brackets, parentheses, backslash, comma, semicolon, pipe or backtick)
  is one reference. Month forms: 202608, 2026-08, 2026_08, 08-2026, 08_2026,
  Aug2026, August-2026 (case-insensitive; an appended day is allowed).
  A reference is a file reference when it carries a .zip .csv .pdf .gz .txt
  .dat .xls or .xlsx extension. Its name is the run of [A-Za-z0-9._-] around
  the month; the name is attributed to every RIC in --rics whose code appears
  in it as a separate 4-letter token, with or without a leading T.

Status per RIC (first that applies)
  no_url / error_http_NNN / error_curl_N / challenge   page not retrieved
  registered_pdf   the registered location returned a PDF document
  registered_file  the registered location returned a zip or binary file
  own_file         a file reference attributed to the RIC
  own_mention      a month reference attributed to the RIC, none of them a file
  other_ric_only   file references attributed only to other RICs
  unattributed     month file references that hold no known RIC code
  no_month_files   file references exist, none dated in the month
  no_file_links    no file references
  anchor_own (separate column): an own file reference among <a href> values.

Own files
  Resolved against <base href> when present, else the final URL after
  redirects; absolute references are tried first, and for a directory-like
  base without a trailing slash the slash form is tried before the plain join.
  --fetch DIR downloads own files missing from DIR (content checked by
  extension; mismatches are not kept). --head sends a HEAD request (one-byte
  range GET when HEAD is refused) for own files not downloaded in this run.
  Last-Modified, ETag and Content-Length are recorded.

Reparse
  --reparse SNAPDIR classifies the archived pages of an earlier snapshot
  without fetching them again.

Reporter type: --type-col, else the first of type/firm_type/reporter_type/
category/kind/rtype, else the first column whose name contains "type"; a RIC
listed under several types gets them joined with "; ".

Outputs in --out-dir: manifest.csv, files.csv, pages.csv, pages/, run.json,
status_by_type.csv, crosstab.csv (with --prev: a CSV with ric and status columns).
Exit codes: 0 done; 1 input or usage error
"""

import argparse
import calendar
import collections
import csv
import datetime as dt
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
import zlib
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

TOOL = "rule605_snapshot v1"
TYPE_COLS = ("type", "firm_type", "reporter_type", "category", "kind", "rtype")
BOUND = frozenset(" \t\r\n\"'<>()[]{}\\,;|`")
TRAIL = ".,:;!?"
FILE_EXT_RE = re.compile(r"(?<=[A-Za-z0-9_-])\.(?:zip|csv|pdf|gz|txt|dat|xlsx?)(?=$|[?#&])", re.I)
FILE_SCAN_RE = re.compile(r"\.(?:zip|csv|pdf|gz|txt|dat|xlsx?)(?![A-Za-z0-9])", re.I)
NAME_CHAR_RE = re.compile(r"[A-Za-z0-9._-]")
CODE_RE = re.compile(r"(?<![a-z0-9])(t?)([a-z]{4})(?![a-z])")
ATTR_PREFIX_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*=")
ANCHOR_RE = re.compile(r"<a\b[^>]*?\bhref\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.I | re.S)
BASE_RE = re.compile(r"<base\b[^>]*?\bhref\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.I | re.S)
CHALLENGE_RE = re.compile(
    r"<title>\s*(?:just a moment|attention required|access denied)"
    r"|cf-browser-verification|challenge-platform|cf_chl_|/cdn-cgi/challenge", re.I)
RETRY_CURL = (7, 28, 52, 55, 56, 92)
RETRY_HTTP = (408, 429, 500, 502, 503, 504)
HEAD_FALLBACK = ("http_403", "http_405", "http_501")
KEEP = ("ok", "unchecked")
MARKUP = (b"<!doctype", b"<html", b"<?xml", b"<head", b"<body")
STATUS_ORDER = ["own_file", "own_mention", "other_ric_only", "unattributed", "no_month_files",
                "no_file_links", "registered_pdf", "registered_file", "challenge", "no_url"]


# ---------------------------------------------------------------- small helpers

def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


def uniq(seq):
    out = []
    for x in seq:
        if x not in out:
            out.append(x)
    return out


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        fields = [f.strip() for f in (rd.fieldnames or []) if f is not None]
        rows = [dict((k.strip(), v if isinstance(v, str) else "") for k, v in r.items() if k is not None)
                for r in rd]
    return fields, rows


def pick_col(fields, names):
    low = dict((f.lower(), f) for f in fields)
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def slash_base(url):
    """The URL with a trailing slash added when its path is directory-like and
    lacks one; None otherwise."""
    p = urlsplit(url)
    path = p.path or "/"
    if path.endswith("/") or "." in path.rsplit("/", 1)[-1]:
        return None
    return urlunsplit((p.scheme, p.netloc, path + "/", p.query, ""))


def parse_headers(text):
    """Header fields of the last response block in a curl -D dump."""
    blocks = [b for b in re.split(r"\r?\n\r?\n", text or "") if b.strip().upper().startswith("HTTP/")]
    out = {}
    if blocks:
        for line in blocks[-1].splitlines()[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                out[k.strip().lower()] = v.strip()
    return out


def content_check(path, name):
    base = name.lower().split("?", 1)[0]
    ext = base.rsplit(".", 1)[-1] if "." in base else ""
    with open(path, "rb") as fh:
        head = fh.read(64)
    if ext in ("zip", "xlsx"):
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


# ---------------------------------------------------------------- page parsing

def month_re(month):
    y, m = month[:4], month[4:]
    full = calendar.month_name[int(m)].lower()
    names = sorted({full, full[:3]} | ({"sept"} if m == "09" else set()), key=len, reverse=True)
    return re.compile(r"(?<![0-9])(?:%s[-_]?%s(?:[-_]?[0-3][0-9])?|%s[-_]%s)(?![0-9])"
                      r"|(?<![a-z])(?:%s)[-_]?%s(?![0-9])" % (y, m, m, y, "|".join(names), y), re.I)


def decode_page(body):
    text = body.decode("utf-8", "replace")
    text = html.unescape(text)
    return text.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/")


def expand(text, a, b):
    while a > 0 and text[a - 1] not in BOUND:
        a -= 1
    while b < len(text) and text[b] not in BOUND:
        b += 1
    tok = text[a:b].rstrip(TRAIL)
    m = ATTR_PREFIX_RE.match(tok)
    if m and "?" not in tok[:m.end()] and "://" not in tok[:m.end()]:
        tok = tok[m.end():]
    return tok


def name_around(tok, start, end):
    a, b = start, end
    while a > 0 and NAME_CHAR_RE.match(tok[a - 1]):
        a -= 1
    while b < len(tok) and NAME_CHAR_RE.match(tok[b]):
        b += 1
    return tok[a:b]


def codes_in(name, universe):
    """{code: t_prefixed} for RIC codes of the universe found in name."""
    out = {}
    for m in CODE_RE.finditer(name.lower()):
        code = m.group(2).upper()
        if code in universe:
            out[code] = out.get(code, False) or bool(m.group(1))
    return out


def is_file_ref(tok):
    return bool(FILE_EXT_RE.search(tok))


def parse_page(body, final_url, mre, universe):
    """References dated in the month and file-reference counts of one page."""
    text = decode_page(body)
    base = final_url
    m = BASE_RE.search(text)
    if m:
        base = urljoin(final_url, (m.group(1) or m.group(2) or m.group(3) or "").strip())
    refs = collections.OrderedDict()
    for mm in mre.finditer(text):
        tok = expand(text, mm.start(), mm.end())
        if not tok or tok in refs:
            continue
        hit = mre.search(tok)
        if not hit:
            continue
        name = name_around(tok, hit.start(), hit.end())
        refs[tok] = {"token": tok, "name": name, "file": is_file_ref(tok), "codes": codes_in(name, universe)}
    file_tokens = set()
    for mm in FILE_SCAN_RE.finditer(text):
        tok = expand(text, mm.start(), mm.end())
        if tok and is_file_ref(tok):
            file_tokens.add(tok)
    anchors = []
    for am in ANCHOR_RE.finditer(text):
        v = (am.group(1) or am.group(2) or am.group(3) or "").strip()
        hit = mre.search(v)
        if v and hit and is_file_ref(v):
            anchors.append(codes_in(name_around(v, hit.start(), hit.end()), universe))
    return {"base": base, "refs": list(refs.values()), "n_file_tokens": len(file_tokens),
            "anchor_codes": anchors}


def classify(ric, parsed):
    refs = parsed["refs"]
    own = [r for r in refs if r["file"] and ric in r["codes"]]
    if own:
        return "own_file", own
    if any(ric in r["codes"] for r in refs):
        return "own_mention", []
    files = [r for r in refs if r["file"]]
    if any(r["codes"] for r in files):
        return "other_ric_only", []
    if files:
        return "unattributed", []
    if parsed["n_file_tokens"]:
        return "no_month_files", []
    return "no_file_links", []


def candidate_urls(tok, base):
    t = tok.strip()
    if re.match(r"(?i)^https?://", t):
        return [t]
    if t.startswith("//"):
        return [urlsplit(base).scheme + ":" + t]
    out = []
    if not t.startswith("/"):
        sb = slash_base(base)
        if sb:
            out.append(urljoin(sb, t))
    out.append(urljoin(base, t))
    return uniq(out)


def url_rank(tok):
    t = tok.strip().lower()
    return 0 if t.startswith(("http://", "https://", "//")) else (1 if t.startswith("/") else 2)


# ---------------------------------------------------------------- network

class Fetcher(object):
    def __init__(self, sleep, retries, timeout, file_timeout):
        self.sleep, self.retries = sleep, retries
        self.timeout, self.file_timeout = timeout, file_timeout
        self.requests, self.last = 0, 0.0

    def _wait(self, i):
        if self.requests:
            gap = self.sleep * (2 ** i) - (time.monotonic() - self.last)
            if gap > 0:
                time.sleep(gap)

    def _curl(self, args, timeout):
        try:
            p = subprocess.run(["curl"] + args, capture_output=True, text=True, timeout=timeout + 60)
            rc, out, err = p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()
        except subprocess.TimeoutExpired:
            rc, out, err = 28, "", "subprocess timeout"
        self.requests += 1
        self.last = time.monotonic()
        return rc, out, err.splitlines()[0][:160] if err else ""

    def page(self, url, body_path, hdr_path):
        trail, http1 = [], False
        res = {}
        for i in range(self.retries + 1):
            self._wait(i)
            args = ["-sS", "-g", "-L", "--max-redirs", "8", "--compressed", "--connect-timeout", "30",
                    "--max-time", str(self.timeout), "-D", hdr_path, "-o", body_path,
                    "-w", "%{http_code}\t%{url_effective}\t%{content_type}"]
            if http1:
                args.append("--http1.1")
            rc, out, err = self._curl(args + [url], self.timeout)
            f = out.split("\t")
            code = int(f[0]) if f and f[0].isdigit() else 0
            res = {"rc": rc, "http": code, "final_url": f[1] if len(f) > 1 else "",
                   "ctype": f[2] if len(f) > 2 else "", "err": err}
            trail.append("curl_%d" % rc if rc else "http_%d" % code)
            if rc == 92:
                http1 = True
            if not (rc in RETRY_CURL or (rc == 0 and code in RETRY_HTTP)):
                break
        res["attempts"] = " | ".join(trail)
        res["tries"] = len(trail)
        return res

    def get_file(self, url, dest, hdr_path, one_byte=False, head=False):
        """Returns (status, tries, headers_text); status 'ok', 'http_NNN' or 'curl_N'."""
        status, http1, n = "", False, 0
        for i in range(self.retries + 1):
            self._wait(i)
            args = ["-sS", "-g", "-L", "--fail", "--connect-timeout", "30",
                    "--max-time", str(self.file_timeout), "-D", hdr_path, "-o", dest, "-w", "%{http_code}"]
            if one_byte:
                args += ["-r", "0-0"]
            if head:
                args.append("-I")
            if http1:
                args.append("--http1.1")
            rc, out, _ = self._curl(args + [url], self.file_timeout)
            n = i + 1
            code = int(out) if out.isdigit() else 0
            if rc == 0:
                return "ok", n, self._read(hdr_path)
            status = "http_%d" % code if rc == 22 else "curl_%d" % rc
            if rc == 92:
                http1 = True
            if not (rc in RETRY_CURL or (rc == 22 and code in RETRY_HTTP)):
                break
        return status, n, self._read(hdr_path)

    @staticmethod
    def _read(path):
        try:
            with open(path, encoding="latin-1") as fh:
                return fh.read()
        except OSError:
            return ""

    def head(self, url, hdr_path):
        st, n, hdr = self.get_file(url, os.devnull, hdr_path, head=True)
        if st in HEAD_FALLBACK:
            st2, n2, hdr2 = self.get_file(url, os.devnull, hdr_path, one_byte=True)
            return st2, n + n2, hdr2, "range"
        return st, n, hdr, "head"


# ---------------------------------------------------------------- main

def load_prev(path):
    fields, rows = read_rows(path)
    rc, sc = pick_col(fields, ("ric",)), pick_col(fields, ("status",))
    if not rc or not sc:
        raise SystemExit("--prev needs ric and status columns: %s" % path)
    return dict((r[rc].strip().upper(), r[sc].strip()) for r in rows if r[rc].strip())


ABBR = {"own_file": "OWN", "own_mention": "MENT", "other_ric_only": "OTHR", "unattributed": "UNAT",
        "no_month_files": "NOMF", "no_file_links": "NOFL", "registered_pdf": "PDF", "registered_file": "FILE",
        "challenge": "CHAL", "no_url": "NURL"}


def abbr(status):
    if status in ABBR:
        return ABBR[status]
    m = re.match(r"error_(curl|http)_(\d+)$", status)
    return ("C" if m.group(1) == "curl" else "H") + m.group(2) if m else status[:5]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Snapshot of registered Rule 605 report locations for one month.")
    ap.add_argument("--rics", required=True, help="CSV with a ric column (and a reporter type column)")
    ap.add_argument("--overrides", default=None, help="CSV ric,url (later row wins); not used with --reparse")
    ap.add_argument("--month", required=True, help="YYYYMM")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--fetch", default=None, help="directory for own files")
    ap.add_argument("--head", action="store_true", help="HEAD own files not downloaded in this run")
    ap.add_argument("--prev", default=None, help="CSV with ric,status for a cross-tabulation")
    ap.add_argument("--reparse", default=None, help="snapshot directory whose archived pages are reclassified")
    ap.add_argument("--only", default="", help="comma-separated RICs")
    ap.add_argument("--type-col", default=None, help="reporter type column in --rics")
    ap.add_argument("--sleep", type=float, default=2.0, help="seconds between requests")
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--timeout", type=int, default=60, help="curl --max-time for pages")
    ap.add_argument("--file-timeout", type=int, default=300, help="curl --max-time for files")
    ap.add_argument("--force", action="store_true", help="allow a non-empty --out-dir")
    args = ap.parse_args(argv)

    if not re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", args.month):
        return fail("--month must be YYYYMM")
    if not args.reparse and not args.overrides:
        return fail("--overrides is required unless --reparse is given")
    if args.reparse and os.path.abspath(args.reparse) == os.path.abspath(args.out_dir):
        return fail("--out-dir must differ from --reparse")
    if os.path.isdir(args.out_dir) and os.listdir(args.out_dir) and not args.force:
        return fail("out-dir is not empty: %s (choose a new directory or pass --force)" % args.out_dir)
    if shutil.which("curl") is None and (not args.reparse or args.fetch or args.head):
        return fail("curl not found on PATH")
    started = utc_now()
    pages_dir = os.path.join(args.out_dir, "pages")
    os.makedirs(pages_dir, exist_ok=True)
    tmp_dir = os.path.join(args.out_dir, ".tmp")
    os.makedirs(tmp_dir, exist_ok=True)

    uf, urows = read_rows(args.rics)
    c_ric, c_type = pick_col(uf, ("ric",)), pick_col(uf, TYPE_COLS)
    if not c_ric:
        return fail("%s needs a ric column" % args.rics)
    if args.type_col:
        c_type = pick_col(uf, (args.type_col,))
        if not c_type:
            return fail("--type-col %s not in %s (columns: %s)" % (args.type_col, args.rics, ", ".join(uf)))
    elif not c_type:
        c_type = next((f for f in uf if "type" in f.lower()), None)
    order, rtype = [], {}
    for r in urows:
        ric = r[c_ric].strip().upper()
        if not ric:
            continue
        if ric not in rtype:
            order.append(ric)
            rtype[ric] = ""
        t = r.get(c_type, "").strip() if c_type else ""
        if t and t not in rtype[ric].split("; "):
            rtype[ric] = (rtype[ric] + "; " + t) if rtype[ric] else t
    universe = set(order)
    only = set(x.strip().upper() for x in args.only.split(",") if x.strip())
    targets = [r for r in order if not only or r in only]
    mre = month_re(args.month)
    fetcher = Fetcher(args.sleep, args.retries, args.timeout, args.file_timeout)

    # page records: url -> dict
    pages, ric_url = collections.OrderedDict(), {}
    if args.reparse:
        _, prow = read_rows(os.path.join(args.reparse, "pages.csv"))
        for p in prow:
            rec = dict(p)
            rec["src_dir"] = args.reparse
            pages[p["url"]] = rec
            for ric in (p.get("rics") or "").split(";"):
                if ric:
                    ric_url[ric] = p["url"]
    else:
        of, orows = read_rows(args.overrides)
        o_ric, o_url = pick_col(of, ("ric",)), pick_col(of, ("url",))
        if not o_ric or not o_url:
            return fail("%s needs ric and url columns" % args.overrides)
        ovr = {}
        for r in orows:
            if r[o_ric].strip():
                ovr[r[o_ric].strip().upper()] = r[o_url].strip()
        for ric in targets:
            if ovr.get(ric):
                ric_url[ric] = ovr[ric]
        distinct = uniq(ric_url[r] for r in targets if r in ric_url)
        print("RICs: %d   with URL: %d   distinct pages: %d" % (len(targets), len(ric_url), len(distinct)), flush=True)
        for k, url in enumerate(distinct, 1):
            pid = "p%03d" % k
            body_path = os.path.join(tmp_dir, pid + ".body")
            hdr_path = os.path.join(pages_dir, pid + ".headers.txt")
            res = fetcher.page(url, body_path, hdr_path)
            body = b""
            if os.path.exists(body_path):
                with open(body_path, "rb") as fh:
                    body = fh.read()
                os.remove(body_path)
            body_file = ""
            if body:
                body_file = pid + ".body.gz"
                with gzip.open(os.path.join(pages_dir, body_file), "wb") as fh:
                    fh.write(body)
            hdrs = parse_headers(Fetcher._read(hdr_path))
            head_text = body[:20000].decode("latin-1")
            rics_here = [r for r in targets if ric_url.get(r) == url]
            pages[url] = {"page_id": pid, "url": url, "final_url": res["final_url"], "http": str(res["http"]),
                          "curl_rc": str(res["rc"]), "ctype": res["ctype"], "bytes": str(len(body)),
                          "sha256": sha256_bytes(body) if body else "", "body_file": body_file,
                          "headers_file": pid + ".headers.txt", "last_modified": hdrs.get("last-modified", ""),
                          "challenge": "yes" if CHALLENGE_RE.search(head_text) else "",
                          "pdf": "yes" if (res["ctype"].lower().startswith("application/pdf")
                                           or body[:5] == b"%PDF-") else "",
                          "binary": "yes" if (body[:4] == b"PK\x03\x04" or body[:2] == b"\x1f\x8b"
                                              or res["ctype"].lower().split(";")[0].strip() in
                                              ("application/zip", "application/octet-stream",
                                               "application/x-zip-compressed", "application/gzip")) else "",
                          "tries": str(res["tries"]), "attempts": res["attempts"], "err": res["err"],
                          "utc": utc_now(), "rics": ";".join(rics_here), "src_dir": args.out_dir}
            if res["rc"] or not 200 <= res["http"] < 300:
                print("  %s %s  %s" % (pid, ",".join(rics_here)[:40],
                                       ("curl %d" % res["rc"]) if res["rc"] else "http %d" % res["http"]), flush=True)
            if k % 25 == 0 or k == len(distinct):
                print("  pages fetched: %d/%d" % (k, len(distinct)), flush=True)

    # classify
    manifest, own_refs = [], collections.OrderedDict()
    parsed_cache = {}
    for ric in targets:
        url = ric_url.get(ric, "")
        p = pages.get(url) if url else None
        row = {"ric": ric, "rtype": rtype.get(ric, ""), "url": url, "page_id": p["page_id"] if p else "",
               "page_http": p["http"] if p else "", "page_utc": p["utc"] if p else "", "anchor_own": "",
               "own_files": "", "own_flags": "", "other_rics": "", "n_unattributed": "", "n_month_refs": "",
               "n_file_tokens": "", "same_page_rics": ""}
        if p is None:
            row["status"] = "no_url"
            manifest.append(row)
            continue
        row["same_page_rics"] = ";".join(r for r in (p.get("rics") or "").split(";") if r and r != ric)
        rc, http = int(p.get("curl_rc") or 0), int(p.get("http") or 0)
        if rc:
            row["status"] = "error_curl_%d" % rc
        elif p.get("challenge") == "yes":
            row["status"] = "challenge"
        elif not 200 <= http < 300:
            row["status"] = "error_http_%d" % http
        elif p.get("pdf") == "yes":
            row["status"] = "registered_pdf"
        elif p.get("binary") == "yes":
            row["status"] = "registered_file"
        if "status" in row:
            manifest.append(row)
            continue
        if url not in parsed_cache:
            body = b""
            if p.get("body_file"):
                with gzip.open(os.path.join(p["src_dir"], "pages", p["body_file"]), "rb") as fh:
                    body = fh.read()
            parsed_cache[url] = parse_page(body, p.get("final_url") or url, mre, universe)
        parsed = parsed_cache[url]
        status, own = classify(ric, parsed)
        row["status"] = status
        row["anchor_own"] = "yes" if any(ric in c for c in parsed["anchor_codes"]) else ""
        refs = parsed["refs"]
        row["n_month_refs"] = len(refs)
        row["n_unattributed"] = sum(1 for r in refs if r["file"] and not r["codes"])
        row["n_file_tokens"] = parsed["n_file_tokens"]
        row["other_rics"] = ";".join(sorted(set(c for r in refs if r["file"] for c in r["codes"]) - {ric}))
        names = collections.OrderedDict()
        for r in own:
            names.setdefault(r["name"], []).append(r)
        flags = set()
        std = re.compile(r"^(t?)%s%s\.[a-z0-9.]+$" % (ric.lower(), args.month))
        for n, rs in names.items():
            if any(r["codes"].get(ric) for r in rs):
                flags.add("T_prefix")
            if not std.match(n.lower()):
                flags.add("nonstandard_name")
        if names and not any(n.lower().endswith(".zip") for n in names):
            flags.add("no_zip")
        row["own_files"] = ";".join(names)
        row["own_flags"] = ",".join(sorted(flags))
        manifest.append(row)
        if names:
            own_refs[ric] = (parsed["base"], names)

    # own files
    file_rows = []
    if args.fetch:
        os.makedirs(args.fetch, exist_ok=True)
    if True:
        for ric, (base, names) in own_refs.items():
            for name, rs in names.items():
                local = unquote(name)
                urls = uniq(u for r in sorted(rs, key=lambda r: url_rank(r["token"]))
                            for u in candidate_urls(r["token"], base))
                rec = {"ric": ric, "local_name": local, "tokens": " | ".join(uniq(r["token"] for r in rs)[:3]),
                       "url_used": "", "action": "listed", "http_status": "", "bytes": "", "sha256": "",
                       "content_check": "", "last_modified": "", "etag": "", "content_length": "",
                       "attempts": "", "utc": utc_now()}
                trail = []
                dest = os.path.join(args.fetch, local) if args.fetch else None
                present = bool(dest and os.path.isfile(dest) and os.path.getsize(dest) > 0)
                if dest and not present:
                    part = dest + ".part"
                    hdr = os.path.join(tmp_dir, "file.headers")
                    rec["action"] = "failed"
                    for u in urls:
                        st, n, htext = fetcher.get_file(u, part, hdr)
                        if st == "ok":
                            chk = content_check(part, local)
                            if chk in KEEP:
                                os.replace(part, dest)
                                h = parse_headers(htext)
                                rec.update(action="downloaded", url_used=u, http_status="ok", content_check=chk,
                                           last_modified=h.get("last-modified", ""), etag=h.get("etag", ""),
                                           content_length=h.get("content-length", ""))
                                trail.append("get ok%s" % ("" if n == 1 else " (tries %d)" % n))
                                break
                            st = "content_" + chk
                        trail.append("get %s%s" % (st, "" if n == 1 else " (tries %d)" % n))
                        rec["http_status"] = st
                        if os.path.exists(part):
                            os.remove(part)
                    if os.path.exists(part):
                        os.remove(part)
                elif args.head:
                    hdr = os.path.join(tmp_dir, "file.headers")
                    rec["action"] = "present_head_failed" if present else "listed_head_failed"
                    for u in urls:
                        st, n, htext, how = fetcher.head(u, hdr)
                        trail.append("%s %s" % (how, st))
                        rec["http_status"] = st
                        if st == "ok":
                            h = parse_headers(htext)
                            rec.update(action="present_head_ok" if present else "listed_head_ok", url_used=u,
                                       last_modified=h.get("last-modified", ""), etag=h.get("etag", ""),
                                       content_length=h.get("content-length", "") if how == "head" else
                                       h.get("content-range", "").rsplit("/", 1)[-1])
                            break
                elif present:
                    rec["action"] = "present"
                if dest and os.path.isfile(dest) and os.path.getsize(dest) > 0:
                    rec["bytes"] = os.path.getsize(dest)
                    rec["sha256"] = sha256_file(dest)
                    rec["content_check"] = rec["content_check"] or content_check(dest, local)
                rec["attempts"] = " | ".join(trail)
                file_rows.append(rec)

    # outputs
    out = args.out_dir
    if not args.reparse:
        write_csv(os.path.join(out, "pages.csv"),
                  ["page_id", "url", "final_url", "http", "curl_rc", "ctype", "bytes", "sha256", "body_file",
                   "headers_file", "last_modified", "challenge", "pdf", "binary", "tries", "attempts", "err", "utc",
                   "rics"],
                  list(pages.values()))
    write_csv(os.path.join(out, "manifest.csv"),
              ["ric", "rtype", "status", "anchor_own", "own_files", "own_flags", "other_rics", "n_unattributed",
               "n_month_refs", "n_file_tokens", "same_page_rics", "url", "page_id", "page_http", "page_utc"],
              manifest)
    write_csv(os.path.join(out, "files.csv"),
              ["ric", "local_name", "action", "url_used", "http_status", "bytes", "sha256", "content_check",
               "last_modified", "etag", "content_length", "tokens", "attempts", "utc"], file_rows)
    shutil.rmtree(tmp_dir, ignore_errors=True)

    counts = collections.Counter(r["status"] for r in manifest)
    keys = sorted(counts, key=lambda s: (STATUS_ORDER.index(s) if s in STATUS_ORDER else 50, s))
    xt = []
    if args.prev:
        prev = load_prev(args.prev)
        cells = collections.defaultdict(list)
        for r in manifest:
            cells[(prev.get(r["ric"], "(absent)"), r["status"])].append(r["ric"])
        for (a, b), rics in sorted(cells.items()):
            xt.append({"prev_status": a, "status": b, "n": len(rics), "rics": ";".join(rics)})
        write_csv(os.path.join(out, "crosstab.csv"), ["prev_status", "status", "n", "rics"], xt)
    by_type = collections.defaultdict(collections.Counter)
    for r in manifest:
        by_type[r["rtype"] or "(none)"][r["status"]] += 1
    type_rows = []
    for t in sorted(by_type):
        row = {"rtype": t, "n": sum(by_type[t].values())}
        row.update(dict((k, by_type[t][k]) for k in keys))
        type_rows.append(row)
    write_csv(os.path.join(out, "status_by_type.csv"), ["rtype", "n"] + keys, type_rows)
    actions = collections.Counter(r["action"] for r in file_rows)
    n_anchor = sum(1 for r in manifest if r["status"] == "own_file" and r["anchor_own"])
    try:
        curl_v = subprocess.run(["curl", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    except (OSError, IndexError):
        curl_v = ""
    report = {"tool": TOOL, "argv": sys.argv if argv is None else ["rule605_snapshot.py"] + list(argv),
              "python": sys.version.split()[0], "curl": curl_v, "started_utc": started, "finished_utc": utc_now(),
              "month": args.month, "reparse_of": args.reparse or "", "rics": len(targets),
              "distinct_pages": len(pages), "requests": fetcher.requests, "status_counts": dict(counts),
              "own_file_with_anchor": n_anchor, "file_actions": dict(actions)}
    with open(os.path.join(out, "run.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    print("\nstatus per RIC (%d RICs, %d distinct pages, %d requests)" % (len(targets), len(pages), fetcher.requests))
    for k in keys:
        extra = "   (found among <a href>: %d)" % n_anchor if k == "own_file" else ""
        print("  %-20s %3d%s" % (k, counts[k], extra))
    if len(type_rows) > 1 or (type_rows and type_rows[0]["rtype"] != "(none)"):
        labels = [abbr(k) for k in keys]
        print("\nstatus by reporter type")
        print("  %-34s %4s  %s" % ("type", "n", " ".join("%5s" % x for x in labels)))
        for row in type_rows:
            print("  %-34s %4d  %s" % (row["rtype"][:34], row["n"], " ".join("%5d" % row[k] for k in keys)))
        print("  " + "  ".join("%s=%s" % (abbr(k), k) for k in keys))
    if file_rows:
        print("own files: %d   %s" % (len(file_rows), "   ".join("%s %d" % kv for kv in sorted(actions.items()))))
        for r in file_rows:
            if r["action"] in ("failed", "present_head_failed", "listed_head_failed"):
                print("  FAILED %s %s: %s" % (r["ric"], r["local_name"], r["attempts"]))
    if xt:
        print("\nprevious status -> status")
        for c in xt:
            print("  %-26s -> %-16s %3d  %s" % (c["prev_status"], c["status"], c["n"],
                                                 c["rics"] if c["n"] <= 12 else ""))
    print("wrote %s" % out)
    print('\nr605log "snapshot %s (%s%s): %s; own files %s; out=%s"' % (
        args.month, started, ", reparse" if args.reparse else "",
        " ".join("%s=%d" % (k, counts[k]) for k in keys),
        " ".join("%s=%d" % kv for kv in sorted(actions.items())) or "none",
        os.path.basename(os.path.normpath(out))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
