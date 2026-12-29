"""Publish validated DeepSeek artifact into an independent public report archive."""
import argparse
import datetime as dt
import json
import math
from pathlib import Path
import re
from deepseek_digest import MODELS, SECTIONS, ID, canonical, validate_highlights, concise_highlights, validate_narratives, featured_count, FEATURED_FRACTION

def require(ok, message):
    if not ok:
        raise ValueError(message)

def archive_report(root, report, date, model, run_id, legacy=False):
    require(dt.date.fromisoformat(date).isoformat()==date and date<=dt.date.today().isoformat(), "Invalid report date")
    require(model in MODELS and type(run_id) is int and run_id>0,"Invalid report model/run")
    require(report.get("provider")=="deepseek" and report.get("alternative") is True and report.get("date")==date and report.get("model")==model,"Report identity mismatch")
    require(report.get("source") in ("https://arxiv.org/list/astro-ph/new","https://arxiv.org/list/astro-ph/recent"),"Invalid report source")
    coverage=report["coverage"]
    screened=coverage["screened_records"]
    require(type(screened) is int and screened>=0,"Invalid screened count")
    if legacy:
        require((run_id,date,model)==(46360458560,"2026-11-25","deepseek-flash"),"Unknown legacy run")
        require(screened==165 and coverage.get("mode")=="historical-recent","Unexpected legacy coverage")
        coverage["scope"]="legacy-extended"
        coverage["collected_records"]=screened
        coverage["excluded_by_scope"]=0
        report["summary"]+=" This existing report predates the fixed astrophysics screening policy and includes neighboring categories."
    else:
        require(coverage.get("scope")=="standard" and type(coverage.get("collected_records")) is int and coverage["collected_records"]>=screened and coverage.get("excluded_by_scope")==coverage["collected_records"]-screened,"Unexpected screening scope")
    require(coverage.get("mode") in ("archived-announcement","historical-recent"),"Unknown coverage mode")
    require(coverage["mode"]!="historical-recent" or bool(coverage.get("limitation")),"Missing historical limitation")
    papers=report["papers"]
    require(isinstance(papers,list) and len(papers)<=screened,"Invalid report papers")
    seen=set()
    for p in papers:
        pid=p["id"]
        require(isinstance(pid,str) and ID.fullmatch(pid) and canonical(pid) not in seen,"Invalid paper ID")
        seen.add(canonical(pid))
        require(p["source"]=="https://arxiv.org/abs/"+pid and p["section"] in SECTIONS,"Invalid paper provenance")
        require(all(isinstance(p[k],str) and p[k].strip() for k in ("title","abstract","narrative","evidence_level")),"Missing paper text")
        require(isinstance(p["authors"],list) and p["authors"] and all(isinstance(a,str) and a.strip() for a in p["authors"]),"Invalid authors")
        require(type(p["score"]) in (float,int) and math.isfinite(p["score"]) and 0<=p["score"]<=10,"Invalid score")
    validate_highlights(report,papers)
    if coverage.get("editorial_version") is not None:
        require(coverage["editorial_version"] in ("1.0","2.0") and isinstance(coverage.get("editorial_sha256"),str) and re.fullmatch(r"[0-9a-f]{64}",coverage["editorial_sha256"]),"Invalid shared editorial version")
        require(papers==sorted(papers,key=lambda p:(-p["score"],canonical(p["id"]))),"Report not globally ranked")
        if "featured_fraction" in coverage or "featured_count" in coverage:
            n_featured=featured_count(len(papers))
            require(coverage.get("featured_fraction")==FEATURED_FRACTION and type(coverage.get("featured_count")) is int and coverage["featured_count"]==n_featured,"Invalid featured fraction/count")
        else:
            n_featured=min(3,len(papers))  # historical fixed-three reports
        require(report["top_recommendations"]==[p["id"] for p in papers[:n_featured]],"Invalid featured paper inventory")
        for i,p in enumerate(papers):
            require(p.get("editorial_tier")==("featured" if i<n_featured else "high" if p["score"]>=7.5 else "standard"),"Invalid editorial tier")
        validate_narratives(papers,{"narratives":[{"id":p["id"],"narrative":p["narrative"],"depth_note":p.get("depth_note","")} for p in papers]})
        concise_highlights(report,papers)
    require(isinstance(report.get("summary"),str) and report["summary"].strip(),"Missing summary")
    # Only the existing public report schema may be published.
    fields=("date","source","provider","model","alternative","coverage","summary","highlights","ranking_method","top_recommendations","papers")
    report={k:report[k] for k in fields}
    report["run_id"]=run_id
    base=root/"deepseek"
    index_path=base/"index.json"
    index=json.loads(index_path.read_text())
    require(index.get("version")==1 and isinstance(index["reports"],list),"Invalid archive index")
    if run_id<=index.get("cleared_through_run_id",0):
        print("Ignoring run retired by archive reset",flush=True)
        return
    dest=base/date/model/f"{run_id}.json"
    entry={"date":date,"model":model,"run_id":run_id,"scope":coverage["scope"],"paper_count":len(papers)}
    previous=next((x for x in index["reports"] if x["run_id"]==run_id),None)
    if previous:
        require(previous==entry and dest.exists() and json.loads(dest.read_text())==report,"Existing run conflicts with archive")
        return
    current=[x for x in index["reports"] if (x["date"],x["model"])==(date,model)]
    if any(x["run_id"]>run_id for x in current):
        print("Ignoring superseded run",flush=True)
        return
    require(not dest.exists() or json.loads(dest.read_text())==report,"Unindexed report conflicts")
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    index["reports"]=[x for x in index["reports"] if (x["date"],x["model"])!=(date,model)]
    index["reports"].append(entry)
    index["reports"].sort(key=lambda x:(x["date"],x["model"],x["run_id"]),reverse=True)
    index_path.write_text(json.dumps(index,indent=2)+"\n")
    print(f"Archived {date}, {model}, run {run_id}: {len(papers)} papers",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--report",type=Path,required=True)
    p.add_argument("--date",required=True)
    p.add_argument("--model",required=True)
    p.add_argument("--run-id",type=int,required=True)
    p.add_argument("--legacy-nov25",action="store_true")
    a=p.parse_args()
    try:
        archive_report(a.root,json.loads(a.report.read_text()),a.date,a.model,a.run_id,a.legacy_nov25)
    except (ValueError,KeyError,TypeError,OSError,AttributeError):
        raise SystemExit("Report archive validation failed; no report pushed.") from None
