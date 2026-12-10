# Astro-ph Digest

A daily research literature portal for cosmology, galaxies, stellar evolution and chemical abundances.

## Deployment
Enable GitHub Pages in Settings → Pages → Deploy from a branch → main → / (root). The repository is public; never commit credentials, private feedback or personal preference profiles. GitHub Pages may inherit the user site's custom domain; for independent hosting, deploy this static repository to another host instead. Link the verified live URL from the personal site.

## Automatic ingestion trigger

The active weekday ChatGPT scheduled task (10:00 Asia/Singapore) runs the complete pipeline. It triggers the GitHub Actions collector by updating `gpt-ingestion-trigger.json` on `main` through the GitHub Contents API; the collector independently fetches and validates all seven official arXiv listings before writing a fully verified archive to `arxiv-ingest`. ChatGPT then waits for and verifies the matching collector run, reads the pointer, dated manifest and every chunk, screens and ranks all in-scope papers, writes and validates the scientific digest, commits the dated report and index, and verifies the matching Pages deployment and live portal. It does not independently crawl arXiv. Routine publication is automatic; no separate manual request is needed.

An optional Cloudflare Worker monitor is also documented in [monitor/README.md](monitor/README.md) and §64 of PROJECT_SPEC.md; it is an alternative event trigger, not a prerequisite for the ChatGPT scheduled trigger. Never commit credentials or paste private keys into chat. Manual collection remains available through Actions → Collect official arXiv announcements → Run workflow.

**Important:** ingestion and website publication are separate stages, but both now run automatically in the weekday ChatGPT task. After verified ingestion, the task generates and publishes any newly archived announcement date not already indexed, then verifies the live portal. An ingestion no-op does not trigger regeneration. Explicit manual regeneration remains available for a specified archived date. Follow §§6, 57 and 65 of PROJECT_SPEC.md for the mandatory workflow.

## Publication contract
Routine digest publication is automatic after successful scheduled ingestion, for each newly archived verified announcement date not already indexed. The scheduled ChatGPT task triggers/verifies official ingestion, generates the scientific report and publishes it. An ingestion no-op does not regenerate an existing date. Explicit manual regeneration remains available for a specified archived date. For each automatic or explicitly requested publication, write `reports/YYYY-MM-DD.json` (actual verified arXiv announcement date) first, read it back and validate it, then update `reports/index.json` with that unique date using the latest file SHA. Preserve all previous dates and reports. After both commits, verify the matching GitHub Pages deployment and confirm the date/report is visible on the live portal; a successful GitHub write alone is not live publication. See PROJECT_SPEC.md §§6, 57 and 65 for the full mandatory runbook. JSON schema example (placeholders only):
```json
{
  "date": "YYYY-MM-DD",
  "summary": "Executive summary",
  "ranking_method": "Topic and author relevance; embeddings unavailable",
  "top_recommendations": ["arXiv ID"],
  "papers": [
    {
      "id": "arXiv ID",
      "title": "Original title",
      "authors": ["Full author name"],
      "abstract": "Complete original abstract from verified official arXiv metadata",
      "section": "Cosmology & Galaxies",
      "topics": ["weak-lensing"],
      "topic_score": 8,
      "novelty_score": 8,
      "usefulness_score": 8,
      "score": 8,
      "summary": "Concise machine-readable summary",
      "narrative": "Coherent scientific brief in connected paragraphs",
      "arxiv_comments": "Original author-supplied arXiv comments (empty if absent; null if unavailable)",
      "evidence_level": "Abstract-only or full-text review",
      "methods": "Optional",
      "findings": "Optional",
      "limitations": "Optional",
      "relevance": "Optional"
    }
  ]
}
```
Every paper in a newly published daily report must include a nonempty original abstract copied from the corresponding verified official arXiv record, preserving text and matching its version where applicable. The portal displays it in a collapsed-by-default, expandable section immediately after the arXiv/PDF links and before the scientific narrative, and includes it in search. Verify abstract coverage before publishing; recover missing metadata from official arXiv rather than inventing an abstract or silently omitting it.

Use the original arXiv title as the only paper heading; do not add generated headlines. New daily reports require an original narrative scientific brief and an evidence-level note for each paper; see PROJECT_SPEC.md section 17 for the editorial standard. The portal renders narrative in preference to the older structured fields. Astrobites is an editorial inspiration only; scientific evidence remains official-arXiv-only.

Other section names: Stellar Evolution & Chemical Abundances; Other noteworthy papers. Do not invent papers or scores from unavailable inputs. Public relevance scores can indirectly reflect preferences; raw feedback must stay private.

## Private feedback setup
Create a separate private repository, e.g. astro-ph-feedback, with Issues enabled. Create one issue titled Astro-ph feedback. Grant the ChatGPT GitHub connector access and set feedbackRepo and feedbackIssue in config.json. The portal validates repository privacy and owner login before reading or writing feedback. The initial sign-in uses a short-lived fine-grained GitHub token scoped only to the private repo (Issues read/write), held in memory. Enter it only on the trusted portal; never share it with ChatGPT, publish it or commit it. A proper OAuth-backed service would be preferable for long-term use. Owner-only issue comments use JSON records of type astro-feedback-v1 (arxiv_id, vote -1/0/1, date) or astro-follow-v1 (author, follow boolean, date). Latest valid owner record wins.

