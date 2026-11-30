# Persistent owner authentication

Status: implementation staged, not enabled. Existing personal access token login remains available. No credentials are committed.

## One-time setup

1. Create a **private GitHub App** at https://github.com/settings/apps/new . Use a unique name such as Astro-ph Digest Feedback, homepage https://zwshao.com/astro-ph-digest/ and callback https://auth.zwshao.com/callback . Enable expiring user authorization tokens. Disable webhooks (not used). Repository permissions: Issues read/write and mandatory Metadata read-only. No other permissions. Only allow installation on your own account. Install it on **Hoptune/astro-ph-feedback only**, not the public digest or personal website. The OAuth flow uses a GitHub App user token so the existing owner-authored issue log and daily automation remain compatible.
2. Create a client secret for the app and retain the client ID. Enter the secret only into Cloudflare's secret manager or Wrangler's interactive secret prompt; never send it in chat, write it in configuration, or commit it. No App private key is required for this user OAuth flow.
3. Create or use a Cloudflare account. The proposed custom domain auth.zwshao.com must be supported by an active Cloudflare zone for zwshao.com; **do not change apex DNS/nameservers or existing GitHub Pages records without a separate migration plan**. If the domain is not already managed there, stop and choose an alternative same-site backend hosting approach. A workers.dev URL alone is not suitable for reliable cookie restoration because it is cross-site.
4. In a local checkout, enter auth/ and run:

```sh
npx wrangler login
npx wrangler d1 create astro-ph-auth
cp wrangler.example.toml wrangler.toml
```

Replace the two placeholders in the local wrangler.toml with the new D1 database ID and GitHub App client ID (not the secret). Then:

```sh
npx wrangler d1 execute astro-ph-auth --remote --file=schema.sql
npx wrangler secret put GITHUB_CLIENT_SECRET
openssl rand -base64 32 | npx wrangler secret put SESSION_ENCRYPTION_KEY
npx wrangler deploy
```

If Wrangler requests creating the Worker during secret setup, allow that for this new Worker only. Keep the generated encryption key secure; changing it invalidates old sessions. The local configuration and secret files are gitignored. No credential is needed for GitHub Pages.

5. Verify https://auth.zwshao.com/health, then authorize using https://auth.zwshao.com/login . Only when backend and owner login are verified, set public config.json authBase to https://auth.zwshao.com and deploy. Verify browser restoration after reload, a real owner-approved test vote and its withdrawal in private issue #1, author follow/unfollow, logout, and a signed-out/unauthorized request. Do not fabricate test feedback or leave it active. Rollback: set authBase to null and redeploy; existing token login remains.

## Security and architecture

OAuth authorization code flow uses one-use state and PKCE, expiring state records, owner username and numeric account verification, and verification that the feedback repo is private. GitHub access and rotating refresh tokens are AES-GCM encrypted in a private D1 session row, tied to a hashed random session ID. Host-only Secure HttpOnly SameSite=Lax cookie expires after 30 days; reload restores the session, and tokens renew server-side while authorized. Sign-out deletes the server session. The Worker permits authenticated reads and validated feedback writes only from the exact portal origin; no arbitrary GitHub proxy, no raw token in API responses, no private data in logs or public files. State and expired sessions are cleaned daily. Browser feedback events retain the existing schema and are authored by the owner; no change to the daily reader is necessary. Session expiry, GitHub revocation or refresh failure can require signing in again.

Tests: node --test auth/worker.test.mjs (Node 22+; mocked GitHub and SQLite adapter, not a real OAuth/D1 deployment). Live integration remains to be verified.

References: https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app and https://developers.cloudflare.com/workers/configuration/routing/custom-domains/
