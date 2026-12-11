#!/usr/bin/env python3
"""
finra_detail_harvest.py

Fetches one FINRA firm detail page per reporter and extracts the external links
on that page. Saves each page to disk so re-runs skip what is already stored.

Input CSV must contain the columns 'ric' and 'detail_url'; 'firm' and 'slug' are
used when present.

Outputs:
  registered_urls.csv  one row per reporter with the candidate links found
  overrides_full.csv   ric,url for reporters with exactly one candidate

Usage:
    python3 finra_detail_harvest.py --rics firms_broker_dealer.csv \
        --pages-dir detail --out registered_urls.csv --overrides-out overrides_full.csv
        [--min-sleep 4] [--max-sleep 8] [--limit N] [--refetch-challenged] [--refetch-all]

Exit codes:
    0  ran to completion
    1  usage or input error
"""

import argparse
import csv
import os
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html import unescape

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
ANCHOR = re.compile(r'<a\s+[^>]*href="([^"]+)"', re.I)
LINK_TAG = re.compile(r'<link\s+[^>]*href="([^"]+)"', re.I)
CHALLENGE = re.compile(r"Just a moment|cf-browser-verification|challenge-platform", re.I)

DENY_HOSTS = (
    "twitter.com", "x.com", "linkedin.com", "facebook.com", "instagram.com",
    "youtube.com", "googletagmanager.com", "google.com", "doubleclick",
    "sec.gov", "ecfr.gov", "sifma.org", "fontawesome.com", "cdnjs.cloudflare.com",
    "jquery.com", "gstatic.com", "adobedtm.com", "typekit.net",
)


def now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_urllib(url, timeout=30):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        code = resp.status if hasattr(resp, "status") else resp.getcode()
        return code, resp.read()


def fetch_curl(url, dest, timeout=30):
    """Writes the body to dest via curl and returns (http_code, curl_exit_code)."""
    proc = subprocess.run(
        ["curl", "-sSL", "--compressed", "--max-time", str(timeout),
         "-w", "%{http_code}", "-o", dest, url],
        capture_output=True, text=True)
    code = proc.stdout.strip() or "000"
    return code, proc.returncode


def candidates(html):
    """External links that are not on the deny list, in document order."""
    hrefs = ANCHOR.findall(html) + LINK_TAG.findall(html)
    out = []
    for h in hrefs:
        h = unescape(h.strip())
        if not h.lower().startswith(("http://", "https://")):
            continue
        parts = h.split("/")
        if len(parts) < 3:
            continue
        host = parts[2].lower()
        if host.endswith("finra.org") or any(d in host for d in DENY_HOSTS):
            continue
        if h not in out:
            out.append(h)
    return out