## Experimental ranking
Topic relevance 35%, semantic similarity 25%, author affinity 20%, novelty 10%, usefulness 10%. Missing embedding feedback weight transfers to topic relevance. Exact normalized author names are used in this first version; homonyms remain a limitation. Large author lists do not get additive boosts. The current model is SPECTER; compare against SPECTER2 once there is held-out feedback. Do not claim model superiority without a benchmark.

Run in a private environment:
```sh
python -m pip install -r requirements.txt
python -m unittest -v test_rank.py
python feedback.py config.json votes.json follows.json
python rank.py draft.json history.json votes.json follows.json ranked.json
```
Set GH_TOKEN securely in the private runner environment before feedback.py. History is an array of previous paper objects. Never publish these private inputs or credentials. A private runner must be configured to execute these commands before live numerical embeddings can influence the daily ranking. No such runner is currently provisioned.

## Local preview
Run python -m http.server 8000 and open http://localhost:8000. The archive starts empty. No example papers are presented as real literature.


## Mathematical notation
KaTeX auto-render uses exact release and integrity-pinned assets. Preserve original arXiv title and abstract TeX unchanged. Write mathematical expressions in generated summaries with $...$ or \(...\) for inline math and $$...$$ or \[...\] for display equations; JSON must correctly escape backslashes. Render on each redraw with trust disabled. Unsupported commands fall back to readable raw TeX. Run browser smoke tests with python -m pip install playwright, python -m playwright install chromium, and python test_portal_math.py. See PROJECT_SPEC.md section 19.

## Persistent GitHub sign-in
The GitHub App OAuth backend and frontend integration are staged; see [auth/README.md](auth/README.md) for one-time deployment. The public `authBase` configuration remains null until verified. Existing token login and feedback log remain compatible.

### Current portal sign-in
The header account control is the sole sign-in entry. The old bottom owner panel and manual PAT browser form were removed at the owner's request. Click the verified signed-in account button to reveal Sign out. Private feedback storage and the daily automation reader remain unchanged. Earlier PAT setup instructions describe the legacy implementation, not the current UI.

The historical test report was retired at the owner's request; only verified dates from reports/index.json are selectable.

## Optional DeepSeek digest (manual only)
The scheduled GPT digest remains the default. For an alternative, create the repository Actions secret `DEEPSEEK_API_KEY`, then open Actions → Generate DeepSeek alternative digest → Run workflow on main. Choose an archived official announcement date (e.g. 2026-11-26) and model (`deepseek-flash` or `deepseek-v4-pro`). After success download `deepseek-alternative-digest` from the run's Artifacts section. It contains `digest.json`, not a change to the normal archive. Only public official arXiv data is sent to the model; private feedback is not sent. Dates missing verified ingestion are rejected. The workflow uses read-only repository permissions and no scheduled trigger. For CLI dispatch: `gh workflow run deepseek-alternative.yml --repo Hoptune/astro-ph-digest --ref main -f date=2026-11-26 -f model=deepseek-flash`. Tests: `python -m unittest -v test_deepseek_digest.py` (no API calls). See PROJECT_SPEC.md section 35.

### Historical DeepSeek requests
If no dated ingestion manifest is archived, the manual workflow attempts official recent-list recovery for the requested date before calling DeepSeek. Recent listings cover a limited rolling window and do not guarantee original cross-list/replacement or version history. The alternative report explicitly labels this limitation; it is never inserted into the normal daily archive. If the exact date cannot be verified, generation fails before API use. See PROJECT_SPEC.md section 37. Redeploy the auth backend to enable this behavior in the portal.

### Fixed screening policy
Both scheduled GPT and manual DeepSeek digests always screen the official aggregate astro-ph new and cross-list sections only. The collector retrieves only aggregate astro-ph and its six subcategories; all verified astrophysics records remain archived. Historical recovery verifies those seven lists but retrieves abstracts only for aggregate entries. Older archives remain immutable; non-astrophysics-only entries are ignored. Historical recent-list recovery uses the exact dated aggregate block and discloses its coverage limitations. No scope selector or optional modes. See PROJECT_SPEC.md §41.

### Reading DeepSeek reports
Successful owner-requested DeepSeek runs are validated and automatically archived in the separate `deepseek-reports` branch, indexed by date and model, with only the latest successful run shown. Use the date and report provider selectors on the portal; ChatGPT remains the default and its archive is unchanged. Original workflow artifacts are still available for 14 days. The owner cleared the visible report indexes on 2026-11-30. Old report files remain recoverable; new successful runs replace the visible report for the same date/model, without affecting other dates or providers. Archive publication is a separate workflow and may finish shortly after generation; refresh the webpage or recent runs to see newly archived versions. No authentication backend change is required for this display feature. See PROJECT_SPEC.md §42.

### Original arXiv comments
New reports copy `arxiv_comments` from verified official records. The paper card shows the original comments instead of repetitive review-depth boilerplate, or omits the line if no verified comment is available. Evidence provenance remains in `evidence_level`. Legacy archives without comments remain readable; no invented or model-generated comments are allowed. See PROJECT_SPEC.md §60.

### Featured paper depth
The top 5% of selected papers after global ranking (rounded up, zero for an empty selection) receive the featured narrative tier. GPT attempts official full-text review for every featured paper, using arXiv HTML or PDF. DeepSeek remains abstract-only. Store the actual evidence depth separately from the original arXiv comments. See PROJECT_SPEC.md §61.
