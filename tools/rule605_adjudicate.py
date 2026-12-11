#!/usr/bin/env python3
"""
rule605_adjudicate.py (v1)

Chooses one registered report location per reporter (RIC) for one report month.

Subcommands
  run    Clean and collapse the candidate URLs taken from the FINRA detail pages,
         probe reporters that still hold two or more candidate groups, and write
         into --out-dir: candidates.csv, decisions.csv, overrides_auto.csv,
         manual_check.csv, manual_check.md, pathology_counts.csv, run.json and
         bodies/ (the probed response bodies).
  merge  Combine the existing overrides, overrides_auto.csv and a filled
         manual_check.csv into one overrides file with one row per RIC.

Mechanical rules of `run`, in this order
  1 cleanup  remove zero-width characters; cut at the first whitespace or control
             character; strip trailing quotes, brackets and punctuation
  2 unwrap   Outlook safelinks (url= parameter); Proofpoint urldefense v1/v2/v3
  3 merge    candidates that differ only in scheme (http/https) or in a trailing
             slash form one group
  4 prune    a directory group whose path is a proper ancestor (segment-wise,
             case-insensitive) of another directory group on the same host is
             dropped

Probe of `run`
  curl GET of every remaining group when a reporter still holds two or more
  groups. Variants are tried https first, then the trailing-slash form for
  directory-like paths. The body is searched for <RIC><YYYYMM> preceded by a
  non-alphanumeric character; the old-rule form T<RIC><YYYYMM> is recorded
  separately. Wrapper services (safelinks, urldefense) are never requested.

Existing overrides: when a RIC appears on more than one row, the later row is
used (HANDOFF v2, trap 5).

Exit codes: 0 done; 1 input or usage error; 2 merge conflict (nothing written)
"""

import argparse
import base64
import collections
import csv
import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import string
import subprocess
import sys
import time
from urllib.parse import parse_qs, unquote, urlsplit

TOOL = "rule605_adjudicate v1"
DEFAULT_DEADLINE = "2026-10-01T04:00:00Z"  # 12:00 SGT, the post-deadline run time in HANDOFF v2 section 5

ZW_RE = re.compile("[\u200b\u200c\u200d\u200e\u200f\u2060\ufeff]")
CUT_RE = re.compile("[\x00-\x20\x7f-\x9f\u2028\u2029]")
TRAIL_CHARS = "\"'<>()[]{}.,;:"
EMAIL_RE = re.compile(r"[A-Za-z0-9._+-]+(?:@|%40)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", re.I)
SPLIT_RE = re.compile(r";(?=\s*https?://)", re.I)

SAFELINKS_RE = re.compile(r"(?:^|\.)safelinks\.protection\.(?:outlook\.com|office365\.us)$")
UD_HOSTS = ("urldefense.proofpoint.com", "urldefense.com", "urldefense.us")
UD_VER_RE = re.compile(r"urldefense(?:\.proofpoint)?\.(?:com|us)/(v[0-9])/", re.I)
UD_V1_RE = re.compile(r"u=(?P<url>.+?)&k=")
UD_V2_RE = re.compile(r"u=(?P<url>.+?)&[dc]=")
UD_V3_RE = re.compile(r"v3/__(?P<url>.+?)__(?:;(?P<enc>[^!]*)!|;|$)")
UD_V3_TOKEN = re.compile(r"\*(\*.)?")
UD_V3_RUN = dict((c, i + 2) for i, c in enumerate(
    string.ascii_uppercase + string.ascii_lowercase + string.digits + "-_"))

NUM606_RE = re.compile(r"(?<![0-9])606(?![0-9])")
NUM605_RE = re.compile(r"(?<![0-9])605(?![0-9])")
HOME_RE = re.compile(r"^/?(?:(?:index|default|home)\.(?:html?|php|aspx?|jsp))?$", re.I)
# disclosure hosts observed in the 2026-08 cycle (HANDOFF v2 section 4, item 5)
VENDOR_DOMAINS = ("s3.com", "vista-one-solutions.com", "karngroup.com",
                  "bestxstats.com", "bxstech.com", "abelnoser.com")

CHALLENGE_RE = re.compile(
    r"<title>\s*(?:just a moment|attention required|access denied)"
    r"|cf-browser-verification|challenge-platform|cf_chl_|/cdn-cgi/challenge", re.I)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
OTHER_FILE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{4})([0-9]{6})\.(?:zip|csv|pdf|txt|dat)", re.I)
RETRY_HTTP = (0, 429, 500, 502, 503, 504)
RETRY_CURL = (7, 28, 52, 55, 56)
KIND_RANK = {"ok": 0, "retry": 1, "neg": 2, "skipped": 3}
TYPE_COLS = ("type", "firm_type", "reporter_type", "category", "kind", "rtype")
WRAPPER_FLAGS = ("ws_ctrl", "safelinks", "urldefense", "unwrap_failed")
GROUP_FLAGS = ("variant_merged", "case_variant", "parent_dir", "path_other_ric")

# pathology category codes used in notes/url_pathologies.md
CATEGORY = {
    "safelinks": "P1", "urldefense&path_other_ric": "P2", "ws_ctrl": "P3",
    "static_pdf": "P4", "pdf_content": "P4", "rule606": "P5", "title_rule606": "P5",
    "case_variant": "P6", "homepage": "P7", "parent_dir": "P8",
}

QUESTION_ZH = {
    "MANUAL_FOREIGN_RIC_PATH": "问题：唯一候选的目录名是另一家的 RIC——确认它是否为本 RIC 的报告位置",
    "MANUAL_UNWRAP_FAILED": "问题：包装链接无法解包（判定器未请求它）——确认目标位置",
    "MANUAL_MULTI_HIT": "问题：多个候选都含本月文件且响应内容不同——选哪一个",
    "MANUAL_NO_VALID": "问题：候选均不是可解析的 http(s) URL——查看详情页",
    "MANUAL_NO_CANDIDATE": "问题：详情页没有外链——确认详情页是否确无登记位置",
    "MANUAL_NOT_PROBED": "问题：未 probe（--probe-scope none）——选报告位置",
    "MANUAL_NO_HIT": "问题：各候选页面均未出现本月文件名——选报告位置，或填 NONE",
}
MANUAL_ORDER = ["MANUAL_FOREIGN_RIC_PATH", "MANUAL_UNWRAP_FAILED", "MANUAL_MULTI_HIT",
                "MANUAL_NO_VALID", "MANUAL_NO_CANDIDATE", "MANUAL_NOT_PROBED", "MANUAL_NO_HIT"]


