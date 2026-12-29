"""Public, deterministic reading list independent of model availability."""
import json, math, re, time
from pathlib import Path
from xml.etree import ElementTree as ET
from difflib import SequenceMatcher
from collect_arxiv import BeautifulSoup, clean, fetch, request, ID
from recover_arxiv_date import HEADING
from datetime import datetime, timezone

OUT = Path("daily")
TOPICS = [
    ("Galaxy–halo connection", r"galaxy.halo|halo occupation|assembly bias|stellar.to.halo|abundance matching|satellite galax"),
    ("Lensing", r"weak lens|galaxy.galaxy lens|cosmic shear|intrinsic alignment|gravitational lens"),
    ("Large-scale structure", r"DESI|galaxy clustering|baryon acoustic|redshift.space distortion|large.scale structure|dark energy"),
    ("Enrichment", r"nitrogen|chemical enrichment|chemical abundance|nucleosynth|very massive star|Wolf.Rayet|N/O|metal.poor|metallicity"),
    ("Galaxies", r"galax(y|ies)|starburst|star cluster|reionization|quasar"),
    ("Stellar evolution", r"stellar evolution|stellar wind|supernova|massive star|stellar population"),
]

def reading_list(day, rows, historical):
    if datetime.strptime(day,"%Y-%m-%d").date()>datetime.now(timezone.utc).date():
        raise ValueError("Future date")
    papers, seen = [], set()
    for p in rows:
        if p["kind"]=="replacement":
            continue
        key = re.sub(r"v\d+$","",p["id"])
        if not ID.fullmatch(p["id"]) or key in seen or not p["title"] or not p["authors"] or not p["subjects"]:
            raise ValueError("Incomplete or duplicate record")
        seen.add(key)
        title, abstract = p["title"], p["abstract"]
        if not historical and not abstract:
            raise ValueError("Missing abstract")
        hits = [(i,label) for i,(label,pat) in enumerate(TOPICS) if re.search(pat,title+" "+abstract,re.I)]
        base = 3 if re.search(r"astro-ph\.(CO|GA)",p["subjects"]) else 2 if "astro-ph.SR" in p["subjects"] else 0
        score = min(10,base+sum(3 if i<4 else 1 for i,_ in hits)+sum(1 for i,_ in hits if re.search(TOPICS[i][1],title,re.I)))
        section = "Cosmology & Galaxies" if base==3 or any(i in (0,1,2,4) for i,_ in hits) else "Stellar Evolution & Chemical Abundances" if hits or base else "Other noteworthy papers"
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])",abstract)
        result = next((s for s in sentences[1:] if re.search(r"we (find|show|measure|constrain|derive|determine|report)",s,re.I)),None)
        excerpt = sentences[0] + (" … "+result if result and result!=sentences[0] else "")
        papers.append(dict(p,score=score,topics=[label for _,label in hits],section=section,
                           narrative="From the abstract · "+excerpt if excerpt else ""))
    if historical and all(p["abstract"] for p in papers):
        recovery = "Recovered from the dated astro-ph recent listing with abstracts retrieved later from arXiv. Versions and cross-list coverage may differ from the original announcement."
    else:
        recovery = "Recovered from the dated astro-ph recent listing. Metadata only. Original cross-list coverage may differ."
    if not papers:
        raise ValueError("Empty announcement")
    papers.sort(key=lambda p:(-p["score"],p["id"]))
    return dict(date=day,provider="arxiv",historical=historical,papers=papers,
                summary=(recovery if historical else "New submissions and cross-lists from astro-ph. Excerpts come directly from the abstracts.")+" Ranked by subject and keyword matches.",
                highlights=[dict(text=p["title"],paper_ids=[p["id"]]) for p in papers[:math.ceil(len(papers)/20)]])

def recent(raw):
    groups={}
    for el in BeautifulSoup(raw,"lxml").find_all(["h3","dt"]):
        if el.name=="h3":
            match=HEADING.fullmatch(clean(el))
            if not match:
                continue
            day=datetime.strptime(match[1],"%a, %d %b %Y").date().isoformat()
            if day in groups or match[2]!=match[3]:
                raise ValueError("Incomplete date block")
            rows=[]
            groups[day]=(int(match[3].replace(",","")),rows)
        elif groups:
            a=el.select_one('a[href^="/abs/"]')
            dd=el.find_next_sibling(["dt","dd"])
            if not a or dd.name!="dd":
                raise ValueError("Malformed listing")
            rows.append(dict(id=a["href"][5:],title=clean(dd.select_one(".list-title"),"Title:"),
                             authors=[clean(x) for x in dd.select(".list-authors a")],
                             subjects=clean(dd.select_one(".list-subjects"),"Subjects:"),
                             arxiv_comments=clean(dd.select_one(".list-comments"),"Comments:"),
                             abstract="",kind="recent-list"))
    if not groups:
        raise ValueError("Missing recent dates")
    for day,(count,rows) in groups.items():
        if len(rows)!=count:
            raise ValueError("Incomplete recent listing")
        yield day,rows

