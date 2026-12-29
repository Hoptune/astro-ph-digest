"""Deterministic local CLI helpers for the Antigravity astro-ph daily digest workflow.

Uses Python 3.12 stdlib plus optional `gh` and `gdrive` CLIs (zero external pip
dependencies required). Never commits private feedback or caches to the public repo.
"""
import argparse
import datetime as dt
import json
import math
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from deepseek_digest import (
    CATEGORIES,
    EDITORIAL_VERSION,
    FEATURED_FRACTION,
    ID,
    NARRATIVE_TARGETS,
    SECTIONS,
    canonical,
    concise_highlights,
    contract_hash,
    featured_count,
    narrative_diagnostics,
    require,
    score_values,
    select_scope,
)
import feedback as feedback_mod
import rank as rank_mod

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_DRIVE_FOLDER_ID = "10ffquPuODNrQGo_r8zOxdmUZtDBeFWQa"


def _git(*args, cwd=REPO_ROOT):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def _gdrive(*args):
    if not shutil.which("gdrive"):
        raise RuntimeError("gdrive CLI not available")
    out = subprocess.check_output(["gdrive", *args], text=True, stderr=subprocess.PIPE)
    return out.strip()


def _drive_ls(folder_id):
    raw = _gdrive("readonly", "ls", folder_id, "--max", "200", "--json")
    data = json.loads(raw) if raw else []
    if isinstance(data, dict):
        return data.get("files", [])
    return data if isinstance(data, list) else []


def _drive_find_or_mkdir(parent_id, name):
    for item in _drive_ls(parent_id):
        if item.get("name") == name and item.get("mimeType") == "application/vnd.google-apps.folder":
            return item["id"]
    raw = _gdrive("mutate", "mkdir", name, "--parent", parent_id, "--json")
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("id"):
            return data["id"]
    except ValueError:
        pass
    for item in _drive_ls(parent_id):
        if item.get("name") == name and item.get("mimeType") == "application/vnd.google-apps.folder":
            return item["id"]
    raise RuntimeError(f"Failed to create Drive folder {name}")


def _drive_upsert_file(parent_id, local_path, remote_name=None):
    local_path = Path(local_path)
    target_name = remote_name or local_path.name
    existing = next((x for x in _drive_ls(parent_id) if x.get("name") == target_name), None)
    if existing:
        _gdrive("mutate", "update", existing["id"], str(local_path))
        return existing["id"]
    upload_path = local_path
    staged = None
    if local_path.name != target_name:
        staged = local_path.parent / target_name
        shutil.copy2(local_path, staged)
        upload_path = staged
    try:
        raw = _gdrive("mutate", "upload", str(upload_path), "--parent", parent_id, "--json")
        try:
            data = json.loads(raw)
            return data.get("id") if isinstance(data, dict) else None
        except ValueError:
            return None
    finally:
        if staged is not None and staged.exists():
            staged.unlink()


def _drive_download_if_exists(parent_id, name, dest):
    for item in _drive_ls(parent_id):
        if item.get("name") == name:
            _gdrive("readonly", "download", item["id"], "--out", str(dest))
            return True
    return False


