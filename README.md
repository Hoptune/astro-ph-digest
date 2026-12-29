# Astro-ph Digest

A daily astrophysics literature digest portal covering cosmology, galaxies, stellar evolution, chemical abundances, and broad-astronomy standouts — deployed at [zwshao.com/astro-ph-digest](https://zwshao.com/astro-ph-digest/).

See [PROJECT_SPEC.md](PROJECT_SPEC.md) for the single authoritative project specification and Editorial Contract v2.0.

## Architecture

1. **Consolidated official arXiv collector (`.github/workflows/collect-arxiv.yml`):**
   - Runs automatically 4×/weekday (`01:17, 03:17, 06:17, 10:17 UTC`) plus manual `workflow_dispatch`.
   - Fetches and validates all seven official `astro-ph` listings (`astro-ph` aggregate + `CO, GA, SR, HE, EP, IM`) via `collect_arxiv.py`, archives verified batches to the `arxiv-ingest` branch via an isolated Git worktree (`store_ingest.py`), and publishes the deterministic `arXiv · automatic` feed (`main:daily/`) from the same verified batch (`daily.py --from-ingest`).
2. **Canonical daily AI digest (`Antigravity`):**
   - Driven by the Antigravity agentic workflow (`astro-ph-daily-digest` skill) using deterministic local helpers (`digest_tools.py`, `rank.py`, `feedback.py`).
   - Screens every aggregate `astro-ph` new & cross-list abstract under Editorial Contract v2.0 (core priorities + uncapped parity for influential, accessible cross-field standouts).
   - Incorporates owner private feedback from `Hoptune/astro-ph-feedback#1` and SPECTER2 embeddings (`allenai/specter2_base` + `proximity` adapter, cached privately in Google Drive `astroph-digest/state/`).
   - Performs official arXiv HTML/PDF full-text review for the top 5% Featured tier (`ceil(0.05 × N)`).
    - Publishes validated reports to `reports/antigravity/YYYY-MM-DD.json` (`"provider": "antigravity"`) and indexes them in `reports/antigravity/index.json` via a `digest/YYYY-MM-DD` pull request that `.github/workflows/auto-publish-digest.yml` automatically validates, squash-merges into `main`, cleans up, and deploys via GitHub Pages. Legacy ChatGPT reports remain preserved in `reports/YYYY-MM-DD.json` (`reports/index.json`) so overlapping dates can be compared side-by-side (`Antigravity (Gemini)` vs `ChatGPT`).
    - Archives private ML state (`state/`) and offline reading copies + featured PDFs (`digests/YYYY-MM-DD/`) to Google Drive `astroph-digest/`.
3. **Optional DeepSeek alternative (manual only):**
   - Dispatched on demand by the owner from the portal's `Generate digest` modal or Actions → `Generate DeepSeek alternative digest` (`deepseek-flash` / `deepseek-v4-pro`, secret `DEEPSEEK_API_KEY`).
   - Strictly abstract-only and public-data-only (no private feedback sent). Validated outputs are archived to the `deepseek-reports` branch by `.github/workflows/archive-deepseek.yml`.
4. **Fast owner feedback & persistent sign-in (`https://auth.zwshao.com`):**
   - `app.js` uses optimistic in-place button/author updates and a sequential background write queue (zero full-DOM rebuilds, zero KaTeX re-renders, zero UI lock on click).
   - `auth/worker.mjs` + `auth/schema.sql` (Cloudflare Pages + D1) handles GitHub App OAuth + PKCE, serves `GET /session` and `POST /feedback` directly from D1 after one-time backfill from `Hoptune/astro-ph-feedback#1`, and mirrors writes asynchronously to the private GitHub issue via `ctx.waitUntil()`. See [auth/README.md](auth/README.md) for deployment commands.

## Antigravity CLI helpers (`digest_tools.py`)

```sh
python3 digest_tools.py status
python3 digest_tools.py prepare --date YYYY-MM-DD --out /tmp/work
python3 digest_tools.py rerank --work-dir /tmp/work --decisions /tmp/work/decisions.json --out /tmp/work/ranked.json
python3 digest_tools.py fetch-fulltext --ranked /tmp/work/ranked.json --out-dir /tmp/work/fulltext
python3 digest_tools.py validate --work-dir /tmp/work --report reports/antigravity/YYYY-MM-DD.json --stamp-diagnostics
python3 digest_tools.py update-index --date YYYY-MM-DD --provider antigravity
python3 digest_tools.py sync-drive --date YYYY-MM-DD --report reports/antigravity/YYYY-MM-DD.json --work-dir /tmp/work
```

## Local preview & tests

```sh
python3 -m http.server 8000
python3 -m unittest -v test_deepseek_digest.py test_archive_deepseek.py test_store_ingest.py test_rank.py test_digest_tools.py
node --check app.js && node --check auth/worker.mjs && node --test auth/worker.test.mjs
python3 test_portal_math.py   # requires Playwright Chromium + KaTeX CDN access
```

## Privacy & official-source rules

- **Official arXiv only:** All ingestion, abstracts, comments, and full-text reviews come strictly from `arxiv.org` and `export.arxiv.org`.
- **Public reports, private feedback:** Never commit credentials, raw votes, followed-author lists, or embedding caches to this public repository.
