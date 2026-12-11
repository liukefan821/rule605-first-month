#!/usr/bin/env python3
"""
rule605_harvest.py

Walks one report location per reporter and records which files exist for a target
month. Optionally downloads the target-month files and records their sha256.

Locations are resolved in this order:
  1. an overrides file mapping RIC to a URL
  2. the S3 pattern http://public.s3.com/rule605/<ric lowercase>/

Two page shapes are handled:
  - Apache-style directory index: filenames are read from the anchor list
  - any other HTML page: hrefs containing the target month are collected

Usage:
    python3 rule605_harvest.py --rics firms_broker_dealer.csv --month 202608 \
        --manifest manifest_202608.csv [--overrides overrides.csv] [--fetch DIR]
        [--sleep 1.5] [--limit N]

Exit codes:
    0  ran to completion
    1  usage or input error
"""

import argparse
import csv
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UA = "rule605-research-scanner/1.0 (academic data collection; contact via repo)"
S3_PATTERN = "http://public.s3.com/rule605/{ric}/"
ANCHOR = re.compile(r'<a\s+href="([^"]+)"', re.I)
FILENAME = re.compile(r"^(?P<stem>[A-Za-z0-9_\-]+?)(?P<yyyymm>\d{6})\.(?P<ext>[A-Za-z0-9]+)$")


def now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


CTRL = re.compile(r"[\x00-\x20\x7f]")


def clean_url(raw):
    """Unwraps mail-gateway rewrites and removes whitespace and control characters.

    Returns (url, list of transformations applied).
    """
    applied = []
    u = raw.strip()

    m = re.search(r"safelinks\.protection\.outlook\.com/\?url=([^&]+)", u, re.I)
    if m:
        u = urllib.parse.unquote(m.group(1))
        applied.append("safelinks")

    m = re.search(r"urldefense\.com/v3/__(.+?)__", u, re.I)
    if m:
        u = m.group(1)
        applied.append("urldefense")

    if CTRL.search(u):
        # the URL is cut at the first control character rather than having them removed,
        # so trailing text pasted after the address is dropped instead of concatenated
        u = CTRL.split(u)[0]
        applied.append("truncated-at-control-char")

    return u, applied


def http_get_urllib(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status if hasattr(resp, "status") else resp.getcode(), resp.read()


def http_get_curl(url, timeout=30):
    proc = subprocess.run(
        ["curl", "-sSL", "--compressed", "--max-time", str(timeout), "-w", "\n%{http_code}", url],
        capture_output=True)
    body = proc.stdout
    code = "000"
    nl = body.rfind(b"\n")
    if nl >= 0:
        code = body[nl + 1:].decode("ascii", "replace").strip() or "000"
        body = body[:nl]
    if proc.returncode != 0:
        raise OSError(f"curl exit {proc.returncode}: {proc.stderr.decode('utf-8','replace')[:120]}")
    if code.isdigit() and int(code) >= 400:
        raise urllib.error.HTTPError(url, int(code), "http error", None, None)
    return int(code) if code.isdigit() else code, body


def http_get(url, timeout=30, fetcher="curl", retries=2, backoff=20.0):
    last = None
    for attempt in range(retries + 1):
        try:
            if fetcher == "curl":
                return http_get_curl(url, timeout)
            return http_get_urllib(url, timeout)
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503) and attempt < retries:
                time.sleep(backoff * (2 ** attempt))
                continue
            raise
        except OSError as e:
            last = e
            if attempt < retries:
                time.sleep(backoff * (2 ** attempt))
                continue
            raise
    raise last


