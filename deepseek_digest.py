"""Manual DeepSeek alternative: verified archived arXiv inputs only; no publication."""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import time
import urllib.request
import urllib.error

SECTIONS = ("Cosmology & Galaxies", "Stellar Evolution & Chemical Abundances", "Other noteworthy papers")
MODELS = ("deepseek-flash", "deepseek-v4-pro")
EVIDENCE = "Based on the arXiv abstract; full text not independently reviewed."
CATEGORIES = {"astro-ph", *("astro-ph." + c for c in ("CO", "GA", "SR", "HE", "EP", "IM"))}
ID = re.compile(r"(?:\d{4}\.\d{4,5}|[a-z][a-z0-9-]*(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$")
SPEC_PATH=Path(__file__).resolve().with_name("PROJECT_SPEC.md")
def editorial_contract():
    text=SPEC_PATH.read_text(encoding="utf-8")
    start="<!-- BEGIN SHARED EDITORIAL CONTRACT -->"
    end="<!-- END SHARED EDITORIAL CONTRACT -->"
    if text.count(start)!=1 or text.count(end)!=1:
        raise ValueError("Missing or ambiguous editorial contract")
    contract=text.split(start,1)[1].split(end,1)[0].strip()
    if not contract.startswith("Editorial contract version: 1.0"):
        raise ValueError("Unsupported editorial contract version")
    return contract
def contract_hash():
    return hashlib.sha256(editorial_contract().encode()).hexdigest()

def canonical(s):
    return re.sub(r"v\d+$", "", s)
def require(ok, message):
    if not ok:
        raise ValueError(message)
def load_batch(root, date):
    require(datetime.date.fromisoformat(date).isoformat() == date, "Use YYYY-MM-DD")
    require(date <= datetime.date.today().isoformat(), "Future announcement date")
    base = root / "ingest" / date
    m = json.loads((base / "manifest.json").read_text())
    require(m["date"] == date and m["source_policy"] == "official arXiv only", "Unverified announcement manifest")
    historical = m.get("coverage_mode") == "historical-recent"
    if historical:
        require(m.get("complete_recent_astro_ph") is True and m.get("complete_astro_ph") is False and isinstance(m.get("coverage_limitation"),str) and m["coverage_limitation"].strip(), "Unverified historical recovery")
        require(all(x.get("date")==date and x.get("listing_type")=="recent" for x in m["listings"]), "Historical listing date mismatch")
    else:
        require(m.get("complete_astro_ph") is True, "Incomplete archived announcement")
    require(CATEGORIES <= {x["category"] for x in m["listings"] if x["url"].startswith("https://arxiv.org/list/")}, "Incomplete astro-ph category coverage")
    rows = []
    files = m["files"]
    require(isinstance(files,list) and files and len(set(files)) == len(files), "Invalid chunk list")
    for name in files:
        require(re.fullmatch(r"ingest/"+date+r"/papers-\d+\.jsonl",name), "Unexpected chunk path")
        rows.extend(json.loads(line) for line in (root/name).read_text().splitlines() if line.strip())
    require(len(rows) == m["paper_count"] > 0, "Manifest count mismatch")
    seen = set()
    for p in rows:
        i = p["id"]
        require(isinstance(i,str) and ID.fullmatch(i) and canonical(i) not in seen, "Invalid or duplicate paper identifier")
        seen.add(canonical(i))
        require(p["source"] == "https://arxiv.org/abs/"+i, "Nonofficial source or identifier mismatch")
        require(all(isinstance(p[k],str) and p[k].strip() for k in ("title","abstract")), "Missing original paper metadata")
        require(isinstance(p["authors"],list) and p["authors"] and all(isinstance(a,str) and a.strip() for a in p["authors"]), "Missing original authors")
        require(p.get("arxiv_comments") is None or isinstance(p["arxiv_comments"],str), "Invalid original arXiv comments")
    # Legacy manifests may contain broader collection; never send those records to a provider.
    astro_rows=[p for p in rows if any(x.get("category") in CATEGORIES for x in p.get("listings",[]))]
    require(all(isinstance(p.get("listings"),list) for p in rows),"Missing official listing membership")
    return m,astro_rows