# ---------------------------------------------------------------- helpers

def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(s):
    return dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


def redact(s):
    return EMAIL_RE.sub("<email>", s or "")


def uniq(seq):
    out = []
    for x in seq:
        if x not in out:
            out.append(x)
    return out


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        fields = [f.strip() for f in (rd.fieldnames or []) if f is not None]
        rows = []
        for r in rd:
            rows.append(dict((k.strip(), v if isinstance(v, str) else "")
                             for k, v in r.items() if k is not None))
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
        for r in rows:
            w.writerow(r)


def split_candidates(field):
    """Splits the ';'-joined candidates field only where ';' precedes http(s)://."""
    field = (field or "").strip()
    return [p.strip() for p in SPLIT_RE.split(field) if p.strip()] if field else []


# ---------------------------------------------------------------- URL cleaning

def cleanup(s):
    """Removes zero-width characters, cuts at the first whitespace/control
    character and strips trailing quotes, brackets and punctuation.
    Returns (text, flags, notes)."""
    flags, notes = [], []
    s = (s or "").strip()
    if ZW_RE.search(s):
        s = ZW_RE.sub("", s)
        flags.append("ws_ctrl")
        notes.append("zero-width removed")
    m = CUT_RE.search(s)
    if m:
        tail = s[m.start():]
        s = s[:m.start()]
        flags.append("ws_ctrl")
        notes.append("cut at U+%04X, tail %r" % (ord(m.group(0)), redact(tail)[:40]))
    t = s.rstrip(TRAIL_CHARS)
    if t != s:
        flags.append("ws_ctrl")
        notes.append("trailing %r stripped" % s[len(t):])
        s = t
    return s, flags, notes


def urldefense_decode(url):
    """Returns (inner URL or None, version) for a Proofpoint urldefense URL."""
    m = UD_VER_RE.search(url)
    ver = m.group(1).lower() if m else "?"
    try:
        if ver == "v1":
            mm = UD_V1_RE.search(url)
            return (html.unescape(unquote(mm.group("url"))) if mm else None), ver
        if ver == "v2":
            mm = UD_V2_RE.search(url)
            if not mm:
                return None, ver
            return html.unescape(unquote(mm.group("url").translate(str.maketrans("-_", "%/")))), ver
        if ver == "v3":
            mm = UD_V3_RE.search(url)
            if not mm:
                return None, ver
            body, enc = unquote(mm.group("url")), mm.group("enc") or ""
            dec = base64.urlsafe_b64decode(enc + "=" * (-len(enc) % 4)).decode("utf-8") if enc else ""
            out, pos, k = [], 0, 0
            for t in UD_V3_TOKEN.finditer(body):
                out.append(body[pos:t.start()])
                n = 1 if t.group(0) == "*" else UD_V3_RUN[t.group(0)[-1]]
                if k + n > len(dec):
                    return None, ver
                out.append(dec[k:k + n])
                k += n
                pos = t.end()
            out.append(body[pos:])
            return "".join(out), ver
    except (ValueError, KeyError, UnicodeDecodeError):
        return None, ver
    return None, ver


def unwrap(url):
    """Unwraps nested safelinks / urldefense URLs. Returns (url, flags, notes)."""
    flags, notes = [], []
    for _ in range(4):
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower()
        except ValueError:
            break
        if SAFELINKS_RE.search(host):
            flags.append("safelinks")
            inner = parse_qs(parts.query).get("url", [""])[0]
            if not inner:
                flags.append("unwrap_failed")
                break
            url = inner
            continue
        if host in UD_HOSTS:
            flags.append("urldefense")
            inner, ver = urldefense_decode(url)
            notes.append("urldefense " + ver)
            if not inner:
                flags.append("unwrap_failed")
                break
            url = inner
            continue
        break
    return url, flags, notes


def clean_url(raw):
    """cleanup -> unwrap -> cleanup. Returns (url, flags, notes)."""
    s, f1, n1 = cleanup(raw)
    s, f2, n2 = unwrap(s)
    f3, n3 = [], []
    if f2:
        s, f3, n3 = cleanup(s)
    return s, f1 + f2 + f3, n1 + n2 + n3


def canon(url):
    """(scheme, netloc, path, query) with lower-case scheme and host, default
    port removed and fragment dropped. Raises ValueError for non-http(s) input."""
    p = urlsplit(url)
    scheme = p.scheme.lower()
    host = (p.hostname or "").lower()
    if scheme not in ("http", "https") or not host:
        raise ValueError("not an http(s) URL: %r" % url[:80])
    port = p.port
    if ":" in host:
        host = "[%s]" % host
    if port is None or (scheme, port) in (("http", 80), ("https", 443)):
        netloc = host
    else:
        netloc = "%s:%d" % (host, port)
    return scheme, netloc, p.path or "/", p.query


def build(scheme, netloc, path, query):
    return "%s://%s%s%s" % (scheme, netloc, path, "?" + query if query else "")


def dir_like(path):
    return path.endswith("/") or "." not in path.rstrip("/").rsplit("/", 1)[-1]


def location_key(url):
    """Key under which scheme and trailing-slash variants coincide."""
    _, netloc, path, query = canon(url)
    return netloc, path.rstrip("/"), query


def variant_rank(url):
    scheme, _, path, _ = canon(url)
    slash_ok = path.endswith("/") if dir_like(path) else not path.endswith("/")
    return (0 if scheme == "https" else 1, 0 if slash_ok else 1)


def path_token(path, ric, all_rics):
    """Relation of the last directory segment (when it is 4 letters) to RICs."""
    segs = [s for s in path.split("/") if s]
    if not segs:
        return "none"
    seg = segs[-1] if dir_like(path) else (segs[-2] if len(segs) > 1 else "")
    if not re.fullmatch(r"[A-Za-z]{4}", seg or ""):
        return "none"
    tok = seg.upper()
    if tok == ric:
        return "self"
    return ("other:" + tok) if tok in all_rics else ("unknown:" + seg)