def list_candidates(html, base_url, month):
    """Returns (all_filenames, target_files, other_month_hrefs)."""
    hrefs = ANCHOR.findall(html)
    names, targets, other = [], [], []
    for h in hrefs:
        if h.startswith("?") or h.endswith("/") or h.startswith("/icons/"):
            continue
        tail = h.rsplit("/", 1)[-1]
        m = FILENAME.match(tail)
        if m:
            names.append(tail)
            if m.group("yyyymm") == month:
                targets.append(h)
        elif month in h:
            other.append(h)
    return names, targets, other


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_url(ric, overrides):
    if ric in overrides:
        return overrides[ric], "override"
    return S3_PATTERN.format(ric=ric.lower()), "s3-pattern"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rics", required=True, help="CSV with a 'ric' column")
    ap.add_argument("--month", required=True, help="YYYYMM")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--overrides", default=None, help="CSV with columns ric,url")
    ap.add_argument("--fetch", default=None, help="directory to download target-month files into")
    ap.add_argument("--sleep", type=float, default=1.5)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--fetcher", choices=["curl", "urllib"], default="curl")
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--backoff", type=float, default=20.0)
    args = ap.parse_args(argv)

    if not re.fullmatch(r"\d{6}", args.month):
        print("month must be YYYYMM", file=sys.stderr)
        return 1

    overrides = {}
    if args.overrides:
        with open(args.overrides, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("ric") and row.get("url"):
                    overrides[row["ric"].strip().upper()] = row["url"].strip()

    with open(args.rics, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("ric")]
    rics = []
    for r in rows:
        v = r["ric"].strip().upper()
        if v and v not in rics:
            rics.append(v)
    if args.limit:
        rics = rics[: args.limit]
    if not rics:
        print("no RICs found in --rics file", file=sys.stderr)
        return 1

    if args.fetcher == "curl" and shutil.which("curl") is None:
        print("curl not found; rerun with --fetcher urllib", file=sys.stderr)
        return 1

    if args.fetch:
        os.makedirs(args.fetch, exist_ok=True)

    fields = ["ric", "url", "url_raw", "url_cleaned", "url_source", "http_status", "index_bytes", "files_total",
              "target_count", "target_files", "downloaded", "sha256", "bytes",
              "other_month_hrefs", "fetched_at_utc", "note"]
    out = open(args.manifest, "w", newline="", encoding="utf-8")
    w = csv.DictWriter(out, fieldnames=fields)
    w.writeheader()

    counts = {"ok": 0, "with_target": 0, "error": 0, "downloaded": 0}
    for i, ric in enumerate(rics, 1):
        raw_url, src = resolve_url(ric, overrides)
        url, fixes = clean_url(raw_url)
        rec = {"ric": ric, "url": url, "url_raw": raw_url if fixes else "",
               "url_cleaned": ";".join(fixes), "url_source": src, "fetched_at_utc": now_utc(),
               "http_status": "", "index_bytes": "", "files_total": "", "target_count": 0,
               "target_files": "", "downloaded": "", "sha256": "", "bytes": "",
               "other_month_hrefs": "", "note": ""}
        try:
            status, body = http_get(url, fetcher=args.fetcher, retries=args.retries,
                                     backoff=args.backoff)
            html = body.decode("utf-8", errors="replace")
            rec["http_status"] = status
            rec["index_bytes"] = len(body)
            names, targets, other = list_candidates(html, url, args.month)
            rec["files_total"] = len(names)
            rec["target_count"] = len(targets)
            rec["target_files"] = ";".join(sorted(targets))
            rec["other_month_hrefs"] = ";".join(other[:5])
            if "Just a moment" in html[:400]:
                rec["note"] = "challenge page"
            counts["ok"] += 1
            if targets:
                counts["with_target"] += 1

            if args.fetch and targets:
                saved, digests, sizes = [], [], []
                for t in sorted(targets):
                    furl = urllib.parse.urljoin(url, t)
                    dest = os.path.join(args.fetch, os.path.basename(t))
                    try:
                        _, blob = http_get(furl, timeout=120, fetcher=args.fetcher,
                                           retries=args.retries, backoff=args.backoff)
                        with open(dest, "wb") as fh:
                            fh.write(blob)
                        saved.append(os.path.basename(dest))
                        digests.append(sha256_file(dest))
                        sizes.append(str(os.path.getsize(dest)))
                        counts["downloaded"] += 1
                    except Exception as e:
                        rec["note"] = (rec["note"] + f" | download failed {t}: {e}").strip(" |")
                    time.sleep(args.sleep)
                rec["downloaded"] = ";".join(saved)
                rec["sha256"] = ";".join(digests)
                rec["bytes"] = ";".join(sizes)
        except urllib.error.HTTPError as e:
            rec["http_status"] = e.code
            rec["note"] = "http error"
            counts["error"] += 1
        except Exception as e:
            rec["note"] = f"{type(e).__name__}: {e}"
            counts["error"] += 1

        w.writerow(rec)
        out.flush()
        print(f"[{i}/{len(rics)}] {ric:<6} {rec['http_status']!s:<4} "
              f"files={rec['files_total']!s:<5} target={rec['target_count']} {rec['note']}")
        time.sleep(args.sleep)

    out.close()
    print(f"\nreachable: {counts['ok']}   with {args.month} files: {counts['with_target']}   "
          f"errors: {counts['error']}   files downloaded: {counts['downloaded']}")
    print(f"manifest: {args.manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