class ProviderFailure(RuntimeError):
    """Only internally constructed, safe diagnostic codes."""
    def __init__(self, code, retryable=False):
        self.code, self.retryable = code, retryable
        super().__init__(code)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def stage_api_settings(task):
    if task.startswith(("STAGE 2 ","STAGE 3 ")):
        return {"thinking":{"type":"enabled"},"reasoning_effort":"high","max_tokens":32768}
    return {"thinking":{"type":"disabled"},"max_tokens":12000}

def call_api(model,key,task,data):
    body = json.dumps({"model":model,"messages":[{"role":"system","content":"Return JSON only. Follow the public shared editorial contract. Use only the supplied abstracts; no private preferences or full text are available.\n"+editorial_contract()+"\n"+task},{"role":"user","content":json.dumps(data,ensure_ascii=False)}],"response_format":{"type":"json_object"},**stage_api_settings(task),"stream":False}).encode()
    req = urllib.request.Request("https://api.deepseek.com/chat/completions",data=body,headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"},method="POST")
    opener = urllib.request.build_opener(NoRedirect())
    for attempt in range(3):
        delay = 2**attempt
        try:
            with opener.open(req,timeout=600 if task.startswith(("STAGE 2 ","STAGE 3 ")) else 180) as res:
                answer = json.load(res)
            choice = answer["choices"][0]
            if choice["finish_reason"] != "stop":
                raise ProviderFailure("response-truncated" if choice["finish_reason"] == "length" else "response-not-complete", True)
            content = choice["message"]["content"]
            if not isinstance(content,str) or not content.strip():
                raise ProviderFailure("empty-response", True)
            try:
                return json.loads(content)
            except ValueError:
                raise ProviderFailure("invalid-json", True) from None
        except urllib.error.HTTPError as e:
            failure=ProviderFailure("http-"+str(e.code), e.code in (408,429,500,502,503,504))
            retry_after=e.headers.get("Retry-After","") if e.headers else ""
            if retry_after.isdigit():
                delay=max(delay,int(retry_after))
            if delay>120:
                raise ProviderFailure("server-requested-long-backoff") from None
        except ProviderFailure as e:
            failure=e
        except (TimeoutError, urllib.error.URLError, OSError):
            failure=ProviderFailure("network-or-timeout",True)
        except (ValueError,KeyError,TypeError,IndexError):
            failure=ProviderFailure("invalid-api-envelope",True)
        if not failure.retryable or attempt==2:
            raise failure from None
        print(f"DeepSeek retry {attempt+1}/2: {failure.code}",flush=True)
        time.sleep(delay)
    raise ProviderFailure("retry-exhausted")


BATCH_TASK = """Screen EVERY record. Return JSON {"decisions":[{"id":"exact input ID","include":false},{"id":"exact input ID","include":true,"section":"one allowed section","topics":["topic"],"topic_score":8,"novelty_score":8,"usefulness_score":8,"narrative":"scientific brief"}]}. Exactly one decision per input ID; include all materially relevant work, no fixed quota. Allowed sections: """+", ".join(SECTIONS)
def merge_decisions(rows, answer):
    decisions = answer["decisions"]
    require(isinstance(decisions,list) and len(decisions)==len(rows),"Incomplete screening decisions")
    lookup = {p["id"]:p for p in rows}
    seen=set()
    selected=[]
    for d in decisions:
        i=d["id"]
        require(i in lookup and i not in seen and type(d["include"]) is bool,"Invalid screening decision")
        seen.add(i)
        if not d["include"]:
            continue
        require(d["section"] in SECTIONS,"Invalid paper section")
        require(isinstance(d["topics"],list) and d["topics"] and all(isinstance(t,str) and t.strip() for t in d["topics"]),"Invalid topics")
        require(isinstance(d["narrative"],str) and len(d["narrative"].split())>=30,"Missing scientific narrative")
        scores={k:d[k] for k in ("topic_score","novelty_score","usefulness_score")}
        require(all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=10 for v in scores.values()),"Invalid editorial score")
        p=lookup[i]
        selected.append({k:p[k] for k in ("id","title","authors","abstract","kind","source")}|{"arxiv_comments":p.get("arxiv_comments")}|scores|{"section":d["section"],"topics":d["topics"],"narrative":d["narrative"],"summary":d["narrative"],"evidence_level":EVIDENCE+(" Revision differences not independently reviewed." if p["kind"]=="replacement" else ""),"score":round(.6*scores["topic_score"]+.1*scores["novelty_score"]+.1*scores["usefulness_score"]+1,2)})
    return selected

