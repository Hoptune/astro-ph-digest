"""Fetch official arXiv announcement listings; fail closed on stale/incomplete data."""
import datetime as dt
import hashlib
import json
import re
import time
import urllib.request
import urllib.error
from functools import lru_cache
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

def request(url):
    if urlparse(url).hostname not in ("arxiv.org", "export.arxiv.org"):
        raise ValueError("Non-official source")
    for attempt in range(3):
        req = urllib.request.Request(url, headers={"User-Agent":"astro-ph-digest/0.3 (academic literature digest)", "Cache-Control":"no-cache"})
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                if urlparse(r.geturl()).hostname not in ("arxiv.org","export.arxiv.org"):
                    raise ValueError("Non-official redirect")
                return r.read(), r.headers.get("Date")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (408,429,500,502,503,504):
                raise
            if attempt == 2:
                raise
            delay = 5 * 2**attempt
            if isinstance(exc, urllib.error.HTTPError):
                value = exc.headers.get("Retry-After","")
                if value.isdigit():
                    delay = max(delay,int(value))
                if delay > 120:
                    raise RuntimeError("Official server requested a longer retry interval") from exc
            print(f"Retry official request in {delay}s: {url}: {exc}",flush=True)
            time.sleep(delay)

def fetch(category):
    url = f"https://arxiv.org/list/{category}/new?skip=0&show=2000"
    raw,http_date = request(url)
    errors=[]
    for parser in ("html.parser","lxml","html5lib"):
        try:
            result=parse_listing(category,url,raw,http_date,parser)
            print(f"{category}: validated {len(result[1])} entries using {parser}",flush=True)
            return result
        except (ValueError,AttributeError,TypeError) as exc:
            errors.append(f"{parser}: {exc}")
    raise ValueError(f"{category}: all parsers failed: {'; '.join(errors)}")

