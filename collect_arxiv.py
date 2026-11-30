"""Fetch official arXiv announcement listings; fail closed on stale/incomplete data."""
import datetime as dt
import hashlib
import json
import re
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse
from bs4 import BeautifulSoup

CATEGORIES = ("astro-ph", "astro-ph.CO", "astro-ph.GA", "astro-ph.SR", "astro-ph.HE", "astro-ph.EP", "astro-ph.IM")
NEIGHBORS = ("gr-qc", "hep-ph", "physics.data-an")
ROOT = Path("ingest")
NOW = dt.datetime.now(dt.timezone.utc)
ID = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$")
DATE = re.compile(r"Showing new listings for\s+([A-Za-z]+,\s+\d{1,2}\s+[A-Za-z]+\s+\d{4})", re.I)

def clean(node, prefix=""):
    if node is None:
        return ""
    value = " ".join(node.stripped_strings)
    return value.removeprefix(prefix).strip()

def fetch(category):
    url = f"https://arxiv.org/list/{category}/new?skip=0&show=2000"
    req = urllib.request.Request(url, headers={"User-Agent":"astro-ph-digest/0.2 (academic literature digest)", "Cache-Control":"no-cache"})
    with urllib.request.urlopen(req, timeout=45) as r:
        if urlparse(r.geturl()).hostname != "arxiv.org":
            raise ValueError("Non-official redirect")
        raw = r.read()
        http_date = r.headers.get("Date")
        if r.status != 200:
            raise ValueError(f"HTTP {r.status}")
    soup = BeautifulSoup(raw, "html.parser")
    match = DATE.search(soup.get_text(" ", strip=True))
    if not match:
        raise ValueError(f"{category}: no verified announcement date")
    date = dt.datetime.strptime(match[1], "%A, %d %B %Y").date()
    if not -1 <= (NOW.date()-date).days <= 7:
        raise ValueError(f"{category}: stale or future listing {date}")
    rows = []
    blocks = []
    for header in soup.find_all("h3"):
        heading = clean(header)
        lower = heading.lower()
        if "new submissions" in lower:
            kind = "new"
        elif "cross" in lower and "list" in lower:
            kind = "cross-list"
        elif "replacement" in lower:
            kind = "replacement"
        else:
            continue
        # arXiv uses e.g. 'New submissions (showing 25 of 25 entries)'.
        count = re.search(r"showing\s+([\d,]+)\s+of\s+([\d,]+)", heading, re.I)
        if not count:
            raise ValueError(f"{category}: unrecognized section count {heading}")
        shown, total = (int(x.replace(",", "")) for x in count.groups())
        if shown != total:
            raise ValueError(f"{category}: truncated listing {shown}/{total}")
        # The aggregate listing may split one submission section across
        # multiple lists (including category subheadings). Traverse the
        # entire section, stopping only at the next submission-type header.
        terms, descs = [], []
        pending = False
        for tag in header.next_elements:
            name = getattr(tag, "name", None)
            if name == "h3":
                label = clean(tag).lower()
                if ("new submissions" in label or
                    ("cross" in label and "list" in label) or
                    "replacement" in label):
                    break
            if name == "dt" and tag.select_one('a[href^="/abs/"]'):
                if pending:
                    raise ValueError(f"{category}: missing description for previous paper")
                terms.append(tag)
                pending = True
            elif name == "dd" and pending and tag.select_one(".list-title"):
                descs.append(tag)
                pending = False
        if pending:
            raise ValueError(f"{category}: missing final description")
        if len(terms) != total or len(descs) != total:
            raise ValueError(f"{category}: parsed {len(terms)} IDs/{len(descs)} descriptions, expected {total}")
        for term, desc in zip(terms, descs):
            a = term.select_one('a[href^="/abs/"]')
            if a is None:
                raise ValueError("Missing arXiv ID")
            pid = a["href"].removeprefix("/abs/")
            if not ID.fullmatch(pid):
                raise ValueError(f"Unexpected ID {pid}")
            title = clean(desc.select_one(".list-title"), "Title:")
            authors = [clean(a) for a in desc.select(".list-authors a")]
            subjects = clean(desc.select_one(".list-subjects"), "Subjects:")
            abstract = clean(desc.select_one("p.mathjax"))
            if not title or not authors or not subjects or not abstract:
                raise ValueError(f"{category}: incomplete official metadata for {pid}")
            rows.append({"id":pid,"title":title,"authors":authors,"subjects":subjects,
                         "abstract":abstract,"kind":kind,"listing":category,
                         "source":f"https://arxiv.org/abs/{pid}"})
        blocks.append({"kind":kind,"count":total})
    if not blocks:
        raise ValueError(f"{category}: no count-verified sections")
    return date.isoformat(), rows, {"category":category,"url":url,"http_date":http_date,
              "sha256":hashlib.sha256(raw).hexdigest(),"sections":blocks,"count":len(rows)}

def main():
    groups, dates, optional_errors = {}, {}, {}
    for i, cat in enumerate(CATEGORIES + NEIGHBORS):
        if i:
            time.sleep(3)
        try:
            date, rows, info = fetch(cat)
            dates[cat] = date
            groups[cat] = (rows, info)
        except Exception as exc:
            if cat in CATEGORIES:
                raise
            optional_errors[cat] = str(exc)
    day = dates["astro-ph"]
    if any(dates[c] != day for c in CATEGORIES):
        raise ValueError(f"Inconsistent official astrophysics dates: {dates}")
    # Preserve category membership and submission type; don't collapse versions.
    unique = {}
    for cat, (rows, info) in groups.items():
        if dates[cat] != day:
            optional_errors[cat] = f"Announcement date {dates[cat]} differs from {day}"
            continue
        for p in rows:
            k = p["id"]
            if k not in unique:
                unique[k] = {**p,"listings":[]}
            unique[k]["listings"].append({"category":cat,"kind":p["kind"]})
    if not unique:
        raise ValueError("No papers parsed; cannot establish completeness")
    dest = ROOT / day
    dest.mkdir(parents=True, exist_ok=True)
    papers = list(unique.values())
    paths = []
    for i in range(0,len(papers),20):
        p = dest / f"papers-{i//20+1:02d}.jsonl"
        p.write_text("".join(json.dumps(x,ensure_ascii=False)+"\n" for x in papers[i:i+20]),encoding="utf-8")
        paths.append(str(p))
    manifest = {"date":day,"retrieved_at_utc":NOW.isoformat(),"source_policy":"official arXiv only",
                "paper_count":len(papers),"files":paths,
                "listings":[info for cat,(_,info) in groups.items() if dates[cat]==day],
                "neighbor_limitations":optional_errors,"complete_astro_ph":True}
    (dest/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    (ROOT/"latest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    print(json.dumps(manifest,indent=2))

if __name__=="__main__":
    main()