def validate_highlights(value,papers):
    highlights=value["highlights"]
    require(isinstance(highlights,list) and (0<len(highlights)<=6 if papers else not highlights),"Invalid highlight count")
    valid={p["id"] for p in papers}
    for h in highlights:
        require(isinstance(h["text"],str) and h["text"].strip(),"Missing highlight text")
        ids=h["paper_ids"]
        require(isinstance(ids,list) and ids and len(set(ids))==len(ids) and all(i in valid for i in ids),"Invalid highlight references")
    return highlights

# Fixed, locally generated codes only; never log arbitrary exception text or model output.
REPAIR_HINTS = {
    "stage-inventory": "Return exactly one object for each supplied ID, with the requested top-level array and no missing or duplicate IDs.",
    "missing-narrative": "Return a nonempty narrative string in the narrative field.",
    "invalid-depth-note": "Return depth_note as a string of at most 500 characters, or an empty string when not needed.",
    "narrative-length": "Write a substantive scientific narrative; aim for the tier target when supported by evidence, without padding or inventing facts.",
    "missing-depth-note": "If a featured or high-priority narrative is shorter than its target minimum, supply a specific evidence-limitation explanation of at least five words in depth_note.",
    "paragraph-structure": "Separate the connected scientific paragraphs with a real blank line (JSON newline escape twice), not literal backslash-n text.",
    "math-delimiters": r"Put mathematical variables with subscripts and all TeX commands inside $...$ or $$...$$. For example use $S_8$, $f_{\rm NL}$, or $M_\odot$. In JSON escape each TeX backslash correctly. Write ordinary catalog names in readable prose. Do not change the scientific meaning or numerical results.",
    "highlight-format": "Write each highlight in 5–15 whitespace-separated words with delimited math, no arXiv IDs in the text, and only actual selected IDs in paper_ids.",
    "schema-validation": "Check the exact requested JSON keys, value types, valid IDs and all stage-specific requirements. Return the complete corrected JSON response."
}

class EditorialValidation(ValueError):
    def __init__(self, code, paper_id=None):
        self.code=code if code in REPAIR_HINTS else "schema-validation"
        self.paper_id=paper_id if isinstance(paper_id,str) and ID.fullmatch(paper_id) else None
        super().__init__(self.code)

def checked(ok,code,paper_id=None):
    if not ok:
        raise EditorialValidation(code,paper_id)

def stable_hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

class Checkpoint:
    """Only validated, public-data stage results; no credentials or raw API envelopes."""
    def __init__(self,path,identity):
        self.path=path
        self.identity=identity
        self.entries={}
        if path is not None and path.is_file():
            try:
                doc=json.loads(path.read_text(encoding="utf-8"))
                if doc.get("identity")==identity and isinstance(doc.get("entries"),dict):
                    self.entries=doc["entries"]
                    print("Compatible checkpoint loaded",flush=True)
                else:
                    print("Checkpoint incompatible; starting fresh",flush=True)
            except (ValueError,OSError,AttributeError,TypeError):
                print("Checkpoint unreadable; starting fresh",flush=True)
    def key(self,task,data):
        return stable_hash([task,data])
    def store(self,k,value):
        if self.path is None:
            return
        self.entries[k]=value
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"identity":self.identity,"entries":self.entries},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        tmp.replace(self.path)