def page_state(path):
    """Returns 'missing', 'challenge', or 'stored'."""
    if not os.path.exists(path):
        return "missing"
    with open(path, encoding="utf-8", errors="replace") as fh:
        head = fh.read(2000)
    return "challenge" if CHALLENGE.search(head) else "stored"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rics", required=True)
    ap.add_argument("--pages-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--overrides-out", default=None)
    ap.add_argument("--min-sleep", type=float, default=4.0)
    ap.add_argument("--max-sleep", type=float, default=8.0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--refetch-challenged", action="store_true")
    ap.add_argument("--refetch-all", action="store_true")
    ap.add_argument("--fetcher", choices=["curl", "urllib"], default="curl")
    ap.add_argument("--retries", type=int, default=3, help="retries on 429/503")
    ap.add_argument("--backoff-base", type=float, default=30.0, help="seconds before the first retry")
    args = ap.parse_args(argv)

    with open(args.rics, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh)]
    if not rows or "detail_url" not in rows[0]:
        print("input CSV needs a detail_url column", file=sys.stderr)
        return 1
    if args.limit:
        rows = rows[: args.limit]

    if args.fetcher == "curl" and shutil.which("curl") is None:
        print("curl not found; rerun with --fetcher urllib", file=sys.stderr)
        return 1

    os.makedirs(args.pages_dir, exist_ok=True)
    fields = ["ric", "firm", "detail_url", "page_file", "action", "http_status",
              "attempts", "page_bytes", "challenge", "n_candidates", "candidates",
              "checked_at_utc"]
    fout = open(args.out, "w", newline="", encoding="utf-8")
    w = csv.DictWriter(fout, fieldnames=fields)
    w.writeheader()

    singles, counts = [], {"fetched": 0, "cached": 0, "challenge": 0, "error": 0, "single": 0}
    for i, r in enumerate(rows, 1):
        ric = (r.get("ric") or "").strip().upper()
        url = (r.get("detail_url") or "").strip()
        slug = (r.get("slug") or ric or f"row{i}").strip()
        path = os.path.join(args.pages_dir, f"{slug}.html")
        rec = {"ric": ric, "firm": (r.get("firm") or "").strip(), "detail_url": url,
               "page_file": os.path.basename(path), "action": "", "http_status": "",
               "attempts": "", "page_bytes": "", "challenge": "", "n_candidates": 0,
               "candidates": "", "checked_at_utc": now_utc()}

        state = page_state(path)
        need = args.refetch_all or state == "missing" or (args.refetch_challenged and state == "challenge")

        if need and url:
            if args.fetcher == "curl":
                attempt = 0
                while True:
                    code, rc = fetch_curl(url, path)
                    if code in ("429", "503") and attempt < args.retries:
                        wait = args.backoff_base * (2 ** attempt)
                        print(f"        http={code}, waiting {wait:.0f}s "
                              f"(retry {attempt + 1}/{args.retries})")
                        time.sleep(wait)
                        attempt += 1
                        continue
                    break
                rec["attempts"] = attempt + 1
                rec["http_status"] = code
                size = os.path.getsize(path) if os.path.exists(path) else 0
                http_bad = code.isdigit() and int(code) >= 400
                if rc == 0 and size > 0 and not http_bad:
                    rec["action"] = "fetched"
                    counts["fetched"] += 1
                else:
                    # an error body is not kept, so a later run retries instead of caching it
                    if os.path.exists(path):
                        os.remove(path)
                    rec["action"] = "error"
                    rec["page_bytes"] = ""
                    rec["candidates"] = f"curl exit {rc}, http {code}, {size} bytes"
                    counts["error"] += 1
            else:
                try:
                    code, body = fetch_urllib(url)
                    with open(path, "wb") as fh:
                        fh.write(body)
                    rec["action"] = "fetched"
                    rec["http_status"] = code
                    counts["fetched"] += 1
                except urllib.error.HTTPError as e:
                    rec["action"] = "error"
                    rec["http_status"] = e.code
                    counts["error"] += 1
                except Exception as e:
                    rec["action"] = "error"
                    rec["candidates"] = f"{type(e).__name__}: {e}"
                    counts["error"] += 1
            time.sleep(random.uniform(args.min_sleep, args.max_sleep))
        elif not need:
            rec["action"] = "cached"
            counts["cached"] += 1
        else:
            rec["action"] = "no url"

        if os.path.exists(path):
            rec["page_bytes"] = os.path.getsize(path)
            with open(path, encoding="utf-8", errors="replace") as fh:
                html = fh.read()
            if CHALLENGE.search(html[:2000]):
                rec["challenge"] = "yes"
                counts["challenge"] += 1
            else:
                cands = candidates(html)
                rec["n_candidates"] = len(cands)
                rec["candidates"] = ";".join(cands)
                if len(cands) == 1 and ric:
                    singles.append({"ric": ric, "url": cands[0]})
                    counts["single"] += 1

        w.writerow(rec)
        fout.flush()
        print(f"[{i}/{len(rows)}] {ric:<6} {rec['action']:<8} "
              f"http={rec['http_status']!s:<5} {rec['page_bytes']!s:<7} "
              f"challenge={rec['challenge'] or 'no':<3} cands={rec['n_candidates']}")

    fout.close()
    if args.overrides_out:
        with open(args.overrides_out, "w", newline="", encoding="utf-8") as fh:
            ow = csv.DictWriter(fh, fieldnames=["ric", "url"])
            ow.writeheader()
            ow.writerows(singles)

    print(f"\nfetched: {counts['fetched']}   cached: {counts['cached']}   "
          f"challenge pages: {counts['challenge']}   errors: {counts['error']}")
    print(f"reporters with exactly one candidate link: {counts['single']}")
    print(f"registered urls: {args.out}" + (f"   overrides: {args.overrides_out}" if args.overrides_out else ""))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        # stdout was closed early (e.g. output piped into `head`); silence the flush at exit.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        sys.exit(1)