def parse_listing(category,url,raw,http_date,parser):
    soup = BeautifulSoup(raw, parser)
    match = DATE.search(soup.get_text(" ", strip=True))
    if not match:
        raise ValueError(f"{category}: no verified announcement date")
    date = dt.datetime.strptime(match[1], "%A, %d %B %Y").date()
    if not -1 <= (NOW.date()-date).days <= 7:
        raise ValueError(f"{category}: stale or future listing {date}")
    # Treat official section counts and the full identifier inventory as
    # independent checks. arXiv may wrap several lists in a single section,
    # nest headings, or use different heading levels.
    rows, blocks = [], []
    heading_re = re.compile(r"^(New\s+submissions|Cross(?:[- ](?:lists?|listed submissions|submissions))?|Replacement(?:s|\s+submissions)?)(?:\s|\()", re.I)
    count_re = re.compile(r"showing\s+([\d,]+)\s+of\s+([\d,]+)", re.I)
    for tag in soup.find_all(re.compile(r"^h[1-6]$")):
        heading = clean(tag)
        match = heading_re.match(heading)
        if not match:
            continue
        count = count_re.search(heading)
        if not count:
            continue
        shown, total = (int(x.replace(",", "")) for x in count.groups())
        if shown != total:
            raise ValueError(f"{category}: truncated listing {shown}/{total}")
        kind = "new" if heading.lower().startswith("new") else "cross-list" if heading.lower().startswith("cross") else "replacement"
        if any(b["kind"] == kind for b in blocks):
            raise ValueError(f"{category}: ambiguous repeated submission section {kind}")
        blocks.append({"kind":kind,"count":total})
    if not blocks:
        raise ValueError(f"{category}: no official section counts; headings={[clean(t) for t in soup.find_all(re.compile(r'^h[1-6]
    # Inventory by definition terms, irrespective of section nesting.
    pairs = []
    for term in soup.find_all("dt"):
        a = term.select_one('a[href^="/abs/"]')
        if a is None:
            continue
        pid = a["href"].removeprefix("/abs/")
        if not ID.fullmatch(pid):
            raise ValueError(f"Unexpected ID {pid}")
        desc = term.find_next_sibling(["dt","dd"])
        if desc is None or desc.name != "dd":
            # HTML repair strategies can put dt/dd in different containers.
            desc = term.find_next(["dt","dd"])
        if desc is None or desc.name != "dd":
            raise ValueError(f"{category}: missing description for {pid}")
        pairs.append((pid,desc))
    expected = sum(b["count"] for b in blocks)
    if len(pairs) != expected:
        raise ValueError(f"{category}: global inventory {len(pairs)} != official total {expected}; sections={blocks}; headings={[clean(t) for t in soup.find_all(re.compile(r'^h[1-6]")
    if len({p for p,_ in pairs}) != len(pairs):
        raise ValueError(f"{category}: duplicate identifiers within listing")
    kinds = [b["kind"] for b in blocks for _ in range(b["count"])]
    for (pid,desc),kind in zip(pairs,kinds):
        title = clean(desc.select_one(".list-title"), "Title:")
        authors = [clean(a) for a in desc.select(".list-authors a")]
        subjects = clean(desc.select_one(".list-subjects"), "Subjects:")
        abstract = clean(desc.select_one("p.mathjax"))
        if not abstract:
            # Replacement and cross-list pages can omit abstracts.
            abstract = clean(desc.select_one(".list-abstract"))
        rows.append({"id":pid,"title":title,"authors":authors,"subjects":subjects,
                     "abstract":abstract,"kind":kind,"listing":category,
                     "source":f"https://arxiv.org/abs/{pid}"})
    return date.isoformat(), rows, {"category":category,"url":url,"http_date":http_date,
              "sha256":hashlib.sha256(raw).hexdigest(),"sections":blocks,"count":len(rows),"parser":parser}

@lru_cache(maxsize=2048)
def official_abstract(pid):
    time.sleep(3)
    raw,_=request("https://arxiv.org/abs/"+pid)
    soup=BeautifulSoup(raw,"html.parser")
    def meta(name):
        item=soup.find("meta",attrs={"name":name})
        return item.get("content","").strip() if item else ""
    authors=[m.get("content","").strip() for m in soup.find_all("meta",attrs={"name":"citation_author"})]
    title=meta("citation_title") or clean(soup.select_one("h1.title"),"Title:")
    abstract=clean(soup.select_one("blockquote.abstract"),"Abstract:")
    subjects=clean(soup.select_one(".subjects"))
    return {"title":title,"authors":[a for a in authors if a],"abstract":abstract,"subjects":subjects}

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
            else:
                for field in ("title","authors","abstract","subjects"):
                    if not unique[k].get(field) and p.get(field):
                        unique[k][field]=p[field]
            unique[k]["listings"].append({"category":cat,"kind":p["kind"]})
    if not unique:
        raise ValueError("No papers parsed; cannot establish completeness")
    # Recover missing metadata from individual official pages, once per ID.
    for pid,p in unique.items():
        fields=("title","authors","abstract","subjects")
        if not all(p.get(k) for k in fields):
            recovered=official_abstract(pid)
            for k in fields:
                if not p.get(k):
                    p[k]=recovered.get(k)
            if not all(p.get(k) for k in fields):
                raise ValueError(f"Incomplete official metadata after recovery: {pid}")
    aggregate={p["id"] for p in groups["astro-ph"][0]}
    subgroup={p["id"] for cat in CATEGORIES[1:] for p in groups[cat][0]}
    if aggregate - subgroup:
        raise ValueError(f"Aggregate contains {len(aggregate-subgroup)} IDs absent from category union")
    print(f"Official coverage: aggregate={len(aggregate)}, category union={len(subgroup)}",flush=True)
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
))]}")
    # Inventory by definition terms, irrespective of section nesting.
    pairs = []
    for term in soup.find_all("dt"):
        a = term.select_one('a[href^="/abs/"]')
        if a is None:
            continue
        pid = a["href"].removeprefix("/abs/")
        if not ID.fullmatch(pid):
            raise ValueError(f"Unexpected ID {pid}")
        desc = term.find_next_sibling(["dt","dd"])
        if desc is None or desc.name != "dd":
            # HTML repair strategies can put dt/dd in different containers.
            desc = term.find_next(["dt","dd"])
        if desc is None or desc.name != "dd":
            raise ValueError(f"{category}: missing description for {pid}")
        pairs.append((pid,desc))
    expected = sum(b["count"] for b in blocks)
    if len(pairs) != expected:
        raise ValueError(f"{category}: global inventory {len(pairs)} != official total {expected}; sections={blocks}")
    if len({p for p,_ in pairs}) != len(pairs):
        raise ValueError(f"{category}: duplicate identifiers within listing")
    kinds = [b["kind"] for b in blocks for _ in range(b["count"])]
    for (pid,desc),kind in zip(pairs,kinds):
        title = clean(desc.select_one(".list-title"), "Title:")
        authors = [clean(a) for a in desc.select(".list-authors a")]
        subjects = clean(desc.select_one(".list-subjects"), "Subjects:")
        abstract = clean(desc.select_one("p.mathjax"))
        if not abstract:
            # Replacement and cross-list pages can omit abstracts.
            abstract = clean(desc.select_one(".list-abstract"))
        rows.append({"id":pid,"title":title,"authors":authors,"subjects":subjects,
                     "abstract":abstract,"kind":kind,"listing":category,
                     "source":f"https://arxiv.org/abs/{pid}"})
    return date.isoformat(), rows, {"category":category,"url":url,"http_date":http_date,
              "sha256":hashlib.sha256(raw).hexdigest(),"sections":blocks,"count":len(rows),"parser":parser}