def checkpoint_payload(task,data,result):
    if task.startswith("STAGE 1"):
        return {"screening":result}
    if task.startswith("STAGE 2"):
        lookup={p["id"]:p for p in result}
        fields=("section","topics","topic_score","novelty_score","usefulness_score")
        return {"decisions":[{"id":p["id"],"include":p["id"] in lookup}|({k:lookup[p["id"]][k] for k in fields} if p["id"] in lookup else {}) for p in data]}
    if task.startswith("STAGE 3"):
        return {"narratives":[{k:p[k] for k in ("id","narrative","depth_note")} for p in result]}
    if task.startswith("STAGE 4"):
        return {"highlights":[{k:h[k] for k in ("text","paper_ids")} for h in result]}
    raise ValueError("Unknown checkpoint stage")

def checkpointed_response(ask,task,data,validate,label,checkpoint):
    if checkpoint is None or checkpoint.path is None:
        return validated_response(ask,task,data,validate,label)
    k=checkpoint.key(task,data)
    if k in checkpoint.entries:
        try:
            result=validate(checkpoint.entries[k])
        except (ValueError,KeyError,TypeError,IndexError,AttributeError):
            print(label+": invalid checkpoint entry; regenerating",flush=True)
        else:
            print(label+": resumed from validated checkpoint",flush=True)
            return result
    result=validated_response(ask,task,data,validate,label)
    checkpoint.store(k,checkpoint_payload(task,data,result))
    return result

def validated_response(ask,task,data,validate,label):
    correction=""
    for attempt in range(3):
        try:
            answer=ask(task+correction,data)
            return validate(answer)
        except ProviderFailure as e:
            if not e.retryable:
                raise ProviderFailure(label+":"+e.code) from None
            # Transport already retried three times; avoid multiplying API retries.
            raise ProviderFailure(label+":"+e.code, e.code in ("response-truncated","response-not-complete","empty-response","invalid-json","invalid-api-envelope")) from None
        except (ValueError,KeyError,TypeError,IndexError,AttributeError) as e:
            code=e.code if isinstance(e,EditorialValidation) else "schema-validation"
            pid=e.paper_id if isinstance(e,EditorialValidation) else None
            target=("; paper "+pid) if pid else ""
            print(f"{label}: {code}{target} (attempt {attempt+1}/3)",flush=True)
            if attempt==2:
                raise ProviderFailure(label+":"+code+(":"+pid if pid else ""),True) from None
            correction="\nVALIDATION REPAIR: Previous response failed "+code+target+". "+REPAIR_HINTS[code]+" Return the entire corrected batch, not only the failed entry. Preserve the original evidence and fixed IDs."
    raise ProviderFailure(label+":retry-exhausted")

def screen_chunk(rows,ask,start):
    label=f"records-{start+1}-{start+len(rows)}"
    data=[{k:p[k] for k in ("id","title","abstract","subjects","kind")} for p in rows]
    try:
        return validated_response(ask,BATCH_TASK,data,lambda answer:merge_decisions(rows,answer),label)
    except ProviderFailure as e:
        if not e.retryable or len(rows)==1:
            raise
        middle=len(rows)//2
        print(f"{label}: splitting into {middle} and {len(rows)-middle} records after validation failure",flush=True)
        return screen_chunk(rows[:middle],ask,start)+screen_chunk(rows[middle:],ask,start+middle)

def select_scope(rows, historical=False):
    """Always screen only aggregate astro-ph new and cross-listed records."""
    result = []
    for p in rows:
        memberships = p.get("listings")
        require(isinstance(memberships, list), "Missing official listing membership")
        aggregate = [x for x in memberships if x["category"] == "astro-ph"]
        if not aggregate:
            continue
        if historical:
            require(all(x["kind"] == "recent-list" for x in aggregate), "Invalid historical membership")
        elif not any(x["kind"] in ("new","cross-list") for x in aggregate):
            continue
        result.append(p)
    return result