def publish(day,rows,historical):
    OUT.mkdir(exist_ok=True)
    path=OUT/(day+".json")
    if path.exists() and (historical or not json.loads(path.read_text())["historical"]):
        return
    report=reading_list(day,rows,historical)
    path.write_text(json.dumps(report,ensure_ascii=False)+"\n")
    if json.loads(path.read_text())!=report:
        raise ValueError("Read-back failed")
    dates=sorted((p.stem for p in OUT.glob("????-??-??.json")),reverse=True)
    (OUT/"index.json").write_text(json.dumps(dict(dates=dates))+"\n")
    print(day,len(report["papers"]))

def recover_abstracts(path):
    report=json.loads(path.read_text())
    if not report["historical"] or all(p["abstract"] for p in report["papers"]):
        return False
    rows=sorted(report["papers"],key=lambda p:p["id"],reverse=True)
    norm=lambda t: re.sub(r"\W","",t.casefold())
    for i in range(0,len(rows),100):
        batch={p["id"]:p for p in rows[i:i+100]}
        time.sleep(5)
        raw,_=request("https://export.arxiv.org/api/query?id_list="+",".join(batch)+"&max_results=100")
        for entry in ET.fromstring(raw).findall("{*}entry"):
            key=re.sub(r"v\d+$","",entry.findtext("{*}id").split("/abs/")[-1])
            paper=batch.pop(key)
            if SequenceMatcher(None,norm(paper["title"]),norm(entry.findtext("{*}title"))).ratio()<0.8:
                raise ValueError("Title mismatch "+key)
            paper["abstract"]=entry.findtext("{*}summary").strip()
            if not paper["abstract"]:
                raise ValueError("Missing abstract "+key)
        if batch:
            raise ValueError("Incomplete API response")
    data=reading_list(report["date"],rows,True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False)+"\n")
    tmp.replace(path)
    return True

def rows_from_ingest(manifest_path):
    manifest_path = Path(manifest_path)
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    if m.get("source_policy") != "official arXiv only" or m.get("complete_astro_ph") is not True:
        raise ValueError("Unverified ingestion manifest")
    root = manifest_path.parent.parent.parent if manifest_path.name == "manifest.json" else manifest_path.parent.parent
    # Paths in manifest are relative to repo root (e.g. ingest/YYYY-MM-DD/papers-01.jsonl).
    if not m.get("files") or not (root / m["files"][0]).exists():
        root = Path.cwd()
    rows = []
    for rel in m["files"]:
        for line in (root / rel).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            p = json.loads(line)
            agg = [x for x in p.get("listings", []) if x.get("category") == "astro-ph"]
            if not agg:
                continue
            kind = next((x["kind"] for x in agg if x["kind"] in ("new", "cross-list")), None)
            if kind is None:
                continue
            rows.append({
                "id": p["id"],
                "title": p["title"],
                "authors": p["authors"],
                "subjects": p["subjects"],
                "arxiv_comments": p.get("arxiv_comments", ""),
                "abstract": p["abstract"],
                "kind": kind,
                "listing": "astro-ph",
                "source": p["source"],
            })
    return m["date"], rows

if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument("--from-ingest",type=Path,help="Build daily/ from a verified local collect_arxiv.py manifest without re-fetching /new")
    args=ap.parse_args()
    errors=[]
    try:
        if args.from_ingest and args.from_ingest.is_file():
            day,rows=rows_from_ingest(args.from_ingest)
        else:
            day,rows,_=fetch("astro-ph")
        publish(day,rows,False)
    except Exception as e:
        errors.append(str(e))
    time.sleep(4)
    try:
        raw,_=request("https://arxiv.org/list/astro-ph/recent?skip=0&show=2000")
        for day,rows in recent(raw):
            publish(day,rows,True)
    except Exception as e:
        errors.append(str(e))
    # Repair at most one missed day per run. Keep the listing even on rate limits.
    for path in sorted(OUT.glob("????-??-??.json")):
        try:
            if recover_abstracts(path):
                break
        except Exception as e:
            print("::warning::Abstract recovery deferred",path.name,type(e).__name__)
            break
    if errors:
        raise RuntimeError(errors)
