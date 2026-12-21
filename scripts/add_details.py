#!/usr/bin/env python3
"""Save the key facts and download links of each notice to details/<id>.json.

Runs after fetch_notices.py. Polite: obeys robots.txt, one request at a time,
stops on 403/429. Stdlib only.
"""
import json, re, sys, time, urllib.error, urllib.request, urllib.robotparser
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "notices.json"
OUT = ROOT / "details"
UA = "Mozilla/5.0 (compatible; GazettesApp/1.0; personal use)"
MAX_PER_RUN = 60
DELAY = 1.5
SKIP_ROW = re.compile(r"facebook|whatsapp|telegram|youtube|follow|join our", re.I)
SKIP_HOST = re.compile(r"(facebook\.com|whatsapp\.com|wa\.me|t\.me|youtube\.com|twitter\.com|x\.com|linkedin\.com)$", re.I)


def clean(s):
    return re.sub(r"\s+", " ", s).strip(" \u00b7|:")


class Article(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.rows, self.vacancies, self.links = [], [], []
        self.skip = 0
        self.heading = ""
        self.h = self.li = self.cell = self.row = self.a = None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self.h = []
        elif tag == "tr":
            self.row = {"cells": [], "links": []}
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag == "li":
            self.li = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")
        elif tag == "a":
            href = dict(attrs).get("href")
            if href and not href.startswith(("#", "javascript:")):
                self.a = {"url": urljoin(self.base, href), "t": []}

    def handle_data(self, data):
        if self.skip:
            return
        for buf in (self.h, self.cell, self.li, self.a["t"] if self.a else None):
            if buf is not None:
                buf.append(data)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif re.fullmatch(r"h[1-6]", tag) and self.h is not None:
            self.heading, self.h = clean("".join(self.h)), None
        elif tag == "a" and self.a:
            link = {"text": clean("".join(self.a["t"])) or "Link", "url": self.a["url"]}
            self.a = None
            u = urlparse(link["url"])
            if u.scheme not in ("http", "https") or SKIP_HOST.search(u.hostname or ""):
                return
            (self.row["links"] if self.row is not None else self.links).append(link)
        elif tag in ("td", "th") and self.cell is not None:
            self.row["cells"].append(clean("".join(self.cell)))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            c, links = self.row["cells"], self.row["links"]
            self.row = None
            if len(c) >= 2 and c[0] and not SKIP_ROW.search(c[0]):
                self.rows.append({"label": c[0], "text": "" if links else clean(" ".join(c[1:])), "links": links})
        elif tag == "li" and self.li is not None:
            text, self.li = clean("".join(self.li)), None
            if text and re.search(r"vacanc", self.heading, re.I) and not re.search(r"detail", self.heading, re.I):
                self.vacancies.append(text)


def parse(page, url):
    m = re.search(r"<article\b.*?</article>", page, re.S | re.I)
    p = Article(url)
    p.feed(m.group(0) if m else page)
    seen = {l["url"] for r in p.rows for l in r["links"]}
    extra = []
    for l in p.links:  # download / apply links that are not inside the table
        if l["url"] not in seen and re.search(r"\.pdf(\?|$)|drive\.google\.com|download|apply", l["url"] + " " + l["text"], re.I):
            extra.append(l)
            seen.add(l["url"])
    return {"vacancies": p.vacancies[:80], "rows": p.rows[:25], "links": extra[:20]}


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")


def main():
    notices = json.loads(FILE.read_text("utf-8")).get("notices", [])
    rp = urllib.robotparser.RobotFileParser()
    try:
        rp.parse(fetch("https://www.gazette.lk/robots.txt").splitlines())
    except Exception as e:
        print("details: cannot read robots.txt, skipping:", e)
        return
    OUT.mkdir(exist_ok=True)
    checked = saved = empty = 0
    for n in notices:
        nid, url = str(n.get("id", "")), n.get("url", "")
        if checked >= MAX_PER_RUN or not re.fullmatch(r"[0-9a-f]+", nid) or not url.startswith("https://www.gazette.lk/"):
            continue
        path = OUT / f"{nid}.json"
        if path.exists() and json.loads(path.read_text("utf-8")).get("modified") == n.get("modified"):
            continue
        if not rp.can_fetch(UA, url):
            continue
        checked += 1
        try:
            d = parse(fetch(url), url)
        except urllib.error.HTTPError as e:
            print("details: HTTP", e.code, url)
            if e.code in (403, 429):
                break
            continue
        except Exception as e:
            print("details: failed:", e)
            continue
        if not (d["vacancies"] or d["rows"] or d["links"]):
            empty += 1
            print("details: nothing found <-", url)
        d["modified"] = n.get("modified")
        path.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")
        saved += 1
        time.sleep(DELAY)
    keep = {f"{n.get('id')}.json" for n in notices}
    for old in OUT.glob("*.json"):
        if old.name not in keep:
            old.unlink()
    print(f"details: checked={checked} saved={saved} empty={empty}")


if __name__ == "__main__":
    main()