SCREEN_TASK = """STAGE 1 SCREEN. For EVERY input ID, return JSON {"screening":[{"id":"exact ID","include":true,"topic_score":8,"novelty_score":7,"usefulness_score":8,"rationale":"one concise evidence-based sentence"}]}. For exclusions also return all scores and rationale. Do not write narratives. Use absolute rubric, not batch-relative scores."""
RANK_TASK = """STAGE 2 GLOBAL CALIBRATION. Review ALL screened records together, including initial exclusions; reassess borderline decisions using the actual abstract and rubric. Return JSON {"decisions":[{"id":"exact ID","include":false},{"id":"exact ID","include":true,"section":"exact allowed section","topics":["topic"],"topic_score":8,"novelty_score":7,"usefulness_score":8}]}. Exactly one decision per input ID. No narrative. No quota. Use absolute rubric."""
FEATURED_FRACTION = 0.05

def featured_count(n):
    return (n + 19) // 20

NARRATIVE_TARGETS = {"featured":(250,450,350),"high":(100,180,140),"standard":(50,100,75)}
def writing_input(p):
    lo,hi,target=NARRATIVE_TARGETS[p["editorial_tier"]]
    return {k:p[k] for k in ("id","title","abstract","section","topics","score","editorial_tier")}|{"recommended_words":[lo,hi],"target_words":target}

WRITE_TASK = """STAGE 3 WRITE. Apply the shared Stage 3 scientific narrative template independently to each input paper. Return JSON {"narratives":[{"id":"exact ID","narrative":"connected scientific prose","depth_note":""}]}. Each input includes editorial_tier, recommended_words and target_words. Aim near target_words, adjusting to available evidence; these are recommendations, not hard limits. The word count refers only to narrative prose. Use only the supplied abstract; never invent details or include the evidence note in the narrative. Prefer dollar-delimited math with properly escaped JSON backslashes. Optional depth_note may explain evidence-limited depth. Return every requested ID exactly once."""
HIGHLIGHT_TASK = """STAGE 4 HIGHLIGHTS. Return JSON {"highlights":[{"text":"5–15 word focused scientific highlight","paper_ids":["exact selected ID"]}]}. Normally 3–6 highlights, fewer if warranted. Use short topical phrases, not mini abstracts. No IDs in highlight text; no extra commentary."""
def score_values(d):
    scores={k:d[k] for k in ("topic_score","novelty_score","usefulness_score")}
    require(all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=10 for v in scores.values()),"Invalid editorial score")
    return scores

def exact_entries(value,field,rows):
    entries=value[field]
    require(isinstance(entries,list) and len(entries)==len(rows),"Incomplete stage inventory")
    expected={p["id"] for p in rows}
    require(all(isinstance(d,dict) and isinstance(d.get("id"),str) for d in entries),"Invalid stage entry")
    require({d["id"] for d in entries}==expected,"Wrong or duplicate stage IDs")
    return {d["id"]:d for d in entries}

def validate_screening(rows,answer):
    items=exact_entries(answer,"screening",rows)
    result=[]
    for p in rows:
        d=items[p["id"]]
        require(type(d["include"]) is bool and isinstance(d["rationale"],str) and 3<=len(d["rationale"].split())<=60,"Invalid screening rationale")
        result.append({"id":p["id"],"include":d["include"],"rationale":d["rationale"]}|score_values(d))
    return result

def stage_chunk(rows,ask,task,data,validate,label,checkpoint=None):
    try:
        return checkpointed_response(ask,task,data,lambda answer:validate(rows,answer),label,checkpoint)
    except ProviderFailure as e:
        if not e.retryable or len(rows)==1:
            raise
        mid=len(rows)//2
        print(f"{label}: splitting into {mid} and {len(rows)-mid} records",flush=True)
        return stage_chunk(rows[:mid],ask,task,data[:mid],validate,label+"-a",checkpoint)+stage_chunk(rows[mid:],ask,task,data[mid:],validate,label+"-b",checkpoint)

