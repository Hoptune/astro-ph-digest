"""Read latest owner-only feedback from a PRIVATE GitHub issue.
Usage: GH_TOKEN=... python feedback.py config.json votes.json follows.json
Use a token scoped exclusively to the private feedback repo. Outputs are private."""
import os, json, sys, urllib.request
from pathlib import Path
from rank import pid,key
def get(path):
    req=urllib.request.Request("https://api.github.com"+path,headers={"Authorization":"Bearer "+os.environ["GH_TOKEN"],"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"})
    with urllib.request.urlopen(req,timeout=30) as r:return json.load(r)
def load(cfg):
    repo=cfg["feedbackRepo"];issue=cfg["feedbackIssue"]
    if not repo or not issue:raise ValueError("Private feedback store not configured")
    if not get("/repos/"+repo)["private"]:raise ValueError("Feedback repo must be private")
    votes={};follows={};page=1
    while True:
        comments=get(f"/repos/{repo}/issues/{issue}/comments?per_page=100&page={page}")
        for c in comments:
            if key(c["user"]["login"])!=key(cfg["owner"]):continue
            try:x=json.loads(c["body"])
            except (ValueError,TypeError):continue
            if not isinstance(x,dict):continue
            if x.get("type")=="astro-feedback-v1" and type(x.get("vote")) is int and x["vote"] in (-1,0,1) and isinstance(x.get("arxiv_id"),str):votes[pid(x["arxiv_id"])]=x["vote"]
            if x.get("type")=="astro-follow-v1" and isinstance(x.get("author"),str) and type(x.get("follow")) is bool:follows[key(x["author"])]=x["follow"]
        if len(comments)<100:break
        page+=1
    return votes,sorted(k for k,v in follows.items() if v)
if __name__=="__main__":
    votes,follows=load(json.loads(Path(sys.argv[1]).read_text()))
    Path(sys.argv[2]).write_text(json.dumps(votes))
    Path(sys.argv[3]).write_text(json.dumps(follows))
