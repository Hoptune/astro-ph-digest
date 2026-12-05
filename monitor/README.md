# External arXiv announcement monitor

This Cloudflare Worker polls only the official aggregate arXiv astro-ph announcement listing every 10 minutes. It compares the announcement date with the verified public ingestion pointer and emits a GitHub `repository_dispatch` event only when the official date advances. The GitHub collector then independently fetches and validates all seven official listings. The monitor never writes ingestion data.

## GitHub App prerequisites

Create or use a dedicated GitHub App installed only on `Hoptune/astro-ph-digest`, with repository **Contents: read and write** permission. Generate an app private key and note the App ID and installation ID. Do not use a personal token if an App can be used.

## Deploy

From the repository root, with Wrangler authenticated to the intended Cloudflare account:

```sh
npx wrangler deploy
npx wrangler secret put GITHUB_APP_ID
npx wrangler secret put GITHUB_INSTALLATION_ID
npx wrangler secret put GITHUB_APP_PRIVATE_KEY
```

Paste each value only into the Wrangler secret prompt. Never commit the private key or put it in chat. The Cron Trigger is declared in the root `wrangler.toml` and runs every 10 minutes.

## Verify

1. Check Cloudflare Workers & Pages → astro-ph-digest-monitor → Triggers and confirm the 10-minute Cron Trigger.
2. Inspect Worker Logs. A current listing logs `status=current`; a newer official date logs `status=dispatched`.
3. Confirm GitHub Actions receives a run with event `repository_dispatch` and action `arxiv-announcement`.
4. Confirm the collector advances `ingest/latest.json` only after its existing seven-list validation succeeds.
5. Run `node --test monitor/worker.test.mjs` before deployment.

If secrets or deployment are not configured, the monitor is not live. Manual GitHub Actions workflow dispatch remains available.