def write_chunk(rows,ask,data,label,checkpoint=None):
    """Keep validated papers; retry only missing or invalid narratives."""
    accepted={}
    pending=[]
    for p,item in zip(rows,data):
        k=checkpoint.key(WRITE_TASK,[item]) if checkpoint else None
        if checkpoint and k in checkpoint.entries:
            try:
                accepted[p["id"]]=validate_narratives([p],checkpoint.entries[k])[0]
                continue
            except (ValueError,KeyError,TypeError,IndexError,AttributeError):
                pass
        pending.append((p,item))

    def save(p,item,result):
        accepted[p["id"]]=result
        if checkpoint:
            checkpoint.store(checkpoint.key(WRITE_TASK,[item]),
                             checkpoint_payload(WRITE_TASK,[item],[result]))

    if len(pending)>1:
        try:
            answer=ask(WRITE_TASK,[item for p,item in pending])
            raw=answer["narratives"]
            require(isinstance(raw,list),"Invalid narrative list")
            expected={p["id"] for p,item in pending}
            entries={}
            duplicates=set()
            for entry in raw:
                if not isinstance(entry,dict) or not isinstance(entry.get("id"),str):
                    continue
                pid=entry["id"]
                if pid not in expected:
                    continue
                if pid in entries:
                    duplicates.add(pid)
                entries[pid]=entry
            for pid in duplicates:
                entries.pop(pid)
        except ProviderFailure as e:
            if not e.retryable or e.code not in ("response-truncated","response-not-complete","empty-response","invalid-json","invalid-api-envelope"):
                raise
            entries={}
        except (ValueError,KeyError,TypeError,IndexError,AttributeError):
            entries={}
        failed=[]
        for p,item in pending:
            try:
                result=validate_narratives([p],{"narratives":[entries.get(p["id"],{"id":p["id"]})]})[0]
            except EditorialValidation as e:
                print(f"{label}: {e.code}; paper {p['id']}; repairing individually",flush=True)
                failed.append((p,item,e.code))
            else:
                save(p,item,result)
        pending=[(p,item) for p,item,code in failed]
        hints={p["id"]:code for p,item,code in failed}
    else:
        hints={}
    for p,item in pending:
        code=hints.get(p["id"])
        def repair(task,items):
            if code and task==WRITE_TASK:
                task+="\nINITIAL VALIDATION REPAIR: "+code+". "+REPAIR_HINTS[code]
            return ask(task,items)
        result=validated_response(repair,WRITE_TASK,[item],
                                  lambda value:validate_narratives([p],value),
                                  label+"-"+p["id"])[0]
        save(p,item,result)
    return [accepted[p["id"]] for p in rows]

def global_rank(rows,answer):
    decisions=exact_entries(answer,"decisions",rows)
    papers=[]
    for p in rows:
        d=decisions[p["id"]]
        require(type(d["include"]) is bool,"Invalid inclusion")
        if not d["include"]:
            continue
        require(d["section"] in SECTIONS,"Invalid section")
        require(isinstance(d["topics"],list) and d["topics"] and all(isinstance(t,str) and t.strip() for t in d["topics"]),"Invalid topics")
        s=score_values(d)
        papers.append({k:p[k] for k in ("id","title","authors","abstract","source","kind")}|{"arxiv_comments":p.get("arxiv_comments")}|s|{"section":d["section"],"topics":d["topics"],"score":round(.6*s["topic_score"]+.1*s["novelty_score"]+.1*s["usefulness_score"]+1,2)})
    papers.sort(key=lambda p:(-p["score"],canonical(p["id"])))
    n_featured=featured_count(len(papers))
    for i,p in enumerate(papers):
        p["editorial_tier"]="featured" if i<n_featured else "high" if p["score"]>=7.5 else "standard"
    return papers