def url_flags(parts):
    _, netloc, path, query = parts
    flags = []
    pq = (path + "?" + query).lower()
    if path.lower().endswith(".pdf"):
        flags.append("static_pdf")
    if NUM606_RE.search(pq) and not NUM605_RE.search(pq):
        flags.append("rule606")
    if HOME_RE.match(path) and not query:
        flags.append("homepage")
    host = netloc if netloc.startswith("[") else netloc.split(":")[0]
    if any(host == d or host.endswith("." + d) for d in VENDOR_DOMAINS):
        flags.append("vendor_host")
    return flags


# ---------------------------------------------------------------- candidates and groups

class Cand(object):
    def __init__(self, ric, idx, raw):
        self.ric, self.idx, self.raw = ric, idx, raw
        self.url, self.parts, self.flags, self.notes = "", None, [], []
        self.gid, self.role = 0, ""

    def prepare(self):
        s, flags, notes = clean_url(self.raw)
        if EMAIL_RE.search(self.raw):
            flags.append("email_in_url")
        try:
            self.parts = canon(s)
            self.url = build(*self.parts)
            flags += url_flags(self.parts)
        except ValueError:
            self.url, self.role = s, "invalid"
            flags.append("invalid")
        self.flags, self.notes = uniq(flags), notes


class Group(object):
    def __init__(self, gid, key):
        self.gid, self.key = gid, key
        self.members, self.variants = [], []
        self.flags, self.dropped, self.token, self.probe = set(), "", "none", None

    @property
    def rep(self):
        return self.variants[0]


def collapse(ric, raws, all_rics):
    """Applies the mechanical rules. Returns (candidates, groups, remaining groups)."""
    cands = [Cand(ric, i, r) for i, r in enumerate(raws, 1)]
    groups, index = [], {}
    for c in cands:
        c.prepare()
        if c.role == "invalid":
            continue
        key = (c.parts[1], c.parts[2].rstrip("/"), c.parts[3])
        g = index.get(key)
        if g is None:
            g = index[key] = Group(len(groups) + 1, key)
            groups.append(g)
        g.members.append(c)
        c.gid = g.gid

    for g in groups:
        urls = uniq(c.url for c in g.members)
        g.variants = sorted(urls, key=lambda u: (variant_rank(u), urls.index(u)))
        rep_set, seen = False, set()
        for c in g.members:
            if c.url == g.rep and not rep_set:
                c.role, rep_set = "rep", True
            elif c.url in seen or c.url == g.rep:
                c.role = "duplicate"
            else:
                c.role = "variant"
            seen.add(c.url)
            g.flags.update(c.flags)
        if len(urls) > 1:
            g.flags.add("variant_merged")
        g.token = path_token(canon(g.rep)[2], ric, all_rics)
        if g.token.startswith("other:"):
            g.flags.add("path_other_ric")

    buckets = collections.defaultdict(list)
    for g in groups:
        buckets[(g.key[0], g.key[1].lower(), g.key[2].lower())].append(g)
    for lst in buckets.values():
        if len(lst) > 1:
            for g in lst:
                g.flags.add("case_variant")

    for a in groups:
        _, na, pa, qa = canon(a.rep)
        if qa or not dir_like(pa):
            continue
        sa = [s.lower() for s in pa.split("/") if s]
        for b in groups:
            if b is a:
                continue
            _, nb, pb, _ = canon(b.rep)
            if nb != na or not dir_like(pb):
                continue
            sb = [s.lower() for s in pb.split("/") if s]
            if len(sa) < len(sb) and sb[:len(sa)] == sa:
                a.dropped = "parent_of:g%d" % b.gid
                a.flags.add("parent_dir")
                break
    return cands, groups, [g for g in groups if not g.dropped]


# ---------------------------------------------------------------- probe

def stem_res(ric, month):
    stem = re.escape(ric + month)
    return (re.compile(r"(?<![A-Za-z0-9])" + stem + r"[A-Za-z0-9._-]*", re.I),
            re.compile(r"(?<![A-Za-z0-9])T" + stem + r"[A-Za-z0-9._-]*", re.I))


def classify(r, head):
    if r["exit"] not in (0, 63):
        return "retryable" if r["exit"] in RETRY_CURL else "error"
    if CHALLENGE_RE.search(head):
        return "challenge"
    if r["http"] in RETRY_HTTP:
        return "retryable"
    if 200 <= r["http"] < 300:
        return "ok"
    return "http_%d" % r["http"]


def status_kind(status):
    if status == "ok":
        return "ok"
    if status in ("retryable", "challenge"):
        return "retry"
    if status == "skipped":
        return "skipped"
    return "neg"


def body_ext(ctype, is_pdf):
    c = (ctype or "").lower()
    if is_pdf:
        return ".pdf"
    if "xml" in c:
        return ".xml"
    if "html" in c or not c:
        return ".html"
    if c.startswith("text/"):
        return ".txt"
    return ".bin"


