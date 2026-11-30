"""Recover a dated alternative input from official recent listings only.

Never write the production collector branch or claim complete original daily
replacement/cross-list coverage from a recent listing.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import time
from bs4 import BeautifulSoup
from collect_arxiv import CATEGORIES, NEIGHBORS, ID, clean, request, official_abstract

LIMITATION = ("Historical recovery from arXiv's dated recent listings; "
              "original replacement and cross-list announcement coverage is not guaranteed. "
              "Abstracts are retrieved at recovery time, not necessarily the versions available on that date.")
HEADING = re.compile(r"^([A-Za-z]{3},\s+\d{1,2}\s+[A-Za-z]{3}\s+\d{4})\s*\(showing\s+([\d,]+)\s+of\s+([\d,]+)\s+entries?\s*\)$", re.I)

def primary_category(subjects):
    # arXiv lists the primary subject first, normally as "Name (category)".
    first = subjects.split(";", 1)[0].strip()
    match = re.search(r"\(([a-z][a-z-]*(?:\.[A-Za-z0-9-]+)?)\)\s*$", first)
    if match:
        return match[1]
    return first if re.fullmatch(r"[a-z][a-z-]*(?:\.[A-Za-z0-9-]+)?",first) else ""

def parse_recent(category, url, raw, http_date, date):
    soup = BeautifulSoup(raw, "html.parser")
    blocks = {}
    active = None
    for tag in soup.find_all(["h2","h3","h4","dt"]):
        if tag.name != "dt":
            heading = HEADING.fullmatch(clean(tag))
            if heading:
                active = dt.datetime.strptime(heading[1], "%a, %d %b %Y").date().isoformat()
                if active in blocks:
                    raise ValueError("Repeated date block")
                blocks[active] = [int(heading[2].replace(",","")), int(heading[3].replace(",","")), []]
            else:
                active = None
            continue
        a = tag.select_one('a[href^="/abs/"]')
        if a is None or active is None:
            continue
        pid = a["href"].removeprefix("/abs/")
        if not ID.fullmatch(pid):
            raise ValueError("Invalid official paper ID")
        desc = tag.find_next_sibling(["dt","dd"])
        if desc is None or desc.name != "dd":
            raise ValueError("Missing official description")
        subjects=clean(desc.select_one(".list-subjects"),"Subjects:")
        blocks[active][2].append({"id":pid,"title":clean(desc.select_one(".list-title"),"Title:"),
            "authors":[clean(a) for a in desc.select(".list-authors a")],
            "subjects":subjects,"recent_primary_category":primary_category(subjects),
            "abstract":"","kind":"recent-list","listing":category,"source":"https://arxiv.org/abs/"+pid})
    if date not in blocks:
        raise ValueError(f"{category}: date absent from official recent listing: {date}")
    shown,total,rows = blocks[date]
    if shown != total or len(rows) != total or len({p["id"] for p in rows}) != total:
        raise ValueError(f"{category}: incomplete dated listing")
    return rows, {"category":category,"url":url,"date":date,"http_date":http_date,
        "sha256":hashlib.sha256(raw).hexdigest(),"count":total,"listing_type":"recent"}

def collect(root,date):
    if dt.date.fromisoformat(date).isoformat()!=date or date>dt.date.today().isoformat():
        raise ValueError("Invalid announcement date")
    groups,infos,optional_errors={},[],{}
    for i,cat in enumerate(CATEGORIES+NEIGHBORS):
        if i:
            time.sleep(3)
        url=f"https://arxiv.org/list/{cat}/recent?skip=0&show=2000"
        try:
            raw,http_date=request(url)
            rows,info=parse_recent(cat,url,raw,http_date,date)
            groups[cat]=rows
            infos.append(info)
            print(f"{cat}: verified {len(rows)} dated recent entries",flush=True)
        except Exception as exc:
            if cat in CATEGORIES:
                raise
            optional_errors[cat]=str(exc)
    aggregate={p["id"] for p in groups["astro-ph"]}
    subgroup={p["id"] for cat in CATEGORIES[1:] for p in groups[cat]}
    if not aggregate or aggregate-subgroup:
        raise ValueError("Aggregate recent listing does not match category coverage")
    unique={}
    for cat,rows in groups.items():
        for p in rows:
            row=unique.setdefault(p["id"],{**p,"listings":[]})
            row["listings"].append({"category":cat,"kind":"recent-list"})
    for i,(pid,p) in enumerate(unique.items(),1):
        # Use the official abstract page's coherent metadata, not a mix of
        # historical title/author list with a later-version abstract.
        recovered=official_abstract(pid)
        if not all(recovered.get(k) for k in ("title","authors","abstract","subjects")):
            raise ValueError(f"Missing official metadata: {pid}")
        p.update(recovered)
        if i%20==0:
            print(f"Recovered {i}/{len(unique)} official abstracts",flush=True)
    dest=root/"ingest"/date
    dest.mkdir(parents=True,exist_ok=True)
    paths=[]
    papers=list(unique.values())
    for i in range(0,len(papers),20):
        relative=f"ingest/{date}/papers-{i//20+1:02d}.jsonl"
        (root/relative).write_text("".join(json.dumps(p,ensure_ascii=False)+"\n" for p in papers[i:i+20]),encoding="utf-8")
        paths.append(relative)
    manifest={"date":date,"retrieved_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
        "source_policy":"official arXiv only","paper_count":len(papers),"files":paths,
        "listings":infos,"neighbor_limitations":optional_errors,"complete_astro_ph":False,
        "complete_recent_astro_ph":True,"coverage_mode":"historical-recent","coverage_limitation":LIMITATION}
    (dest/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    print(f"Historical recent-list recovery complete: {len(papers)} records",flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--date",required=True)
    parser.add_argument("--root",required=True,type=Path)
    args=parser.parse_args()
    target=args.root/"ingest"/args.date/"manifest.json"
    if dt.date.fromisoformat(args.date).isoformat()!=args.date or args.date>dt.date.today().isoformat():
        parser.error("Invalid announcement date")
    if target.exists():
        print("Using archived official announcement",flush=True)
    else:
        collect(args.root,args.date)