def math_delimited(text):
    # Heuristic for generated prose only; original metadata is never changed.
    prose=re.sub(r"\$\$[\s\S]*?\$\$|\$[^$\n]+\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]","",text)
    return "$" not in prose and not re.search(r"\\[A-Za-z]+|(?<![\w])(?:[A-Za-z][A-Za-z0-9]*)_[A-Za-z0-9]+",prose)

def validate_narratives(rows,answer):
    try:
        entries=exact_entries(answer,"narratives",rows)
    except (ValueError,KeyError,TypeError,IndexError,AttributeError):
        raise EditorialValidation("stage-inventory") from None
    result=[]
    for p in rows:
        pid=p["id"]
        d=entries[pid]
        story=d.get("narrative")
        checked(isinstance(story,str) and bool(story.strip()),"missing-narrative",pid)
        story=story.replace("\r\n","\n").replace("\r","\n").strip()
        checked(not re.fullmatch(r"(?:n/?a|none|null|tbd|todo|placeholder|no (?:summary|narrative)(?: available)?|\.{3}|…)[.!\s]*",story,re.I),"missing-narrative",pid)
        note=d.get("depth_note","")
        if not isinstance(note,str):
            note=""
        note=note.strip()[:500]
        result.append(p|{"narrative":story,"summary":story,"evidence_level":EVIDENCE,"depth_note":note})
    return result

def narrative_diagnostics(papers):
    """Measure final accepted narratives once, including restored checkpoints."""
    by_tier={}
    advisories={"math_delimiters":0,"missing_depth_note":0,"paragraph_structure":0}
    for tier,(lo,hi,target) in NARRATIVE_TARGETS.items():
        group=[p for p in papers if p["editorial_tier"]==tier]
        counts=[len(p["narrative"].split()) for p in group]
        by_tier[tier]={"count":len(group),"recommended_words":[lo,hi],"target_words":target,
                       "min_words":min(counts) if counts else None,
                       "median_words":statistics.median(counts) if counts else None,
                       "max_words":max(counts) if counts else None,
                       "below_range":sum(n<lo for n in counts),
                       "within_range":sum(lo<=n<=hi for n in counts),
                       "above_range":sum(n>hi for n in counts)}
        for p,n in zip(group,counts):
            story=p["narrative"]
            advisories["math_delimiters"]+=int(not math_delimited(story))
            advisories["missing_depth_note"]+=int(tier!="standard" and n<lo and not p.get("depth_note","").strip())
            advisories["paragraph_structure"]+=int(tier!="standard" and n>=lo and len(re.split(r"\n\s*\n",story))<2)
    return {"accepted_narratives":len(papers),"tiers":by_tier,"advisories":advisories,
            "word_count_method":"whitespace-separated narrative words"}

def concise_highlights(value,papers):
    h=validate_highlights(value,papers)
    checked(all(5<=len(x["text"].split())<=15 and math_delimited(x["text"]) and not re.search(r"\b\d{4}\.\d{4,5}\b",x["text"]) for x in h),"highlight-format")
    return h


