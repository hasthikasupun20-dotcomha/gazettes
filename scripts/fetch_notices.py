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
# Exam results and time tables are news, not jobs, even when Gazette.lk files them under a job category.
EXAM_RX = re.compile(r"(\bexam(ination)?s?\b|\b[ao]/l\b|\bscholarship exam).*\b(results?|time ?table)\b", re.I)


def is_exam_news(title, url):
    slug = url.rsplit("/", 1)[-1].lower()
    return bool(EXAM_RX.search(title or "")) and "vacanc" not in slug and not re.search(r"\bcourses?\b", title, re.I)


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


GOV_RX = re.compile(r"\b(Ministry|Department|Commission|Authority|Board|Council|University|Universit\w*|Central Bank|Provincial|Municipal|Pradeshiya|Sabha|Police|Army|Navy|Air Force|Tribunal|Institute|Corporation|Foundation|Secretariat|Bureau|Court|College|CEYPETCO|Peoples Bank|People\'s Bank|Bank of Ceylon|National Savings Bank|Regional Development Bank|Sanasa|UCSC|KDU)\b", re.I)
PRV_RX = re.compile(r"\b(PLC|Pvt|Private|Ltd|Limited|Holdings|Hospitals?|Group|Insurance|Finance|Leasing|Capital|Seylan|Hayleys|Dialog|Cargills|Commercial Bank|Sampath|HNB|NDB|DFCC|Union Bank|Bank|Amana|Softlogic|Brandix)\b", re.I)
COURSE_RX = re.compile(r"admission|course|diploma|degree|scholarship|intake|bachelor|postgraduate|\bm\.?sc\b|\bmba\b|training|certificate|\bnvq\b|entrance", re.I)


def guess_cat(title, org, url, job=False):
    """Last-resort category guess; the real category (wp-json / listing page) always overrides it."""
    if job or "vacanc" in url.rsplit("/", 1)[-1].lower():
        if GOV_RX.search(org or ""):
            return "g"
        if PRV_RX.search((org or "") + " " + (title or "")):
            return "p"
        return "g"
    if COURSE_RX.search(title or ""):
        return "c"
    return None


def job_hint(it):
    """True when any category slug of the post looks like a vacancy/job category."""
    return any(re.search(r"vacanc|job", s) for s in it.get("slugs", []))


def all_categories(cu):
    """Fetch every category page (100 per page); the old code only read page 1."""
    cats = {}
    for page in range(1, 11):
        try:
            batch = json.loads(get(f"{cu}&page={page}"))
        except Exception:
            break
        for c in batch:
            cats[c["id"]] = c
        if len(batch) < 100:
            break
    return cats


def via_rest(rp):
    cu = BASE + "/wp-json/wp/v2/categories?per_page=100&_fields=id,slug,parent"
    pu = BASE + "/wp-json/wp/v2/posts?per_page=100&_fields=id,link,title,date,modified,categories"
    if not (rp.can_fetch(UA, cu) and rp.can_fetch(UA, pu)):
        raise PermissionError("robots.txt disallows wp-json")
    cats = all_categories(cu)

    def top(cid):
        seen = set()
        while cid and cid in cats and cid not in seen:
            seen.add(cid)
            if cats[cid]["slug"] in SLUG_CAT:
                return SLUG_CAT[cats[cid]["slug"]]
            cid = cats[cid].get("parent")
        return None

    items = []
    unmapped = set()
    for p in json.loads(get(pu)):
        cat = next((c for c in map(top, p.get("categories", [])) if c), None)
        if cat is None:
            unmapped.update(cats[i]["slug"] for i in p.get("categories", []) if i in cats)
        slugs = [cats[i]["slug"] for i in p.get("categories", []) if i in cats]
        items.append({"slugs": slugs, "url": p["link"], "title": p["title"]["rendered"], "cat": cat,
                      "date": (p.get("date") or "")[:10] or None, "modified": p.get("modified")})
    if unmapped:
        print("category slugs not under g/p/c:", sorted(unmapped))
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

    html_cat = {}
    if src == "wp-json":
        try:
            html_cat = {i["url"]: i["cat"] for i in via_html(rp)}
        except Exception as e:
            print("listing pages not usable:", e)
    old = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {"notices": []}
    by = {n["url"]: n for n in old["notices"]}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    new = upd = lookups = fixed = 0
    for it in items:
        cur, mod = by.get(it["url"]), it.get("modified")
        real = it["cat"] or html_cat.get(it["url"])  # trusted category, or None
        if cur is None:
            date = it["date"]
            if not date and lookups < 40:
                lookups += 1
                date = article_date(rp, it["url"])
                time.sleep(2)
            title, org = split_title(it["title"], real or "u")
            cat = real or guess_cat(title, org, it["url"], job_hint(it)) or "u"
            by[it["url"]] = {"id": hashlib.sha1(it["url"].encode()).hexdigest()[:12], "cat": cat,
                             "title": title, "org": org, "date": date or now[:10], "closing": None,
                             "url": it["url"], "firstSeen": now, "modified": mod}
            new += 1
        else:
            want = real or (guess_cat(cur.get("title"), cur.get("org"), cur["url"], job_hint(it)) if cur.get("cat") == "u" else None)
            if want and want != cur.get("cat"):
                cur["cat"] = want
                fixed += 1
            if cur.get("modified") and mod and mod != cur["modified"]:
                cur["updatedAt"] = now
                upd += 1
            if mod:
                cur["modified"] = mod
    for cur in by.values():  # older notices that are no longer in the latest posts
        if cur.get("cat") == "u":
            want = guess_cat(cur.get("title"), cur.get("org"), cur.get("url", ""))
            if want:
                cur["cat"] = want
                fixed += 1
    for cur in by.values():
        if is_exam_news(cur.get("title"), cur.get("url", "")):
            cur["cat"] = "u"
    rows = sorted(by.values(), key=lambda n: (n.get("date") or "", n.get("firstSeen") or ""), reverse=True)[:MAX_KEEP]
    OUT.write_text(json.dumps({"updated": now, "source": src, "notices": rows}, ensure_ascii=False, indent=1), "utf-8")
    print(f"source={src} new={new} updated={upd} recategorised={fixed} total={len(rows)} uncategorised={sum(1 for r in rows if r['cat'] == 'u')}")


if __name__ == "__main__":
    main()