def cmd_status(args):
    if not args.no_fetch:
        try:
            _git("fetch", "origin", "refs/heads/arxiv-ingest:refs/remotes/origin/arxiv-ingest")
        except subprocess.CalledProcessError:
            pass
    ag_idx_path = REPO_ROOT / "reports/antigravity/index.json"
    ag_idx = json.loads(ag_idx_path.read_text(encoding="utf-8")) if ag_idx_path.is_file() else {"dates": []}
    ag_indexed = sorted(set(ag_idx.get("dates", [])), reverse=True)
    ag_files = {p.stem for p in (REPO_ROOT / "reports/antigravity").glob("????-??-??.json")} if (REPO_ROOT / "reports/antigravity").is_dir() else set()
    known_ag = set(ag_indexed) | ag_files

    reports_idx = json.loads((REPO_ROOT / "reports/index.json").read_text(encoding="utf-8"))
    legacy_indexed = sorted(set(reports_idx.get("dates", [])), reverse=True)

    ingest_dates = []
    try:
        tree = _git("ls-tree", "-r", "--name-only", "origin/arxiv-ingest", "ingest")
        for line in tree.splitlines():
            m = re.fullmatch(r"ingest/(\d{4}-\d{2}-\d{2})/manifest\.json", line.strip())
            if m:
                ingest_dates.append(m.group(1))
    except subprocess.CalledProcessError:
        pass
    ingest_dates = sorted(set(ingest_dates))
    unindexed_ingest = [d for d in ingest_dates if d not in known_ag]

    daily_dates = []
    daily_idx_path = REPO_ROOT / "daily/index.json"
    if daily_idx_path.is_file():
        daily_dates = sorted(set(json.loads(daily_idx_path.read_text(encoding="utf-8")).get("dates", [])))
    daily_only_unindexed = [d for d in daily_dates if d not in known_ag and d not in set(ingest_dates)]

    out = {
        "latest_antigravity_report": ag_indexed[0] if ag_indexed else None,
        "antigravity_count": len(ag_indexed),
        "latest_legacy_report": legacy_indexed[0] if legacy_indexed else None,
        "legacy_count": len(legacy_indexed),
        "latest_arxiv_ingest": ingest_dates[-1] if ingest_dates else None,
        "unindexed_arxiv_ingest_dates": unindexed_ingest,
        "daily_only_unindexed_dates": daily_only_unindexed,
    }
    print(json.dumps(out, indent=2))


def _load_ingest_from_git(date):
    ref = "origin/arxiv-ingest"
    manifest_raw = _git("show", f"{ref}:ingest/{date}/manifest.json")
    m = json.loads(manifest_raw)
    require(m.get("date") == date and m.get("source_policy") == "official arXiv only", "Unverified manifest")
    require(m.get("complete_astro_ph") is True, "Incomplete archived announcement")
    require(CATEGORIES <= {x["category"] for x in m.get("listings", []) if x.get("url", "").startswith("https://arxiv.org/list/")}, "Incomplete astro-ph listings")
    rows = []
    files = m.get("files", [])
    require(isinstance(files, list) and files and len(set(files)) == len(files), "Invalid chunk list")
    for rel in files:
        require(re.fullmatch(r"ingest/" + re.escape(date) + r"/papers-\d+\.jsonl", rel), "Unexpected chunk path")
        chunk_raw = _git("show", f"{ref}:{rel}")
        rows.extend(json.loads(line) for line in chunk_raw.splitlines() if line.strip())
    require(len(rows) == m["paper_count"] > 0, "Manifest paper_count mismatch")
    seen = set()
    for p in rows:
        pid = p["id"]
        require(isinstance(pid, str) and ID.fullmatch(pid) and canonical(pid) not in seen, f"Invalid or duplicate ID {pid}")
        seen.add(canonical(pid))
        require(p.get("source") == "https://arxiv.org/abs/" + pid, f"Invalid official source for {pid}")
        require(all(isinstance(p.get(k), str) and p[k].strip() for k in ("title", "abstract")), f"Missing metadata for {pid}")
        require(isinstance(p.get("authors"), list) and p["authors"], f"Missing authors for {pid}")
    astro_rows = [p for p in rows if any(x.get("category") in CATEGORIES for x in p.get("listings", []))]
    in_scope = select_scope(astro_rows, historical=False)
    for p in in_scope:
        p["kind"] = next(x["kind"] for x in p["listings"] if x["category"] == "astro-ph" and x["kind"] in ("new", "cross-list"))
    meta = {
        "date": date,
        "source": "https://arxiv.org/list/astro-ph/new",
        "mode": "archived-announcement",
        "limitation": "",
        "collected_records": len(astro_rows),
        "screened_records": len(in_scope),
        "excluded_by_scope": len(astro_rows) - len(in_scope),
    }
    return meta, in_scope