class Prober(object):
    def __init__(self, args, bodies_dir):
        self.args, self.dir = args, bodies_dir
        self.requests, self.last = 0, 0.0

    def _curl(self, url, dest, wait):
        if self.requests:
            gap = wait - (time.monotonic() - self.last)
            if gap > 0:
                time.sleep(gap)
        fmt = "%{http_code}\t%{url_effective}\t%{content_type}"
        cmd = ["curl", "-sS", "-g", "-L", "--max-redirs", "5", "--compressed",
               "--max-time", str(self.args.timeout), "--max-filesize", str(self.args.max_bytes),
               "-o", dest, "-w", fmt, url]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=self.args.timeout + 30)
            out, rc, err = p.stdout or "", p.returncode, (p.stderr or "").strip()
        except subprocess.TimeoutExpired:
            out, rc, err = "", 28, "subprocess timeout"
        self.requests += 1
        self.last = time.monotonic()
        f = out.split("\t")
        return {"exit": rc, "http": int(f[0]) if f[0].isdigit() else 0,
                "final_url": f[1] if len(f) > 1 else "", "ctype": f[2] if len(f) > 2 else "",
                "err": err.splitlines()[0][:160] if err else ""}

    def fetch(self, url, dest):
        r = None
        for i in range(self.args.retries + 1):
            if os.path.exists(dest):
                os.remove(dest)
            r = self._curl(url, dest, self.args.sleep * (2 ** i))
            r["tries"] = i + 1
            retry = r["exit"] in RETRY_CURL or (r["exit"] in (0, 63) and r["http"] in RETRY_HTTP)
            if not retry:
                break
        return r

    def probe_group(self, g, ric, month):
        rec = {"status": "skipped", "kind": "skipped", "url": "", "http": "", "final_url": "",
               "ctype": "", "bytes": 0, "title": "", "hits": [], "hit_zip": False,
               "old_hits": [], "other_rics": [], "pdf": False, "probe_utc": "",
               "body_file": "", "sha256": "", "attempts": "", "flags": []}
        if "unwrap_failed" in g.flags:
            rec["attempts"] = "not requested: wrapper URL could not be unwrapped"
            return rec
        new_re, old_re = stem_res(ric, month)
        best, trail, parts = None, [], []
        for j, v in enumerate(g.variants, 1):
            dest = os.path.join(self.dir, "%s_g%d_v%d.part" % (ric, g.gid, j))
            parts.append(dest)
            r = self.fetch(v, dest)
            body = b""
            if os.path.exists(dest):
                with open(dest, "rb") as fh:
                    body = fh.read()
            status = classify(r, body[:20000].decode("latin-1"))
            note = status if status != "error" else "error(curl %d)" % r["exit"]
            if r["tries"] > 1:
                note += " tries=%d" % r["tries"]
            trail.append("%s -> %s" % (v, note))
            cur = dict(r, url=v, status=status, body=body, utc=utc_now())
            if best is None or KIND_RANK[status_kind(status)] < KIND_RANK[status_kind(best["status"])]:
                best = cur
            if status == "ok":
                break
        body = best["body"]
        text = body.decode("latin-1")
        rec.update(status=best["status"], kind=status_kind(best["status"]), url=best["url"],
                   http=best["http"], final_url=best["final_url"], ctype=best["ctype"],
                   bytes=len(body), probe_utc=best["utc"], attempts=" | ".join(trail))
        m = TITLE_RE.search(body.decode("utf-8", "replace"))
        if m:
            rec["title"] = re.sub(r"\s+", " ", html.unescape(m.group(1))).strip()[:100]
        rec["pdf"] = best["ctype"].lower().startswith("application/pdf") or body[:5] == b"%PDF-"
        if rec["status"] == "ok":
            rec["hits"] = sorted(set(x.group(0) for x in new_re.finditer(text)))
            rec["hit_zip"] = any(h.lower().endswith(".zip") for h in rec["hits"])
            rec["old_hits"] = sorted(set(x.group(0) for x in old_re.finditer(text)))
            rec["other_rics"] = sorted(set(
                x.group(1).upper() for x in OTHER_FILE_RE.finditer(text)
                if x.group(2) == month and x.group(1).upper() != ric))
        flags = []
        if rec["status"] == "challenge":
            flags.append("challenge")
        if rec["pdf"]:
            flags.append("pdf_content")
        t = rec["title"].lower()
        if NUM606_RE.search(t) and not NUM605_RE.search(t):
            flags.append("title_rule606")
        if rec["other_rics"]:
            flags.append("lists_other_ric_files")
        if rec["old_hits"] and not rec["hits"]:
            flags.append("old_format_only")
        rec["flags"] = flags
        if body:
            name = "%s_g%d%s" % (ric, g.gid, body_ext(best["ctype"], rec["pdf"]))
            with open(os.path.join(self.dir, name), "wb") as fh:
                fh.write(body)
            rec["body_file"] = name
            rec["sha256"] = hashlib.sha256(body).hexdigest()
        for pth in parts:
            if os.path.exists(pth):
                os.remove(pth)
        return rec


def decide_after_probe(groups):
    """Returns (decision, picked group or None, evidence) for probed groups."""
    ok = [g for g in groups if g.probe and g.probe["kind"] == "ok"]
    for key in ("hit_zip", "hits"):
        hit = [g for g in ok if g.probe[key]]
        if len(hit) == 1:
            ev = "g%d:%s" % (hit[0].gid, ",".join(hit[0].probe["hits"]))
            return ("AUTO_UNIQUE_HIT" if key == "hit_zip" else "AUTO_UNIQUE_HIT_NONZIP"), hit[0], ev
        if len(hit) > 1:
            gids = ",".join("g%d" % g.gid for g in hit)
            if len(set(g.probe["sha256"] for g in hit)) == 1:
                return "AUTO_IDENTICAL_HITS", hit[0], "identical bodies " + gids
            return "MANUAL_MULTI_HIT", None, "hits in " + gids
    if any(g.probe and g.probe["kind"] == "retry" for g in groups):
        return "RETRY_PROBE", None, ""
    return "MANUAL_NO_HIT", None, ""


def group_info(g):
    bits = []
    p = g.probe
    if p is None:
        bits.append("not probed")
    elif p["kind"] == "skipped":
        bits.append("not requested")
    else:
        bits.append("status=%s" % p["status"])
        if p["title"]:
            bits.append('title="%s"' % p["title"].replace('"', "'")[:60])
        if p["status"] == "ok":
            bits.append("files=%s" % (",".join(p["hits"]) or "-"))
            if p["old_hits"]:
                bits.append("old=%s" % ",".join(p["old_hits"]))
            if p["other_rics"]:
                bits.append("other_rics=%d" % len(p["other_rics"]))
    fl = sorted(g.flags | set(p["flags"] if p else []))
    if fl:
        bits.append("flags=%s" % ",".join(fl))
    return "; ".join(bits)


def load_overrides(path):
    fields, rows = read_rows(path)
    rc, uc = pick_col(fields, ("ric",)), pick_col(fields, ("url",))
    if not rc or not uc:
        raise SystemExit("overrides file needs ric and url columns: %s" % path)
    eff, order, dups, conflicts = {}, [], 0, []
    for r in rows:
        ric, url = r[rc].strip().upper(), r[uc].strip()
        if not ric:
            continue
        if ric in eff:
            if eff[ric] == url:
                dups += 1
            else:
                conflicts.append((ric, eff[ric], url))
        else:
            order.append(ric)
        eff[ric] = url
    return eff, order, {"rows": len(rows), "unique": len(order),
                        "exact_duplicates": dups, "conflicts": conflicts}


def dirty_flags(url):
    cu, fl, _ = clean_url(url)
    return cu, [f for f in uniq(fl) if f in WRAPPER_FLAGS]


# ---------------------------------------------------------------- run

