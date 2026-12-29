"""Read latest owner-only feedback from a PRIVATE GitHub issue.

Supports either:
- `gh` CLI (default when authenticated, e.g. Antigravity GitHub plugin), or
- `GH_TOKEN` environment variable via direct GitHub REST API.

Usage:
  python3 feedback.py config.json votes.json follows.json
Outputs are private; never commit them to the public repository.
"""
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from rank import key, pid


def _gh_api(path):
    token = os.environ.get("GH_TOKEN")
    if token:
        req = urllib.request.Request(
            "https://api.github.com" + path,
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "astro-ph-digest-feedback",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    if not shutil.which("gh"):
        raise RuntimeError("Neither GH_TOKEN nor gh CLI is available")
    out = subprocess.check_output(
        ["gh", "api", path.lstrip("/")],
        text=True,
        stderr=subprocess.PIPE,
    )
    return json.loads(out)


def load(cfg, api_get=None):
    getter = api_get or _gh_api
    repo = cfg["feedbackRepo"]
    issue = cfg["feedbackIssue"]
    if not repo or not issue:
        raise ValueError("Private feedback store not configured")
    repo_meta = getter("/repos/" + repo)
    if repo_meta.get("private") is not True:
        raise ValueError("Feedback repo must be private")
    votes = {}
    follows = {}
    page = 1
    while True:
        comments = getter(f"/repos/{repo}/issues/{issue}/comments?per_page=100&page={page}")
        for c in comments:
            if key(c.get("user", {}).get("login", "")) != key(cfg["owner"]):
                continue
            try:
                x = json.loads(c.get("body", ""))
            except (ValueError, TypeError):
                continue
            if not isinstance(x, dict):
                continue
            if (
                x.get("type") == "astro-feedback-v1"
                and type(x.get("vote")) is int
                and x["vote"] in (-1, 0, 1)
                and isinstance(x.get("arxiv_id"), str)
            ):
                votes[pid(x["arxiv_id"])] = x["vote"]
            if (
                x.get("type") == "astro-follow-v1"
                and isinstance(x.get("author"), str)
                and type(x.get("follow")) is bool
            ):
                follows[key(x["author"])] = x["follow"]
        if len(comments) < 100:
            break
        page += 1
    return votes, sorted(k for k, v in follows.items() if v)


if __name__ == "__main__":
    votes, follows = load(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    Path(sys.argv[2]).write_text(json.dumps(votes), encoding="utf-8")
    Path(sys.argv[3]).write_text(json.dumps(follows), encoding="utf-8")