@lru_cache(maxsize=2048)
def official_abstract(pid):
    time.sleep(3)
    raw,_=request("https://arxiv.org/abs/"+pid)
    soup=BeautifulSoup(raw,"html.parser")
    def meta(name):
        item=soup.find("meta",attrs={"name":name})
        return item.get("content","").strip() if item else ""
    authors=[m.get("content","").strip() for m in soup.find_all("meta",attrs={"name":"citation_author"})]
    title=meta("citation_title") or clean(soup.select_one("h1.title"),"Title:")
    abstract=clean(soup.select_one("blockquote.abstract"),"Abstract:")
    subjects=clean(soup.select_one(".subjects"))
    return {"title":title,"authors":[a for a in authors if a],"abstract":abstract,"subjects":subjects}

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
            else:
                for field in ("title","authors","abstract","subjects"):
                    if not unique[k].get(field) and p.get(field):
                        unique[k][field]=p[field]
            unique[k]["listings"].append({"category":cat,"kind":p["kind"]})
    if not unique:
        raise ValueError("No papers parsed; cannot establish completeness")
    # Recover missing metadata from individual official pages, once per ID.
    for pid,p in unique.items():
        fields=("title","authors","abstract","subjects")
        if not all(p.get(k) for k in fields):
            recovered=official_abstract(pid)
            for k in fields:
                if not p.get(k):
                    p[k]=recovered.get(k)
            if not all(p.get(k) for k in fields):
                raise ValueError(f"Incomplete official metadata after recovery: {pid}")
    aggregate={p["id"] for p in groups["astro-ph"][0]}
    subgroup={p["id"] for cat in CATEGORIES[1:] for p in groups[cat][0]}
    if aggregate - subgroup:
        raise ValueError(f"Aggregate contains {len(aggregate-subgroup)} IDs absent from category union")
    print(f"Official coverage: aggregate={len(aggregate)}, category union={len(subgroup)}",flush=True)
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
))]}")
    if len({p for p,_ in pairs}) != len(pairs):
        raise ValueError(f"{category}: duplicate identifiers within listing")
    kinds = [b["kind"] for b in blocks for _ in range(b["count"])]
    for (pid,desc),kind in zip(pairs,kinds):
        title = clean(desc.select_one(".list-title"), "Title:")
        authors = [clean(a) for a in desc.select(".list-authors a")]
        subjects = clean(desc.select_one(".list-subjects"), "Subjects:")
        abstract = clean(desc.select_one("p.mathjax"))
        if not abstract:
            # Replacement and cross-list pages can omit abstracts.
            abstract = clean(desc.select_one(".list-abstract"))
        rows.append({"id":pid,"title":title,"authors":authors,"subjects":subjects,
                     "abstract":abstract,"kind":kind,"listing":category,
                     "source":f"https://arxiv.org/abs/{pid}"})
    return date.isoformat(), rows, {"category":category,"url":url,"http_date":http_date,
              "sha256":hashlib.sha256(raw).hexdigest(),"sections":blocks,"count":len(rows),"parser":parser}