def _load_daily_fallback(date):
    path = REPO_ROOT / "daily" / f"{date}.json"
    require(path.is_file(), f"No verified ingest or daily file for {date}")
    data = json.loads(path.read_text(encoding="utf-8"))
    require(data.get("date") == date and data.get("provider") == "arxiv", "Unverified daily file")
    papers = data.get("papers", [])
    require(isinstance(papers, list) and papers, "Empty daily listing")
    in_scope = []
    seen = set()
    for p in papers:
        pid = p["id"]
        require(isinstance(pid, str) and ID.fullmatch(pid) and canonical(pid) not in seen, f"Invalid or duplicate ID {pid}")
        seen.add(canonical(pid))
        require(isinstance(p.get("title"), str) and p["title"].strip(), f"Missing title for {pid}")
        require(isinstance(p.get("abstract"), str) and p["abstract"].strip(), f"Missing abstract for {pid}")
        require(isinstance(p.get("authors"), list) and p["authors"], f"Missing authors for {pid}")
        in_scope.append({
            "id": pid,
            "title": p["title"],
            "authors": p["authors"],
            "abstract": p["abstract"],
            "subjects": p.get("subjects", ""),
            "arxiv_comments": p.get("arxiv_comments", ""),
            "kind": p.get("kind", "new"),
            "source": f"https://arxiv.org/abs/{pid}",
        })
    historical = bool(data.get("historical"))
    meta = {
        "date": date,
        "source": "https://arxiv.org/list/astro-ph/" + ("recent" if historical else "new"),
        "mode": "historical-recent" if historical else "archived-daily-listing",
        "limitation": "Derived from the verified official astro-ph daily listing (new + cross-lists; replacements excluded)." if not historical else "Recovered from the dated official astro-ph recent listing with abstracts retrieved from arXiv; cross-list/version history may differ from the original announcement.",
        "collected_records": len(in_scope),
        "screened_records": len(in_scope),
        "excluded_by_scope": 0,
    }
    return meta, in_scope


def _build_history(exclude_date):
    by_id = {}
    for folder in ("daily", "reports", "reports/antigravity"):
        base = REPO_ROOT / folder
        if not base.is_dir():
            continue
        for p in sorted(base.glob("????-??-??.json")):
            if p.stem == exclude_date:
                continue
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            for item in doc.get("papers", []):
                cid = canonical(str(item.get("id", "")))
                if not cid:
                    continue
                if item.get("title") and item.get("abstract") and item.get("authors"):
                    by_id[cid] = {
                        "id": item["id"],
                        "title": item["title"],
                        "abstract": item["abstract"],
                        "authors": item["authors"],
                    }
    return list(by_id.values())


