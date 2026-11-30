"""Experimental private reranker. Inputs: draft, historical papers, owner votes, followed authors.
Run with Python 3.10+; never commit private inputs to the public repository."""
import argparse, json, math, re, unicodedata
from pathlib import Path
import numpy as np
MODEL = "sentence-transformers/allenai-specter"
def key(s):
    return " ".join(unicodedata.normalize("NFKC",s).casefold().split())
def pid(s):
    return re.sub(r"v\d+$","",str(s))
def authors(p):
    return set(key(a) for a in p.get("authors",[]) if a)
def text(p):
    return p["title"]+" [SEP] "+p["abstract"]
def affinity(vector, neighbors, votes):
    def signal(xs):
        top=sorted(xs,reverse=True)[:3]
        return sum(max(0,(x-.4)/.6) for x in top)/(len(top)+2)
    pos=[];neg=[]
    for v,r in zip(neighbors,votes):
        (pos if r==1 else neg).append(float(np.clip(np.dot(vector,v),0,1)))
    return float(np.clip(5+5*(signal(pos)-signal(neg)),0,10))
def author_score(p, history, votes, follows):
    scores=[]
    for a in authors(p):
        evidence=[v/max(1,math.sqrt(len(authors(h)))) for h,v in zip(history,votes) if a in authors(h)]
        score=5+4*(a in follows)+4*sum(evidence)/(len(evidence)+4)
        if score!=5:scores.append(float(np.clip(score,0,10)))
    return max(scores,key=lambda x:(abs(x-5),x)) if scores else 5.
def component(p,k):
    x=float(p[k])
    if not math.isfinite(x) or not 0<=x<=10:raise ValueError(k+" must be in [0,10]")
    return x
def rerank(report, history, votes, follows, model=None):
    papers=report["papers"]
    active={pid(k):v for k,v in votes.items() if type(v) is int and v in (-1,1)}
    rated=[p for k,p in {pid(h["id"]):h for h in history}.items() if k in active]
    follows={key(a) for a in follows}
    usable=[p for p in rated if p.get("abstract")]
    current=[p for p in papers if p.get("abstract")]
    sims={}
    if usable and current:
        if model is None:
            from sentence_transformers import SentenceTransformer
            model=SentenceTransformer(MODEL)
        vectors=model.encode([text(p) for p in usable+current],normalize_embeddings=True)
        for p,v in zip(current,vectors[len(usable):]):
            idx=[i for i,h in enumerate(usable) if pid(h["id"])!=pid(p["id"])]
            if idx:sims[p["id"]]=affinity(v,[vectors[i] for i in idx],[active[pid(usable[i]["id"])] for i in idx])
    for p in papers:
        t,n,u=[component(p,k) for k in ("topic_score","novelty_score","usefulness_score")]
        eligible=[h for h in rated if pid(h["id"])!=pid(p["id"])]
        a=author_score(p,eligible,[active[pid(h["id"])] for h in eligible],follows)
        e=sims.get(p["id"],t)
        p["score"]=round(.35*t+.25*e+.2*a+.1*n+.1*u,3)
    papers.sort(key=lambda p:(-p["score"],p["id"]))
    report["top_recommendations"]=[p["id"] for p in papers[:3]]
    report["ranking_method"]="SPECTER hybrid" if sims else "Topic and author hybrid; embedding feedback unavailable"
    return report
if __name__=="__main__":
    ap=argparse.ArgumentParser();[ap.add_argument(x) for x in ("draft","history","votes","follows","output")];a=ap.parse_args()
    read=lambda f:json.loads(Path(f).read_text())
    result=rerank(read(a.draft),read(a.history),read(a.votes),read(a.follows))
    Path(a.output).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
