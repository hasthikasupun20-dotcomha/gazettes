#!/usr/bin/env python3
"""Fill in missing closing dates in notices.json by reading each gazette.lk article.

Runs after fetch_notices.py. Polite: obeys robots.txt, one request at a time,
stops on 403/429, and gives up on a notice after MAX_TRIES attempts.
"""
import json, re, sys, time, html, urllib.request, urllib.error, urllib.robotparser
from datetime import date, timedelta

FILE = "notices.json"
UA = "Mozilla/5.0 (compatible; GazettesApp/1.0; personal use)"
MAX_TRIES = 4        # attempts per notice before giving up
MAX_PER_RUN = 60     # articles fetched per run
RECENT_DAYS = 400    # only look at notices published in the last N days
DELAY = 1.5          # seconds between requests

MONTHS = {}
for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                       "august", "september", "october", "november", "december"], 1):
    MONTHS[m] = i
    MONTHS[m[:3]] = i
MONTHS["sept"] = 9

KEYS = re.compile(
    r"(closing\s*(?:date|day)|closes?\s+on|last\s*date|deadline|apply\s+(?:on\s+or\s+)?before|"
    r"on\s+or\s+before|applications?\s+(?:should\s+be\s+|must\s+be\s+)?(?:close|closing|received|reach))",
    re.I)

DATE_PATTERNS = [
    (re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"), lambda g: (int(g[0]), int(g[1]), int(g[2]))),
    (re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})"), lambda g: (int(g[2]), int(g[1]), int(g[0]))),
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+)?([A-Za-z]{3,9})\.?,?\s+(\d{4})"),
     lambda g: (int(g[2]), MONTHS.get(g[1].lower(), 0), int(g[0]))),
    (re.compile(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})"),
     lambda g: (int(g[2]), MONTHS.get(g[0].lower(), 0), int(g[1]))),
]


def first_date(text):
    """Earliest valid date in text, as a date object, or None."""
    best = None
    for rx, conv in DATE_PATTERNS:
        for m in rx.finditer(text):
            try:
                y, mo, d = conv(m.groups())
                dt = date(y, mo, d)
            except (ValueError, KeyError):
                continue
            if best is None or m.start() < best[0]:
                best = (m.start(), dt)
            break
    return best[1] if best else None


def page_text(page):
    m = re.search(r"<article.*?</article>", page, re.S | re.I)
    if m:
        page = m.group(0)
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    page = re.sub(r"<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(page))


def find_closing(text, pub):
    """First date that follows a closing-date keyword and falls in a sensible window."""
    for k in KEYS.finditer(text):
        d = first_date(text[k.end():k.end() + 90])
        if d and pub - timedelta(days=1) <= d <= pub + timedelta(days=400):
            return d
    return None


def main():
    try:
        data = json.load(open(FILE, encoding="utf-8"))
    except Exception as e:
        print("closing: cannot read notices.json:", e)
        return
    rp = urllib.robotparser.RobotFileParser("https://www.gazette.lk/robots.txt")
    try:
        req = urllib.request.Request(rp.url, headers={"User-Agent": UA})
        rp.parse(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace").splitlines())
    except Exception:
        rp = None
    today = date.today()
    checked = found = 0
    changed = False
    for n in data.get("notices", []):
        if n.get("closing") or n.get("ctry", 0) >= MAX_TRIES or not n.get("url"):
            continue
        try:
            pub = date.fromisoformat(n["date"])
        except Exception:
            continue
        if (today - pub).days > RECENT_DAYS or checked >= MAX_PER_RUN:
            continue
        if rp is not None and not rp.can_fetch(UA, n["url"]):
            continue
        checked += 1
        try:
            req = urllib.request.Request(n["url"], headers={"User-Agent": UA})
            page = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            print("closing: HTTP", e.code, "- stopping")
            if e.code in (403, 429):
                break
            n["ctry"] = n.get("ctry", 0) + 1
            changed = True
            continue
        except Exception as e:
            print("closing: fetch failed:", e)
            continue
        text = page_text(page)
        d = find_closing(text, pub)
        title = (n.get("title") or "")[:40]
        if d:
            n["closing"] = d.isoformat()
            found += 1
            print(f"closing: FOUND {d.isoformat()} <- {title}")
        else:
            n["ctry"] = n.get("ctry", 0) + 1
            m = re.search(r"clos|deadline|on or before|last date", text, re.I)
            snip = text[max(0, m.start() - 40):m.start() + 100] if m else "(no keyword on page)"
            print(f"closing: NOT FOUND <- {title} | {snip}")
        changed = True
        time.sleep(DELAY)
    if changed:
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"closing: checked={checked} found={found}")


if __name__ == "__main__":
    main()