def cmd_prepare(args):
    date = args.date
    require(dt.date.fromisoformat(date).isoformat() == date, "Use YYYY-MM-DD")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if not args.no_fetch:
        try:
            _git("fetch", "origin", "refs/heads/arxiv-ingest:refs/remotes/origin/arxiv-ingest")
        except subprocess.CalledProcessError:
            pass

    meta, in_scope = None, None
    if args.source in ("auto", "ingest"):
        try:
            meta, in_scope = _load_ingest_from_git(date)
        except Exception as exc:
            if args.source == "ingest":
                raise
            print(f"Note: arxiv-ingest lacks {date} ({exc}); checking verified daily/ fallback.", flush=True)
    if meta is None:
        meta, in_scope = _load_daily_fallback(date)

    # Fetch private feedback (never commit to repo; store only in scratch out dir).
    cfg = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
    votes, follows, fb_source = {}, [], "none"
    try:
        votes, follows = feedback_mod.load(cfg)
        fb_source = "github-private-issue"
    except Exception as exc:
        print(f"Private GitHub feedback unavailable ({type(exc).__name__}); checking Drive snapshot.", flush=True)
        if not args.no_drive and args.drive_folder:
            try:
                state_id = _drive_find_or_mkdir(args.drive_folder, "state")
                snap_path = out / "feedback_snapshot.json"
                if _drive_download_if_exists(state_id, "feedback_snapshot.json", snap_path):
                    snap = json.loads(snap_path.read_text(encoding="utf-8"))
                    votes = snap.get("votes", {})
                    follows = snap.get("follows", [])
                    fb_source = "drive-snapshot"
            except Exception:
                pass

    (out / "private_feedback.json").write_text(
        json.dumps({"votes": votes, "follows": follows, "source": fb_source}, indent=2) + "\n",
        encoding="utf-8",
    )

    # Pull persistent SPECTER2 embedding cache from Drive if available.
    emb_cache_status = "none"
    if not args.no_drive and args.drive_folder:
        try:
            state_id = _drive_find_or_mkdir(args.drive_folder, "state")
            if _drive_download_if_exists(state_id, "embeddings_cache.json", out / "embeddings_cache.json"):
                emb_cache_status = "loaded-from-drive"
        except Exception:
            emb_cache_status = "drive-unavailable"

    history = _build_history(date)
    (out / "history.json").write_text(json.dumps(history, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "in_scope.json").write_text(json.dumps(in_scope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    meta["feedback_summary"] = {
        "source": fb_source,
        "active_votes": sum(1 for v in votes.values() if v in (-1, 1)),
        "followed_authors": len(follows),
    }
    meta["embeddings_cache"] = emb_cache_status
    meta["history_papers"] = len(history)
    (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(meta, indent=2))


def cmd_rerank(args):
    work = Path(args.work_dir)
    in_scope = json.loads((work / "in_scope.json").read_text(encoding="utf-8"))
    decisions_doc = json.loads(Path(args.decisions).read_text(encoding="utf-8"))
    decisions = decisions_doc["decisions"] if isinstance(decisions_doc, dict) else decisions_doc
    require(isinstance(decisions, list) and len(decisions) == len(in_scope), "Decisions must cover every in-scope paper exactly once")

    lookup = {p["id"]: p for p in in_scope}
    seen = set()
    selected = []
    for d in decisions:
        pid = d["id"]
        require(pid in lookup and pid not in seen and type(d.get("include")) is bool, f"Invalid decision for {pid}")
        seen.add(pid)
        if not d["include"]:
            continue
        require(d.get("section") in SECTIONS, f"Invalid section for {pid}")
        topics = d.get("topics")
        require(isinstance(topics, list) and topics and all(isinstance(t, str) and t.strip() for t in topics), f"Invalid topics for {pid}")
        scores = score_values(d)
        orig = lookup[pid]
        row = {
            "id": orig["id"],
            "title": orig["title"],
            "authors": orig["authors"],
            "abstract": orig["abstract"],
            "arxiv_comments": orig.get("arxiv_comments"),
            "source": orig["source"],
            "kind": orig.get("kind", "new"),
            "section": d["section"],
            "topics": topics,
            **scores,
        }
        selected.append(row)

    fb = json.loads((work / "private_feedback.json").read_text(encoding="utf-8"))
    history = json.loads((work / "history.json").read_text(encoding="utf-8"))
    cache_path = work / "embeddings_cache.json"
    report = {"papers": selected}
    ranked = rank_mod.rerank(
        report,
        history,
        fb.get("votes", {}),
        fb.get("follows", []),
        cache_path=cache_path,
        allow_model_load=not args.no_embeddings,
    )
    for p in ranked["papers"]:
        lo, hi, target = NARRATIVE_TARGETS[p["editorial_tier"]]
        p["recommended_words"] = [lo, hi]
        p["target_words"] = target
    Path(args.out).write_text(json.dumps(ranked, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    featured = [p for p in ranked["papers"] if p["editorial_tier"] == "featured"]
    summary = {
        "selected_count": len(ranked["papers"]),
        "featured_count": len(featured),
        "high_count": sum(1 for p in ranked["papers"] if p["editorial_tier"] == "high"),
        "standard_count": sum(1 for p in ranked["papers"] if p["editorial_tier"] == "standard"),
        "ranking_method": ranked["ranking_method"],
        "featured_papers": [
            {
                "id": p["id"],
                "score": p["score"],
                "section": p["section"],
                "title": p["title"],
                "html_url": f"https://arxiv.org/html/{canonical(p['id'])}",
                "pdf_url": f"https://arxiv.org/pdf/{canonical(p['id'])}.pdf",
            }
            for p in featured
        ],
    }
    print(json.dumps(summary, indent=2))


def cmd_fetch_fulltext(args):
    ranked = json.loads(Path(args.ranked).read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    featured = [p for p in ranked.get("papers", []) if p.get("editorial_tier") == "featured"]
    results = []
    for p in featured:
        cid = canonical(p["id"])
        html_url = f"https://arxiv.org/html/{cid}"
        pdf_url = f"https://arxiv.org/pdf/{cid}.pdf"
        entry = {"id": p["id"], "html_url": html_url, "pdf_url": pdf_url, "html_path": None, "pdf_path": None, "status": "browse-required"}
        for kind, url, ext in (("html", html_url, "html"), ("pdf", pdf_url, "pdf")):
            try:
                if urlparse(url).hostname != "arxiv.org":
                    raise ValueError("Non-official host")
                req = urllib.request.Request(url, headers={"User-Agent": "astro-ph-digest/2.0 (academic literature digest)"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    if urlparse(resp.geturl()).hostname not in ("arxiv.org", "export.arxiv.org"):
                        raise ValueError("Non-official redirect")
                    raw = resp.read()
                dest = out_dir / f"{cid}.{ext}"
                dest.write_bytes(raw)
                entry[f"{kind}_path"] = str(dest)
                entry["status"] = "downloaded"
                time.sleep(3)
            except Exception as exc:
                entry[f"{kind}_error"] = type(exc).__name__
        results.append(entry)
    manifest = out_dir / "fulltext_manifest.json"
    manifest.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


def validate_canonical_report(meta, in_scope, report):
    require(report.get("date") == meta["date"], "Report date mismatch")
    require(report.get("provider") == "antigravity", "Canonical new reports must set provider='antigravity'")
    require(report.get("source") in ("https://arxiv.org/list/astro-ph/new", "https://arxiv.org/list/astro-ph/recent"), "Invalid official report source")
    require(isinstance(report.get("summary"), str) and report["summary"].strip(), "Missing summary")
    require(isinstance(report.get("ranking_method"), str) and report["ranking_method"].strip(), "Missing ranking_method")

    lookup = {canonical(p["id"]): p for p in in_scope}
    papers = report.get("papers")
    require(isinstance(papers, list) and len(papers) <= len(in_scope), "Invalid papers list")
    seen = set()
    for p in papers:
        pid = p.get("id")
        require(isinstance(pid, str) and ID.fullmatch(pid), f"Invalid ID {pid}")
        cid = canonical(pid)
        require(cid in lookup and cid not in seen, f"Unknown or duplicate ID {pid}")
        seen.add(cid)
        orig = lookup[cid]
        require(p.get("title") == orig["title"], f"Title altered for {pid}")
        require(p.get("authors") == orig["authors"], f"Authors altered for {pid}")
        require(p.get("abstract") == orig["abstract"], f"Abstract altered for {pid}")
        require(p.get("arxiv_comments") == orig.get("arxiv_comments"), f"arxiv_comments altered for {pid}")
        require(p.get("source") == orig["source"], f"Source URL altered for {pid}")
        require(p.get("section") in SECTIONS, f"Invalid section for {pid}")
        require(isinstance(p.get("topics"), list) and p["topics"] and all(isinstance(t, str) and t.strip() for t in p["topics"]), f"Invalid topics for {pid}")
        score_values(p)
        require(type(p.get("score")) in (int, float) and math.isfinite(p["score"]) and 0 <= p["score"] <= 10, f"Invalid score for {pid}")
        story = p.get("narrative")
        require(isinstance(story, str) and story.strip(), f"Empty narrative for {pid}")
        require(not re.fullmatch(r"(?:n/?a|none|null|tbd|todo|placeholder|no (?:summary|narrative)(?: available)?|\.{3}|…)[.!\s]*", story.strip(), re.I), f"Placeholder narrative for {pid}")
        require(isinstance(p.get("evidence_level"), str) and p["evidence_level"].strip(), f"Missing evidence_level for {pid}")

    require(papers == sorted(papers, key=lambda p: (-p["score"], canonical(p["id"]))), "Papers not deterministically sorted by (-score, canonical_id)")
    n_feat = featured_count(len(papers))
    require(report.get("top_recommendations") == [p["id"] for p in papers[:n_feat]], "top_recommendations mismatch with top 5% featured papers")
    for i, p in enumerate(papers):
        expected_tier = "featured" if i < n_feat else "high" if p["score"] >= 7.5 else "standard"
        require(p.get("editorial_tier") == expected_tier, f"Tier mismatch for {p['id']}: expected {expected_tier}")

    concise_highlights(report, papers)
    cov = report.get("coverage")
    require(isinstance(cov, dict), "Missing coverage object")
    require(cov.get("editorial_version") == EDITORIAL_VERSION, f"Expected editorial_version={EDITORIAL_VERSION}")
    require(cov.get("editorial_sha256") == contract_hash(), "editorial_sha256 mismatch with PROJECT_SPEC.md")
    require(cov.get("featured_fraction") == FEATURED_FRACTION and cov.get("featured_count") == n_feat, "Invalid featured_fraction/featured_count")
    require(cov.get("screened_records") == meta["screened_records"], "screened_records mismatch")
    diagnostics = narrative_diagnostics(papers)
    return diagnostics


def cmd_validate(args):
    work = Path(args.work_dir)
    meta = json.loads((work / "meta.json").read_text(encoding="utf-8"))
    in_scope = json.loads((work / "in_scope.json").read_text(encoding="utf-8"))
    report_path = Path(args.report)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if args.stamp_diagnostics:
        report.setdefault("coverage", {})
        report["coverage"]["editorial_version"] = EDITORIAL_VERSION
        report["coverage"]["editorial_sha256"] = contract_hash()
        report["coverage"]["featured_fraction"] = FEATURED_FRACTION
        report["coverage"]["featured_count"] = featured_count(len(report.get("papers", [])))
        report["coverage"]["editorial_diagnostics"] = narrative_diagnostics(report.get("papers", []))
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    diagnostics = validate_canonical_report(meta, in_scope, report)
    print(json.dumps({"valid": True, "date": report["date"], "papers": len(report["papers"]), "featured": featured_count(len(report["papers"])), "diagnostics": diagnostics}, indent=2))


def validate_pr_submission(date, changed_files, report, pr_index, base_index, meta, in_scope):
    require(dt.date.fromisoformat(date).isoformat() == date, "Invalid digest date")
    expected_report = f"reports/antigravity/{date}.json"
    expected_index = "reports/antigravity/index.json"
    allowed = {expected_report, expected_index}
    files = list(changed_files)
    require(files and set(files) <= allowed and expected_report in files, f"Disallowed or missing changed files: {files}")
    if expected_index in files:
        base_dates = set(base_index.get("dates", []))
        new_dates = pr_index.get("dates")
        require(isinstance(new_dates, list) and len(new_dates) == len(set(new_dates)), "Duplicate or invalid index dates")
        require(new_dates == sorted(new_dates, reverse=True), "Index dates not sorted descending")
        require(base_dates <= set(new_dates) and date in set(new_dates), "Index must preserve all existing dates and include target date")
    return validate_canonical_report(meta, in_scope, report)


def cmd_validate_pr(args):
    date = args.date
    if not args.no_fetch:
        try:
            _git("fetch", "origin", "refs/heads/arxiv-ingest:refs/remotes/origin/arxiv-ingest")
        except subprocess.CalledProcessError:
            pass
    try:
        meta, in_scope = _load_ingest_from_git(date)
    except Exception:
        meta, in_scope = _load_daily_fallback(date)
    changed = json.loads(Path(args.changed_files).read_text(encoding="utf-8"))
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    pr_index = json.loads(Path(args.index).read_text(encoding="utf-8"))
    base_index = json.loads(Path(args.base_index).read_text(encoding="utf-8"))
    diagnostics = validate_pr_submission(date, changed, report, pr_index, base_index, meta, in_scope)
    print(json.dumps({"valid": True, "date": date, "papers": len(report["papers"]), "diagnostics": diagnostics}, indent=2))


def cmd_update_index(args):
    date = args.date
    require(dt.date.fromisoformat(date).isoformat() == date, "Use YYYY-MM-DD")
    if args.provider == "antigravity":
        report_dir = REPO_ROOT / "reports" / "antigravity"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / f"{date}.json"
        require(report_path.is_file(), f"Missing report {report_path}")
        idx_path = report_dir / "index.json"
        idx = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.is_file() else {"dates": []}
        dates = sorted(set(idx.get("dates", [])) | {date}, reverse=True)
        updated = {"dates": dates}
    else:
        report_path = REPO_ROOT / "reports" / f"{date}.json"
        require(report_path.is_file(), f"Missing report {report_path}")
        idx_path = REPO_ROOT / "reports/index.json"
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
        dates = sorted(set(idx.get("dates", [])) | {date}, reverse=True)
        providers = dict(idx.get("providers", {})) if isinstance(idx.get("providers"), dict) else {}
        if args.provider:
            providers[date] = args.provider
        updated = {"dates": dates}
        if providers:
            updated["providers"] = {d: providers[d] for d in sorted(providers, reverse=True) if d in set(dates)}
    idx_path.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
    readback = json.loads(idx_path.read_text(encoding="utf-8"))
    require(readback == updated, "Index readback failed")
    print(json.dumps(readback, indent=2))


def render_markdown(report):
    lines = [
        f"# Astro-ph Digest — {report['date']}",
        "",
        f"**Provider:** {report.get('provider', 'canonical')} | **Ranking:** {report.get('ranking_method', '')}",
        "",
        "## Executive Summary",
        "",
        report.get("summary", ""),
        "",
    ]
    highlights = report.get("highlights", [])
    if highlights:
        lines.append("### Key Highlights")
        lines.append("")
        for h in highlights:
            ids = ", ".join(f"[{i}](https://arxiv.org/abs/{canonical(i)})" for i in h.get("paper_ids", []))
            lines.append(f"- {h['text']} ({ids})")
        lines.append("")
    for section in SECTIONS:
        group = [p for p in report.get("papers", []) if p.get("section") == section]
        if not group:
            continue
        lines.append(f"## {section} ({len(group)})")
        lines.append("")
        for p in group:
            tier = p.get("editorial_tier", "")
            badge = " ★ Featured" if tier == "featured" else ""
            lines.append(f"### [{p['title']}](https://arxiv.org/abs/{canonical(p['id'])}){badge}")
            authors = ", ".join(p.get("authors", [])[:8]) + (" et al." if len(p.get("authors", [])) > 8 else "")
            lines.append(f"*{authors}* — `arXiv:{canonical(p['id'])}` | relevance **{p['score']:.1f}/10** | {', '.join(p.get('topics', []))}")
            lines.append("")
            lines.append(p.get("narrative", ""))
            lines.append("")
            if p.get("arxiv_comments"):
                lines.append(f"> **Comments:** {p['arxiv_comments']}")
                lines.append("")
            lines.append(f"> *{p.get('evidence_level', '')}*")
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def cmd_render_markdown(args):
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    md = render_markdown(report)
    Path(args.out).write_text(md, encoding="utf-8")
    print(f"Wrote Markdown digest to {args.out} ({len(md)} bytes)")


def cmd_sync_drive(args):
    work = Path(args.work_dir)
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    folder_id = args.folder_id
    state_id = _drive_find_or_mkdir(folder_id, "state")
    digests_root_id = _drive_find_or_mkdir(folder_id, "digests")
    day_id = _drive_find_or_mkdir(digests_root_id, args.date)

    uploaded = []
    fb_path = work / "private_feedback.json"
    if fb_path.is_file():
        snap = json.loads(fb_path.read_text(encoding="utf-8"))
        if snap.get("source") != "none":
            _drive_upsert_file(state_id, fb_path, "feedback_snapshot.json")
            uploaded.append("state/feedback_snapshot.json")
    emb_path = work / "embeddings_cache.json"
    if emb_path.is_file():
        _drive_upsert_file(state_id, emb_path, "embeddings_cache.json")
        uploaded.append("state/embeddings_cache.json")

    # Append-only run log in state/run_log.json
    log_path = work / "run_log.json"
    entries = []
    if _drive_download_if_exists(state_id, "run_log.json", log_path):
        try:
            entries = json.loads(log_path.read_text(encoding="utf-8"))
            if not isinstance(entries, list):
                entries = []
        except ValueError:
            entries = []
    entries.append({
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "date": args.date,
        "provider": report.get("provider"),
        "selected_papers": len(report.get("papers", [])),
        "featured_count": report.get("coverage", {}).get("featured_count"),
        "ranking_method": report.get("ranking_method"),
    })
    log_path.write_text(json.dumps(entries[-200:], indent=2) + "\n", encoding="utf-8")
    _drive_upsert_file(state_id, log_path, "run_log.json")
    uploaded.append("state/run_log.json")

    md_path = work / f"digest-{args.date}.md"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    _drive_upsert_file(day_id, md_path, f"digest-{args.date}.md")
    uploaded.append(f"digests/{args.date}/digest-{args.date}.md")

    ft_dir = work / "fulltext"
    if ft_dir.is_dir():
        for pdf in sorted(ft_dir.glob("*.pdf")):
            _drive_upsert_file(day_id, pdf, pdf.name)
            uploaded.append(f"digests/{args.date}/{pdf.name}")

    print(json.dumps({"synced": uploaded}, indent=2))


def main():
    ap = argparse.ArgumentParser(description="Deterministic helpers for Antigravity astro-ph daily digests")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_st = sub.add_parser("status")
    p_st.add_argument("--no-fetch", action="store_true")
    p_st.set_defaults(func=cmd_status)

    p_pr = sub.add_parser("prepare")
    p_pr.add_argument("--date", required=True)
    p_pr.add_argument("--out", required=True)
    p_pr.add_argument("--source", choices=("auto", "ingest", "daily"), default="auto")
    p_pr.add_argument("--drive-folder", default=DEFAULT_DRIVE_FOLDER_ID)
    p_pr.add_argument("--no-fetch", action="store_true")
    p_pr.add_argument("--no-drive", action="store_true")
    p_pr.set_defaults(func=cmd_prepare)

    p_rk = sub.add_parser("rerank")
    p_rk.add_argument("--work-dir", required=True)
    p_rk.add_argument("--decisions", required=True)
    p_rk.add_argument("--out", required=True)
    p_rk.add_argument("--no-embeddings", action="store_true")
    p_rk.set_defaults(func=cmd_rerank)

    p_ft = sub.add_parser("fetch-fulltext")
    p_ft.add_argument("--ranked", required=True)
    p_ft.add_argument("--out-dir", required=True)
    p_ft.set_defaults(func=cmd_fetch_fulltext)

    p_va = sub.add_parser("validate")
    p_va.add_argument("--work-dir", required=True)
    p_va.add_argument("--report", required=True)
    p_va.add_argument("--stamp-diagnostics", action="store_true")
    p_va.set_defaults(func=cmd_validate)

    p_vp = sub.add_parser("validate-pr")
    p_vp.add_argument("--date", required=True)
    p_vp.add_argument("--changed-files", required=True)
    p_vp.add_argument("--report", required=True)
    p_vp.add_argument("--index", required=True)
    p_vp.add_argument("--base-index", required=True)
    p_vp.add_argument("--no-fetch", action="store_true")
    p_vp.set_defaults(func=cmd_validate_pr)

    p_ix = sub.add_parser("update-index")
    p_ix.add_argument("--date", required=True)
    p_ix.add_argument("--provider", default="antigravity")
    p_ix.set_defaults(func=cmd_update_index)

    p_md = sub.add_parser("render-markdown")
    p_md.add_argument("--report", required=True)
    p_md.add_argument("--out", required=True)
    p_md.set_defaults(func=cmd_render_markdown)

    p_dr = sub.add_parser("sync-drive")
    p_dr.add_argument("--date", required=True)
    p_dr.add_argument("--report", required=True)
    p_dr.add_argument("--work-dir", required=True)
    p_dr.add_argument("--folder-id", default=DEFAULT_DRIVE_FOLDER_ID)
    p_dr.set_defaults(func=cmd_sync_drive)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
