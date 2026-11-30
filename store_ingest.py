"""Store a validated official batch in a separate Git worktree (no branch switch)."""
import datetime as dt
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def git(*args, cwd):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def verified_manifest(root, path):
    m=json.loads(path.read_text(encoding="utf-8"))
    day=m["date"]
    if dt.date.fromisoformat(day).isoformat()!=day or m["source_policy"]!="official arXiv only" or m.get("complete_astro_ph") is not True:
        raise ValueError("Unverified ingestion manifest")
    files=m["files"]
    if not isinstance(files,list) or not files or len(set(files))!=len(files):
        raise ValueError("Invalid chunk inventory")
    ids=set()
    for name in files:
        if not re.fullmatch(r"ingest/"+re.escape(day)+r"/papers-\d+\.jsonl",name):
            raise ValueError("Unexpected chunk path")
        for line in (root/name).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            p=json.loads(line)
            pid=p["id"]
            if pid in ids or p["source"]!="https://arxiv.org/abs/"+pid or not all(p.get(k) for k in ("title","authors","abstract","subjects")):
                raise ValueError("Invalid official paper metadata")
            ids.add(pid)
    if len(ids)!=m["paper_count"] or not ids:
        raise ValueError("Chunk count mismatch")
    if m!=json.loads((root/"ingest"/day/"manifest.json").read_text(encoding="utf-8")):
        raise ValueError("Latest and dated manifests differ")
    return m


def store(root):
    root=Path(root).resolve()
    m=verified_manifest(root,root/"ingest/latest.json")
    day=m["date"]
    git("fetch","origin","refs/heads/arxiv-ingest",cwd=root)
    with tempfile.TemporaryDirectory(prefix="arxiv-archive-") as temp:
        archive=Path(temp)/"checkout"
        git("worktree","add","--detach",str(archive),"FETCH_HEAD",cwd=root)
        try:
            previous=verified_manifest(archive,archive/"ingest/latest.json")
            if day<=previous["date"]:
                print(f"Already archived or older announcement: {day}; retaining {previous['date']}.",flush=True)
                return
            dest=archive/"ingest"/day
            if dest.exists():
                raise ValueError("Dated archive already exists unexpectedly; refusing overwrite")
            dest.mkdir()
            shutil.copy2(root/"ingest"/day/"manifest.json",dest/"manifest.json")
            for name in m["files"]:
                shutil.copy2(root/name,archive/name)
            shutil.copy2(root/"ingest/latest.json",archive/"ingest/latest.json")
            verified_manifest(archive,archive/"ingest/latest.json")
            git("add","--","ingest",cwd=archive)
            git("-c","user.name=github-actions[bot]","-c","user.email=41898282+github-actions[bot]@users.noreply.github.com","commit","-m","Collect official arXiv announcement metadata",cwd=archive)
            git("push","origin","HEAD:refs/heads/arxiv-ingest",cwd=archive)
            remote=git("ls-remote","origin","refs/heads/arxiv-ingest",cwd=archive).split()[0]
            if remote!=git("rev-parse","HEAD",cwd=archive):
                raise ValueError("Remote ingestion commit verification failed")
            print(f"Verified remote ingestion commit {remote} for {day}",flush=True)
        finally:
            # Only remove the isolated temporary worktree, never the collector checkout.
            git("worktree","remove","--force",str(archive),cwd=root)


if __name__=="__main__":
    store(Path.cwd())
