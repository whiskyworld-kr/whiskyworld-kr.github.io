#!/usr/bin/env python3
"""위스키월드(whiskyworld.kr) sitemap lastmod 자동 갱신 + IndexNow 전송.

  python3 scripts/ww_sitemap_seo.py lastmod
      sitemap.xml 의 각 <url> 마다 파일의 마지막 git 커밋 날짜(Y-M-D)로 <lastmod> 를 맞춘다.

  python3 scripts/ww_sitemap_seo.py indexnow --before <sha> --after <sha>
      두 커밋 사이에 바뀐 .html 파일을 sitemap URL 로 바꿔 IndexNow(네이버·빙·공용)로 보낸다.
"""
import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITEMAP = ROOT / "sitemap.xml"
SITE = "https://whiskyworld.kr"
HOST = "whiskyworld.kr"
INDEXNOW_KEY = "e31ae46b909ffba7a292860306c7d35a"
ENDPOINTS = [
    "https://api.indexnow.org/indexnow",
    "https://searchadvisor.naver.com/indexnow",
    "https://www.bing.com/indexnow",
]

URL_BLOCK_RE = re.compile(r"<url>.*?</url>", re.S)
LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
LASTMOD_RE = re.compile(r"<lastmod>[^<]*</lastmod>")


def url_to_path(url):
    path = urllib.parse.urlparse(url).path
    if path == "":
        path = "/"
    if path.endswith("/"):
        path += "index.html"
    return path.lstrip("/")


def path_to_url(repo_path):
    p = repo_path.replace("\\", "/")
    if not p.endswith(".html"):
        return None
    if p == "index.html":
        return SITE + "/"
    if p.endswith("/index.html"):
        return SITE + "/" + p[: -len("index.html")]
    return SITE + "/" + p


def git(*args):
    r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def last_commit_date(path):
    rc, out = git("log", "-1", "--format=%cs", "--", path)
    if rc == 0 and re.match(r"^\d{4}-\d{2}-\d{2}$", out):
        return out
    return ""


def cmd_lastmod(_args):
    xml = SITEMAP.read_text(encoding="utf-8")
    changed = []

    def fix(m):
        block = m.group(0)
        loc = LOC_RE.search(block)
        if not loc or not LASTMOD_RE.search(block):
            return block
        path = url_to_path(loc.group(1))
        if not (ROOT / path).exists():
            return block
        d = last_commit_date(path)
        if not d:
            return block
        new_block = LASTMOD_RE.sub("<lastmod>%s</lastmod>" % d, block, count=1)
        if new_block != block:
            changed.append((loc.group(1), d))
        return new_block

    new_xml = URL_BLOCK_RE.sub(fix, xml)
    if new_xml != xml:
        SITEMAP.write_text(new_xml, encoding="utf-8")
    print("lastmod updated:", len(changed))
    for u, d in changed[:20]:
        print(" ", d, u)
    return 0


def cmd_indexnow(args):
    before, after = args.before, args.after
    if not before or set(before) == {"0"}:
        print("skip: no previous commit (initial push)")
        return 0
    rc, out = git("diff", "--name-only", before, after)
    if rc != 0:
        print("skip: git diff failed", out[:200])
        return 0
    changed_files = [x.strip() for x in out.splitlines() if x.strip()]

    xml = SITEMAP.read_text(encoding="utf-8")
    locs = set(LOC_RE.findall(xml))

    urls = []
    for f in changed_files:
        u = path_to_url(f)
        if not u:
            continue
        if u in locs and u not in urls:
            urls.append(u)
    if not urls:
        print("no changed sitemap URLs")
        return 0

    payload = json.dumps(
        {"host": HOST, "key": INDEXNOW_KEY, "keyLocation": f"{SITE}/{INDEXNOW_KEY}.txt", "urlList": urls},
        ensure_ascii=False,
    ).encode("utf-8")

    ok = True
    for ep in ENDPOINTS:
        req = urllib.request.Request(
            ep,
            data=payload,
            headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "whiskyworld-indexnow/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                print(ep, resp.status, len(urls), "urls")
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            print(ep, "ERR", code, str(e)[:200])
            ok = False
    print("urls:", urls[:20])
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("lastmod")
    p2 = sub.add_parser("indexnow")
    p2.add_argument("--before", default="")
    p2.add_argument("--after", default="")
    args = ap.parse_args()
    if args.cmd == "lastmod":
        return cmd_lastmod(args)
    return cmd_indexnow(args)


if __name__ == "__main__":
    sys.exit(main())