def cmd_run(args):
    if not re.fullmatch(r"[0-9]{6}", args.month):
        return fail("--month must be YYYYMM")
    try:
        deadline = parse_utc(args.deadline_utc)
    except ValueError:
        return fail("--deadline-utc must look like 2026-10-01T04:00:00Z")
    if args.probe_scope != "none" and shutil.which("curl") is None:
        return fail("curl not found on PATH")
    if os.path.isdir(args.out_dir) and os.listdir(args.out_dir) and not args.force:
        return fail("out-dir is not empty: %s (choose a new directory or pass --force)" % args.out_dir)
    bodies_dir = os.path.join(args.out_dir, "bodies")
    os.makedirs(bodies_dir, exist_ok=True)
    started = utc_now()

    fields, reg = read_rows(args.registered)
    c_ric, c_cand = pick_col(fields, ("ric",)), pick_col(fields, ("candidates",))
    if not c_ric or not c_cand:
        return fail("%s needs ric and candidates columns (found: %s)" % (args.registered, ", ".join(fields)))
    c_firm, c_n = pick_col(fields, ("firm",)), pick_col(fields, ("n_candidates",))
    c_act, c_chal = pick_col(fields, ("action",)), pick_col(fields, ("challenge",))
    c_page = pick_col(fields, ("page_file",))

    firms, rtypes, universe = {}, {}, set()
    if args.universe:
        uf, urows = read_rows(args.universe)
        u_ric, u_firm, u_type = pick_col(uf, ("ric",)), pick_col(uf, ("firm",)), pick_col(uf, TYPE_COLS)
        if not u_ric:
            return fail("%s needs a ric column" % args.universe)
        for r in urows:
            ric = r[u_ric].strip().upper()
            if not ric:
                continue
            universe.add(ric)
            if u_firm and r[u_firm].strip():
                firms.setdefault(ric, r[u_firm].strip())
            if u_type and r[u_type].strip():
                t = r[u_type].strip()
                known = rtypes.get(ric, "")
                if t not in known.split("; "):
                    rtypes[ric] = (known + "; " + t) if known else t

    reg_by, mismatches, dup_rows = collections.OrderedDict(), [], 0
    for r in reg:
        ric = r[c_ric].strip().upper()
        if not ric:
            continue
        e = reg_by.get(ric)
        if e is None:
            e = reg_by[ric] = {"raws": [], "firm": "", "page": "", "available": False}
        else:
            dup_rows += 1
        action = r.get(c_act, "").strip().lower() if c_act else ""
        chal = r.get(c_chal, "").strip().lower() if c_chal else ""
        if action not in ("error", "no url") and chal != "yes":
            e["available"] = True
            raws = split_candidates(r[c_cand])
            n_decl = r.get(c_n, "").strip() if c_n else ""
            if n_decl.isdigit() and int(n_decl) != len(raws):
                mismatches.append([ric, int(n_decl), len(raws)])
            for x in raws:
                if x not in e["raws"]:
                    e["raws"].append(x)
        if c_firm and not e["firm"]:
            e["firm"] = r.get(c_firm, "").strip()
        if c_page and not e["page"]:
            e["page"] = r.get(c_page, "").strip()

    eff, ovr_order, ovr = {}, [], {"rows": 0, "unique": 0, "exact_duplicates": 0, "conflicts": []}
    if args.overrides:
        eff, ovr_order, ovr = load_overrides(args.overrides)
    dirty = []
    for ric in ovr_order:
        cu, fl = dirty_flags(eff[ric])
        if fl:
            dirty.append({"ric": ric, "url": redact(eff[ric]), "cleaned": cu, "flags": ",".join(fl)})

    all_rics = set(reg_by) | universe
    only = set(x.strip().upper() for x in args.only.split(",") if x.strip())
    targets = sorted(r for r in all_rics if not only or r in only)
    prober = Prober(args, bodies_dir)

    cand_rows, dec_rows, auto_rows, manual, retry, unavailable = [], [], [], [], [], []
    patho = collections.OrderedDict()

    def count(level, flag, ric):
        k = (level, flag)
        if k not in patho:
            patho[k] = [0, set()]
        patho[k][0] += 1
        patho[k][1].add(ric)

    for ric in targets:
        e = reg_by.get(ric)
        has_ovr = bool(eff.get(ric, "").strip())
        firm = (e["firm"] if e else "") or firms.get(ric, "")
        page = os.path.join(args.pages_dir, e["page"]) if e and e["page"] else ""
        row = {"ric": ric, "firm": firm, "rtype": rtypes.get(ric, ""),
               "existing_override": redact(eff.get(ric, "")), "detail_page": page}
        if e is None or not e["available"]:
            basis = "NOT_HARVESTED" if e is None else "DETAIL_UNAVAILABLE"
            row.update(decision="HAS_OVERRIDE" if has_ovr else basis, basis_decision=basis)
            dec_rows.append(row)
            if not has_ovr:
                unavailable.append({"ric": ric, "decision": basis})
            continue

        cands, groups, remaining = collapse(ric, e["raws"], all_rics)
        rules = []
        if any("ws_ctrl" in c.flags for c in cands):
            rules.append("cleanup")
        if any(f in c.flags for c in cands for f in ("safelinks", "urldefense")):
            rules.append("unwrap")
        if any(len(g.members) > 1 for g in groups):
            rules.append("merge")
        if any(g.dropped for g in groups):
            rules.append("prune")

        pick, evidence, probed = None, "", False
        want_probe = args.probe_scope == "multi" or (args.probe_scope == "pending" and not has_ovr)
        if not e["raws"]:
            basis = "MANUAL_NO_CANDIDATE"
        elif not remaining:
            basis = "MANUAL_NO_VALID"
        elif len(remaining) == 1:
            g = remaining[0]
            if "unwrap_failed" in g.flags:
                basis = "MANUAL_UNWRAP_FAILED"
            elif "path_other_ric" in g.flags:
                basis = "MANUAL_FOREIGN_RIC_PATH"
                if want_probe:
                    g.probe = prober.probe_group(g, ric, args.month)
                    probed = True
                    d, p_, ev = decide_after_probe(remaining)
                    if d.startswith("AUTO") or d == "RETRY_PROBE":
                        basis, pick, evidence = d, p_, ev
            else:
                basis, pick = "AUTO_MECH_SINGLE", g
        elif want_probe:
            for g in remaining:
                g.probe = prober.probe_group(g, ric, args.month)
            probed = True
            basis, pick, evidence = decide_after_probe(remaining)
        else:
            basis = "MANUAL_NOT_PROBED"

        if pick is None:
            pick_url = ""
        elif pick.probe and pick.probe["kind"] == "ok":
            pick_url = pick.probe["url"]
        else:
            pick_url = pick.rep
        times = [g.probe["probe_utc"] for g in remaining if g.probe and g.probe["probe_utc"]]
        last_probe = max(times) if times else ""
        before = ("yes" if parse_utc(last_probe) < deadline else "no") if last_probe else ""

        check = ""
        if has_ovr:
            try:
                okey = location_key(clean_url(eff[ric])[0])
            except ValueError:
                okey = None
            if basis.startswith("AUTO"):
                check = "agree" if okey == location_key(pick_url) else "differs"
            elif remaining:
                check = "among_remaining" if okey in [g.key for g in remaining] else "not_among_remaining"

        n_merged = sum(len(g.members) - 1 for g in groups)
        n_pruned = sum(1 for g in groups if g.dropped)
        n_invalid = sum(1 for c in cands if c.role == "invalid")
        mech = "registered %d -> groups %d -> remaining %d (merged %d, pruned %d, invalid %d)" % (
            len(cands), len(groups), len(remaining), n_merged, n_pruned, n_invalid)
        row.update(n_registered=len(cands), n_groups=len(groups), n_remaining=len(remaining),
                   rules=",".join(rules), decision="HAS_OVERRIDE" if has_ovr else basis,
                   basis_decision=basis, pick_url=pick_url, pick_group="g%d" % pick.gid if pick else "",
                   evidence=evidence, override_check=check, probe_before_deadline=before,
                   last_probe_utc=last_probe, mechanical=mech)
        dec_rows.append(row)

        gmap = dict((g.gid, g) for g in groups)
        for c in cands:
            g = gmap.get(c.gid)
            cr = {"ric": ric, "cand_idx": c.idx, "raw_redacted": redact(c.raw), "clean_url": redact(c.url),
                  "cand_flags": ",".join(c.flags), "clean_note": "; ".join(c.notes),
                  "group": "g%d" % c.gid if c.gid else "",
                  "role": c.role if not (g and g.dropped) else "dropped:" + g.dropped,
                  "group_flags": ",".join(sorted(f for f in g.flags if f in GROUP_FLAGS)) if g else "",
                  "path_token": g.token if g else ""}
            if g is not None and c.role == "rep" and g.probe is not None:
                p = g.probe
                cr.update(probe_status=p["status"], probe_http=p["http"], probe_url=redact(p["url"]),
                          final_url=redact(p["final_url"]), content_type=p["ctype"], bytes=p["bytes"],
                          title=p["title"], hits=",".join(p["hits"]), hit_zip="yes" if p["hit_zip"] else "",
                          old_hits=",".join(p["old_hits"]), other_ric_files=",".join(p["other_rics"]),
                          probe_flags=",".join(p["flags"]), probe_utc=p["probe_utc"],
                          body_file=p["body_file"], body_sha256=p["sha256"], attempts=p["attempts"])
            cand_rows.append(cr)
            for f in c.flags:
                count("candidate", f, ric)
        for g in groups:
            for f in sorted(g.flags & set(GROUP_FLAGS)):
                count("group", f, ric)
            if "urldefense" in g.flags and "path_other_ric" in g.flags:
                count("group", "urldefense&path_other_ric", ric)
            if g.probe:
                for f in g.probe["flags"]:
                    count("probe", f, ric)

        if probed:
            print("  %-5s %s -> %s" % (ric, "  ".join(
                "g%d:%s%s" % (g.gid, g.probe["status"], "+hit" if g.probe["hits"] else "")
                for g in remaining), basis), flush=True)

        if has_ovr:
            continue
        if basis.startswith("AUTO"):
            auto_rows.append({"ric": ric, "url": pick_url})
        elif basis == "RETRY_PROBE":
            retry.append({"ric": ric, "status": "; ".join(
                "g%d %s" % (g.gid, g.probe["attempts"]) for g in remaining if g.probe)})
        elif basis.startswith("MANUAL"):
            manual.append({"ric": ric, "firm": firm, "rtype": rtypes.get(ric, ""), "decision": basis,
                           "before": before, "mech": mech, "page": page,
                           "cands": [(redact(g.probe["url"] if (g.probe and g.probe["url"]) else g.rep),
                                      group_info(g)) for g in remaining]
                           or [(redact(c.raw), "invalid: not an http(s) URL after cleanup")
                               for c in cands if c.role == "invalid"]})

    manual.sort(key=lambda m: (MANUAL_ORDER.index(m["decision"]), m["before"] == "yes", m["ric"]))
    out = args.out_dir
    write_csv(os.path.join(out, "decisions.csv"),
              ["ric", "firm", "rtype", "decision", "basis_decision", "pick_url", "pick_group", "evidence",
               "override_check", "existing_override", "n_registered", "n_groups", "n_remaining", "rules",
               "mechanical", "probe_before_deadline", "last_probe_utc", "detail_page"], dec_rows)
    write_csv(os.path.join(out, "candidates.csv"),
              ["ric", "cand_idx", "raw_redacted", "clean_url", "cand_flags", "clean_note", "group", "role",
               "group_flags", "path_token", "probe_status", "probe_http", "probe_url", "final_url",
               "content_type", "bytes", "title", "hits", "hit_zip", "old_hits", "other_ric_files",
               "probe_flags", "probe_utc", "body_file", "body_sha256", "attempts"], cand_rows)
    write_csv(os.path.join(out, "overrides_auto.csv"), ["ric", "url"], auto_rows)

    width = max([len(m["cands"]) for m in manual] + [1])
    mfields = ["ric", "firm", "rtype", "question", "probe_before_deadline", "n_remaining",
               "mechanical", "detail_page"]
    for k in range(1, width + 1):
        mfields += ["c%d_url" % k, "c%d_info" % k]
    mfields += ["pick", "note"]
    mrows = []
    for m in manual:
        r = {"ric": m["ric"], "firm": m["firm"], "rtype": m["rtype"], "question": m["decision"],
             "probe_before_deadline": m["before"], "n_remaining": len(m["cands"]),
             "mechanical": m["mech"], "detail_page": m["page"], "pick": "", "note": ""}
        for k, (u, info) in enumerate(m["cands"], 1):
            r["c%d_url" % k], r["c%d_info" % k] = u, info
        mrows.append(r)
    write_csv(os.path.join(out, "manual_check.csv"), mfields, mrows)
    write_manual_md(os.path.join(out, "manual_check.md"), args, started, manual, retry, unavailable)

    prow = []
    for (level, flag), (n, rics) in patho.items():
        prow.append({"category": CATEGORY.get(flag, "-"), "flag": flag, "level": level,
                     "n_items": n, "n_rics": len(rics), "rics": ";".join(sorted(rics))})
    prow.sort(key=lambda r: (r["category"] == "-", r["category"], r["level"], r["flag"]))
    write_csv(os.path.join(out, "pathology_counts.csv"),
              ["category", "flag", "level", "n_items", "n_rics", "rics"], prow)

    pending = [r for r in dec_rows if r["decision"] != "HAS_OVERRIDE"]
    pend_counts = collections.Counter(r["decision"] for r in pending)
    has_counts = collections.Counter(r["basis_decision"] for r in dec_rows if r["decision"] == "HAS_OVERRIDE")
    checks = collections.Counter(r.get("override_check", "") for r in dec_rows if r.get("override_check"))
    n_auto = sum(v for k, v in pend_counts.items() if k.startswith("AUTO"))
    n_manual = sum(v for k, v in pend_counts.items() if k.startswith("MANUAL"))
    try:
        curl_v = subprocess.run(["curl", "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    except (OSError, IndexError):
        curl_v = ""
    report = {
        "tool": TOOL, "argv": sys.argv, "python": sys.version.split()[0], "curl": curl_v,
        "started_utc": started, "finished_utc": utc_now(), "month": args.month,
        "deadline_utc": args.deadline_utc, "probe_scope": args.probe_scope, "sleep": args.sleep,
        "retries": args.retries, "timeout": args.timeout, "max_bytes": args.max_bytes,
        "registry_rics": len(reg_by), "registry_duplicate_rows": dup_rows,
        "universe_rics": len(universe), "universe_not_in_registry": sorted(universe - set(reg_by)),
        "n_candidates_mismatch": mismatches,
        "overrides": {"rows": ovr["rows"], "unique_rics": ovr["unique"],
                      "exact_duplicate_rows": ovr["exact_duplicates"],
                      "conflicting_duplicates": [[a, redact(b), redact(c)] for a, b, c in ovr["conflicts"]],
                      "rics_not_in_registry_or_universe": sorted(set(ovr_order) - all_rics),
                      "dirty_urls": dirty},
        "processed_rics": len(targets), "pending_rics": len(pending),
        "pending_decisions": dict(pend_counts), "has_override_basis": dict(has_counts),
        "override_check": dict(checks), "probe_requests": prober.requests,
    }
    with open(os.path.join(out, "run.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)

    print("\nregistry: %d RICs (duplicate RIC rows %d; n_candidates mismatches %d)"
          % (len(reg_by), dup_rows, len(mismatches)))
    print("overrides: %d rows, %d unique RICs, exact duplicate rows %d, conflicting duplicates %d (later row used)"
          % (ovr["rows"], ovr["unique"], ovr["exact_duplicates"], len(ovr["conflicts"])))
    for d in dirty:
        print("  override URL changed by cleaning: %s %s -> %s [%s]" % (d["ric"], d["url"], d["cleaned"], d["flags"]))
    print("processed RICs: %d   pending (no override): %d   probe requests: %d"
          % (len(targets), len(pending), prober.requests))
    for k in sorted(pend_counts):
        print("  pending %-26s %d" % (k, pend_counts[k]))
    if checks:
        print("existing overrides vs rules: " + ", ".join("%s=%d" % kv for kv in sorted(checks.items())))
    print("outputs: %s" % out)
    print('\nr605log "adjudicate %s (%s): pending=%d auto=%d manual=%d retry=%d unavailable=%d '
          'probe_requests=%d; out=%s"' % (args.month, started, len(pending), n_auto, n_manual,
                                          pend_counts.get("RETRY_PROBE", 0), len(unavailable),
                                          prober.requests, os.path.basename(os.path.normpath(out))))
    return 0


def write_manual_md(path, args, started, manual, retry, unavailable):
    L = ["# 人工核对表 · Rule 605 %s" % args.month, "",
         "- 生成：%s；run 目录：`%s`" % (started, args.out_dir),
         "- 截止参照：%s；probe 早于该时刻的行标 [截止前]" % args.deadline_utc,
         "- 填写：`manual_check.csv` 的 `pick` 列填候选序号、`NONE` 或完整 URL；留空表示暂不判定。填完运行 `merge`。",
         "", "## A. 需人工判定：%d" % len(manual)]
    for m in manual:
        tag = " [截止前]" if m["before"] == "yes" else ""
        head = " · ".join(x for x in (m["ric"], m["firm"] or "-", m["rtype"]) if x)
        L += ["", "### %s%s" % (head, tag), QUESTION_ZH.get(m["decision"], m["decision"])]
        for k, (u, info) in enumerate(m["cands"], 1):
            L.append("%d. `%s` — %s" % (k, u, info))
        L.append("机械处理：%s；详情页：`%s`" % (m["mech"], m["page"] or "-"))
    L += ["", "## B. 需重跑 probe：%d" % len(retry)]
    if retry:
        L += ["", "| RIC | 各候选状态 |", "|---|---|"]
        for r in retry:
            L.append("| %s | %s |" % (r["ric"], r["status"].replace("|", "/")))
    L += ["", "## C. 详情页不可用或未收录：%d" % len(unavailable)]
    for u in unavailable:
        L.append("- %s（%s）" % (u["ric"], u["decision"]))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


# ---------------------------------------------------------------- merge

def cmd_merge(args):
    if os.path.abspath(args.out) == os.path.abspath(args.overrides):
        return fail("--out must differ from --overrides")
    if os.path.exists(args.out) and not args.force:
        return fail("output exists: %s (pass --force to replace it)" % args.out)
    eff, order, info = load_overrides(args.overrides)
    src = dict((r, "existing") for r in order)

    dirty, changes = [], []
    for ric in order:
        cu, fl = dirty_flags(eff[ric])
        if fl:
            dirty.append((ric, eff[ric], cu, fl))
    for ric, old, cu, fl in dirty:
        if not args.clean_existing:
            print("WARN existing override would change under cleaning: %s %s -> %s [%s]"
                  % (ric, redact(old), cu, ",".join(fl)))
            continue
        if "unwrap_failed" in fl:
            print("WARN not cleaned (unwrap failed): %s" % ric)
            continue
        try:
            new = build(*canon(cu))
        except ValueError:
            print("WARN not cleaned (not an http(s) URL after cleaning): %s" % ric)
            continue
        eff[ric] = new
        changes.append({"ric": ric, "old_url": redact(old), "new_url": new, "reason": ",".join(fl)})

    conflicts, bad = [], []
    n_auto = 0
    if args.auto:
        _, rows = read_rows(args.auto)
        for r in rows:
            ric, url = r.get("ric", "").strip().upper(), r.get("url", "").strip()
            if not ric or not url:
                continue
            if ric in eff:
                if eff[ric] != url:
                    conflicts.append((ric, src.get(ric, "?"), "auto", eff[ric], url))
                continue
            eff[ric], src[ric] = url, "auto"
            order.append(ric)
            n_auto += 1

    none_rows, blank, n_manual = [], 0, 0
    for mpath in args.manual:
        _, rows = read_rows(mpath)
        for r in rows:
            ric, pick = r.get("ric", "").strip().upper(), r.get("pick", "").strip()
            if not ric:
                continue
            if not pick:
                blank += 1
                continue
            if pick.upper() == "NONE":
                if ric in eff:
                    conflicts.append((ric, src.get(ric, "?"), "manual NONE", eff[ric], "NONE"))
                elif ric not in [n["ric"] for n in none_rows]:
                    none_rows.append({"ric": ric, "question": r.get("question", ""), "note": r.get("note", "")})
                continue
            m = re.fullmatch(r"([0-9]+)(?:\.0)?", pick)
            if m:
                url = r.get("c%d_url" % int(m.group(1)), "").strip()
                if not url:
                    bad.append((ric, pick, "no candidate with this number"))
                    continue
                if "<email>" in url or not re.match(r"https?://", url, re.I):
                    bad.append((ric, pick, "candidate is not a usable http(s) URL"))
                    continue
            elif re.match(r"https?://", pick, re.I):
                try:
                    url = build(*canon(clean_url(pick)[0]))
                except ValueError:
                    bad.append((ric, pick, "not an http(s) URL"))
                    continue
            else:
                bad.append((ric, pick, "pick must be a candidate number, NONE or a URL"))
                continue
            if ric in [n["ric"] for n in none_rows]:
                conflicts.append((ric, "manual NONE", "manual", "NONE", url))
                continue
            if ric in eff:
                if eff[ric] != url:
                    conflicts.append((ric, src.get(ric, "?"), "manual", eff[ric], url))
                continue
            eff[ric], src[ric] = url, "manual"
            order.append(ric)
            n_manual += 1

    if conflicts or bad:
        for c in conflicts:
            print("CONFLICT %s: %s has %s, %s has %s" % (c[0], c[1], redact(c[3]), c[2], redact(c[4])))
        for b in bad:
            print("BAD PICK %s: %r (%s)" % b)
        print("nothing written", file=sys.stderr)
        return 2

    if len(order) != len(set(order)):
        return fail("internal error: duplicate RIC in output")
    write_csv(args.out, ["ric", "url"], [{"ric": r, "url": eff[r]} for r in order])
    stem = os.path.splitext(args.out)[0]
    if none_rows:
        write_csv(stem + "_none.csv", ["ric", "question", "note"], none_rows)
    if changes:
        write_csv(stem + "_changes.csv", ["ric", "old_url", "new_url", "reason"], changes)

    print("existing: %d rows -> %d RICs (conflicting duplicates resolved by later row: %d)"
          % (info["rows"], info["unique"], len(info["conflicts"])))
    print("cleaned existing URLs: %d   still dirty (not cleaned): %d"
          % (len(changes), len(dirty) - len(changes)))
    print("added auto: %d   added manual: %d   NONE: %d   blank picks: %d" % (n_auto, n_manual, len(none_rows), blank))
    print("output: %s (%d RICs)" % (args.out, len(order)))
    missing = []
    if args.registered:
        fields, rows = read_rows(args.registered)
        c = pick_col(fields, ("ric",))
        regs = set(r[c].strip().upper() for r in rows if c and r[c].strip())
        missing = sorted(regs - set(order) - set(n["ric"] for n in none_rows))
        print("registry RICs without an override row (NONE excluded): %d%s"
              % (len(missing), (" -> " + ", ".join(missing[:25])) if missing else ""))
    print('\nr605log "overrides merge -> %s: rics=%d existing=%d auto=%d manual=%d none=%d cleaned=%d '
          'still_missing=%s"' % (os.path.basename(args.out), len(order), info["unique"], n_auto, n_manual,
                                 len(none_rows), len(changes), len(missing) if args.registered else "n/a"))
    return 0


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="Choose one registered Rule 605 report location per RIC.")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="mechanical rules, probe, auto overrides, manual checklist")
    r.add_argument("--registered", required=True, help="registered_urls_universe.csv")
    r.add_argument("--overrides", default=None, help="existing overrides (ric,url)")
    r.add_argument("--universe", default=None, help="firms_universe.csv (optional; firm names and type)")
    r.add_argument("--month", required=True, help="YYYYMM")
    r.add_argument("--out-dir", required=True)
    r.add_argument("--probe-scope", choices=("pending", "multi", "none"), default="pending",
                   help="pending: RICs without an override; multi: every RIC with 2+ groups left")
    r.add_argument("--sleep", type=float, default=2.0, help="seconds between requests")
    r.add_argument("--retries", type=int, default=2)
    r.add_argument("--timeout", type=int, default=20, help="curl --max-time per request")
    r.add_argument("--max-bytes", type=int, default=20000000, help="curl --max-filesize")
    r.add_argument("--deadline-utc", default=DEFAULT_DEADLINE)
    r.add_argument("--only", default="", help="comma-separated RICs to process")
    r.add_argument("--pages-dir", default="detail", help="where the FINRA detail pages live (shown in outputs)")
    r.add_argument("--force", action="store_true", help="allow a non-empty --out-dir")
    m = sub.add_parser("merge", help="existing + auto + manual picks -> one overrides file")
    m.add_argument("--overrides", required=True)
    m.add_argument("--auto", default=None)
    m.add_argument("--manual", action="append", default=[],
                   help="filled manual_check.csv; may be given more than once")
    m.add_argument("--registered", default=None, help="report registry RICs still without a row")
    m.add_argument("--out", required=True)
    m.add_argument("--clean-existing", action="store_true",
                   help="replace existing override URLs that change under cleanup/unwrap")
    m.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "merge":
        return cmd_merge(args)
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