def generate(root,date,model,ask,checkpoint_path=None):
    scope="standard"
    m,all_rows=load_batch(root,date)
    historical=m.get("coverage_mode")=="historical-recent"
    rows=select_scope(all_rows,historical)
    for p in rows:
        p["kind"]=next(x["kind"] for x in p["listings"] if x["category"]=="astro-ph" and (historical or x["kind"] in ("new","cross-list")))
    print(f"Screening scope: {scope}; {len(rows)}/{len(all_rows)} collected records selected for screening",flush=True)
    checkpoint=Checkpoint(checkpoint_path,{"version":1,"date":date,"model":model,"contract":contract_hash(),"implementation":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"input":stable_hash([m,all_rows])})
    screened=[]
    for start in range(0,len(rows),12):
        chunk=rows[start:start+12]
        data=[{k:p[k] for k in ("id","title","abstract","subjects","kind")} for p in chunk]
        screened.extend(stage_chunk(chunk,ask,SCREEN_TASK,data,validate_screening,f"screen-{start+1}-{start+len(chunk)}",checkpoint))
        print(f"Screened {min(start+12,len(rows))}/{len(rows)} records",flush=True)
    initial={p["id"]:p for p in screened}
    # One global calibration includes initial exclusions as well as candidates.
    rank_data=[{k:p[k] for k in ("id","title","abstract","subjects","kind")}|{"initial":initial[p["id"]]} for p in rows]
    ranked=checkpointed_response(ask,RANK_TASK,rank_data,lambda answer:global_rank(rows,answer),"global-ranking",checkpoint) if rows else []
    print(f"Globally ranked {len(ranked)} selected papers",flush=True)
    selected=[]
    for start in range(0,len(ranked),3):
        chunk=ranked[start:start+3]
        data=[writing_input(p) for p in chunk]
        selected.extend(write_chunk(chunk,ask,data,f"write-{start+1}-{start+len(chunk)}",checkpoint))
        print(f"Written {min(start+3,len(ranked))}/{len(ranked)} narratives",flush=True)
    diagnostics=narrative_diagnostics(selected)
    print("Editorial diagnostics: "+json.dumps(diagnostics,sort_keys=True),flush=True)
    highlights=checkpointed_response(ask,HIGHLIGHT_TASK,[{k:p[k] for k in ("id","title","narrative","score")} for p in selected],lambda answer:concise_highlights(answer,selected),"highlights",checkpoint) if selected else []
    limitation=m.get("coverage_limitation","") if historical else ""
    return {"date":date,"source":"https://arxiv.org/list/astro-ph/"+("recent" if historical else "new"),"provider":"deepseek","model":model,"alternative":True,"coverage":{"scope":scope,"collected_records":len(all_rows),"excluded_by_scope":len(all_rows)-len(rows),"mode":"historical-recent" if historical else "archived-announcement","limitation":limitation,"screened_records":len(rows),"collection_scope":"astro-ph-only","editorial_version":"1.0","editorial_sha256":contract_hash(),"editorial_diagnostics":diagnostics,"featured_fraction":FEATURED_FRACTION,"featured_count":featured_count(len(selected)),"deepseek_stage_settings":{stage:stage_api_settings(task) for stage,task in (("screening",SCREEN_TASK),("ranking",RANK_TASK),("writing",WRITE_TASK),("highlights",HIGHLIGHT_TASK))},"method":"Verified official abstracts; complete screening, global calibration, tiered writing and concise linked highlights. No full-text review."},"summary":f"{len(rows)} of {len(all_rows)} collected records screened; {len(selected)} relevant papers selected."+((" "+limitation) if historical else ""),"highlights":highlights,"ranking_method":"Shared editorial rubric; 60% topic, 10% novelty, 10% usefulness, 20% neutral author prior; no numerical embeddings or private feedback supplied.","top_recommendations":[p["id"] for p in selected[:featured_count(len(selected))]],"papers":selected}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--date",required=True)
    parser.add_argument("--model",choices=MODELS,default="deepseek-flash")
    parser.add_argument("--ingest-root",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--checkpoint",type=Path)
    args=parser.parse_args()
    key=os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        parser.error("Configure DEEPSEEK_API_KEY as an Actions secret")
    try:
        result=generate(args.ingest_root,args.date,args.model,lambda task,data:call_api(args.model,key,task,data),checkpoint_path=args.checkpoint)
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    except ProviderFailure as e:
        raise SystemExit("Alternative generation failed: "+e.code+". No report published.") from None
    except (ValueError,RuntimeError,KeyError,TypeError,FileNotFoundError) as e:
        # Do not print model response bodies, secrets, or arbitrary exception details.
        raise SystemExit("Alternative generation failed; verify dated ingestion, API access and JSON schema. No report published.") from None
if __name__=="__main__":
    main()