@lru_cache(maxsize=2048)
def official_abstract(pid):
    time.sleep(3)
    raw,_=request("https://arxiv.org/abs/"+pid)
    soup=BeautifulSoup(raw,"html.parser")
    def meta(name):
        item=soup.find("meta",attrs={"name":name})
        return item.get("content","").strip() if item else ""
    authors=[m.get("content","").strip() for m in soup.find_all("meta",attrs={"name":"citation_author"})]
    title=meta("citation_title") or clean(soup.select_one("h1.title"),"Title:")
    abstract=clean(soup.select_one("blockquote.abstract"),"Abstract:")
    subjects=clean(soup.select_one(".subjects"))
    return {"title":title,"authors":[a for a in authors if a],"abstract":abstract,"subjects":subjects}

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
            else:
                for field in ("title","authors","abstract","subjects"):
                    if not unique[k].get(field) and p.get(field):
                        unique[k][field]=p[field]
            unique[k]["listings"].append({"category":cat,"kind":p["kind"]})
    if not unique:
        raise ValueError("No papers parsed; cannot establish completeness")
    # Recover missing metadata from individual official pages, once per ID.
    for pid,p in unique.items():
        fields=("title","authors","abstract","subjects")
        if not all(p.get(k) for k in fields):
            recovered=official_abstract(pid)
            for k in fields:
                if not p.get(k):
                    p[k]=recovered.get(k)
            if not all(p.get(k) for k in fields):
                raise ValueError(f"Incomplete official metadata after recovery: {pid}")
    aggregate={p["id"] for p in groups["astro-ph"][0]}
    subgroup={p["id"] for cat in CATEGORIES[1:] for p in groups[cat][0]}
    if aggregate - subgroup:
        raise ValueError(f"Aggregate contains {len(aggregate-subgroup)} IDs absent from category union")
    print(f"Official coverage: aggregate={len(aggregate)}, category union={len(subgroup)}",flush=True)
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
))]}")
    # Inventory by definition terms, irrespective of section nesting.
    pairs = []
    for term in soup.find_all("dt"):
        a = term.select_one('a[href^="/abs/"]')
        if a is None:
            continue
        pid = a["href"].removeprefix("/abs/")
        if not ID.fullmatch(pid):
            raise ValueError(f"Unexpected ID {pid}")
        desc = term.find_next_sibling(["dt","dd"])
        if desc is None or desc.name != "dd":
            # HTML repair strategies can put dt/dd in different containers.
            desc = term.find_next(["dt","dd"])
        if desc is None or desc.name != "dd":
            raise ValueError(f"{category}: missing description for {pid}")
        pairs.append((pid,desc))
    expected = sum(b["count"] for b in blocks)
    if len(pairs) != expected:
        raise ValueError(f"{category}: global inventory {len(pairs)} != official total {expected}; sections={blocks}")
    if len({p for p,_ in pairs}) != len(pairs):
        raise ValueError(f"{category}: duplicate identifiers within listing")
    kinds = [b["kind"] for b in blocks for _ in range(b["count"])]
    for (pid,desc),kind in zip(pairs,kinds):
        title = clean(desc.select_one(".list-title"), "Title:")
        authors = [clean(a) for a in desc.select(".list-authors a")]
        subjects = clean(desc.select_one(".list-subjects"), "Subjects:")
        abstract = clean(desc.select_one("p.mathjax"))
        if not abstract:
            # Replacement and cross-list pages can omit abstracts.
            abstract = clean(desc.select_one(".list-abstract"))
        rows.append({"id":pid,"title":title,"authors":authors,"subjects":subjects,
                     "abstract":abstract,"kind":kind,"listing":category,
                     "source":f"https://arxiv.org/abs/{pid}"})
    return date.isoformat(), rows, {"category":category,"url":url,"http_date":http_date,
              "sha256":hashlib.sha256(raw).hexdigest(),"sections":blocks,"count":len(rows),"parser":parser}

@lru_cache(maxsize=2048)
def official_abstract(pid):
    time.sleep(3)
    raw,_=request("https://arxiv.org/abs/"+pid)
    soup=BeautifulSoup(raw,"html.parser")
    def meta(name):
        item=soup.find("meta",attrs={"name":name})
        return item.get("content","").strip() if item else ""
    authors=[m.get("content","").strip() for m in soup.find_all("meta",attrs={"name":"citation_author"})]
    title=meta("citation_title") or clean(soup.select_one("h1.title"),"Title:")
    abstract=clean(soup.select_one("blockquote.abstract"),"Abstract:")
    subjects=clean(soup.select_one(".subjects"))
    return {"title":title,"authors":[a for a in authors if a],"abstract":abstract,"subjects":subjects}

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
            else:
                for field in ("title","authors","abstract","subjects"):
                    if not unique[k].get(field) and p.get(field):
                        unique[k][field]=p[field]
            unique[k]["listings"].append({"category":cat,"kind":p["kind"]})
    if not unique:
        raise ValueError("No papers parsed; cannot establish completeness")
    # Recover missing metadata from individual official pages, once per ID.
    for pid,p in unique.items():
        fields=("title","authors","abstract","subjects")
        if not all(p.get(k) for k in fields):
            recovered=official_abstract(pid)
            for k in fields:
                if not p.get(k):
                    p[k]=recovered.get(k)
            if not all(p.get(k) for k in fields):
                raise ValueError(f"Incomplete official metadata after recovery: {pid}")
    aggregate={p["id"] for p in groups["astro-ph"][0]}
    subgroup={p["id"] for cat in CATEGORIES[1:] for p in groups[cat][0]}
    if aggregate - subgroup:
        raise ValueError(f"Aggregate contains {len(aggregate-subgroup)} IDs absent from category union")
    print(f"Official coverage: aggregate={len(aggregate)}, category union={len(subgroup)}",flush=True)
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
