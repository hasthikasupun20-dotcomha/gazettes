#!/usr/bin/env python3
"""Gazettes: refresh notices.json from gazette.lk (stdlib only, respects robots.txt)."""
import hashlib, html, json, re, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.robotparser import RobotFileParser

BASE = "https://www.gazette.lk"
UA = "GazettesBot/1.0 (personal job-alert app; hourly, polite)"
OUT = Path(__file__).resolve().parent.parent / "notices.json"
MAX_KEEP = 300
SLUG_CAT = {"government-jobs": "g", "private-jobs": "p", "courses": "c"}
PAGES = {"/government-jobs": "g", "/private-jobs": "p", "/courses": "c"}
LINK = re.compile(r'<h[1-4][^>]*>\s*<a[^>]+href="(https://www\.gazette\.lk/\d{4}/\d{2}/[^"]+\.html)"[^>]*>(.*?)</a>', re.S)


def get(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 410, 429):
                raise  # never push through access restrictions
            last = e
        except Exception as e:
            last = e
        time.sleep(2 ** (i + 1))
    raise last


def load_robots():
    rp = RobotFileParser()
    try:
        rp.parse(get(BASE + "/robots.txt").splitlines())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            rp.parse([])
        else:
            sys.exit(f"robots.txt returned HTTP {e.code}; not fetching anything")
    return rp


def split_title(raw, cat):
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", raw))).strip()
    m = re.match(r"^(.*)\s[–—-]\s(.+)$", t)
    if not m:
        return t, None
    head, org = m.group(1).strip(), m.group(2).strip()
    is_vacancy = bool(re.search(r"Vacanc", org, re.I))
    org = re.sub(r"\s*Vacancies\s*\d{4}$", "", org, flags=re.I).strip()
    if not is_vacancy and re.search(r"Admission|Application|Online|Gazette|Exam|Result|Open", org, re.I):
        return t, None  # suffix is not an organization name; keep full title
    return head, (org or None)


def via_rest(rp):
    cu = BASE + "/wp-json/wp/v2/categories?per_page=100&_fields=id,slug,parent"
    pu = BASE + "/wp-json/wp/v2/posts?per_page=50&_fields=id,link,title,date,modified,categories"
    if not (rp.can_fetch(UA, cu) and rp.can_fetch(UA, pu)):
        raise PermissionError("robots.txt disallows wp-json")
    cats = {c["id"]: c for c in json.loads(get(cu))}

    def top(cid):
        seen = set()
        while cid and cid in cats and cid not in seen:
            seen.add(cid)
            if cats[cid]["slug"] in SLUG_CAT:
                return SLUG_CAT[cats[cid]["slug"]]
            cid = cats[cid].get("parent")
        return None

    items = []
    for p in json.loads(get(pu)):
        cat = next((c for c in map(top, p.get("categories", [])) if c), "u")
        items.append({"url": p["link"], "title": p["title"]["rendered"], "cat": cat,
                      "date": (p.get("date") or "")[:10] or None, "modified": p.get("modified")})
    return items


def via_html(rp):
    found = {}
    for path, cat in PAGES.items():
        url = BASE + path
        if not rp.can_fetch(UA, url):
            continue
        for href, title in LINK.findall(get(url)):
            found.setdefault(href, {"url": href, "title": title, "cat": cat, "date": None, "modified": None})
        time.sleep(2)
    return list(found.values())


def article_date(rp, url):
    if not rp.can_fetch(UA, url):
        return None
    try:
        m = re.search(r'published_time["\']?\s+content=["\'](\d{4}-\d{2}-\d{2})', get(url))
        return m.group(1) if m else None
    except Exception:
        return None


def main():
    rp = load_robots()
    try:
        items, src = via_rest(rp), "wp-json"
    except Exception as e:
        print("wp-json not usable:", e)
        items, src = via_html(rp), "html"
    if not items:
        sys.exit("No notices found; keeping existing notices.json")

    old = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {"notices": []}
    by = {n["url"]: n for n in old["notices"]}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    new = upd = lookups = 0
    for it in items:
        cur, mod = by.get(it["url"]), it.get("modified")
        if cur is None:
            date = it["date"]
            if not date and lookups < 40:
                lookups += 1
                date = article_date(rp, it["url"])
                time.sleep(2)
            title, org = split_title(it["title"], it["cat"])
            by[it["url"]] = {"id": hashlib.sha1(it["url"].encode()).hexdigest()[:12], "cat": it["cat"],
                             "title": title, "org": org, "date": date or now[:10], "closing": None,
                             "url": it["url"], "firstSeen": now, "modified": mod}
            new += 1
        else:
            if cur.get("modified") and mod and mod != cur["modified"]:
                cur["updatedAt"] = now
                upd += 1
            if mod:
                cur["modified"] = mod
    rows = sorted(by.values(), key=lambda n: (n.get("date") or "", n.get("firstSeen") or ""), reverse=True)[:MAX_KEEP]
    OUT.write_text(json.dumps({"updated": now, "source": src, "notices": rows}, ensure_ascii=False, indent=1), "utf-8")
    print(f"source={src} new={new} updated={upd} total={len(rows)}")


if __name__ == "__main__":
    main()
