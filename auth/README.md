# Persistent owner authentication

Status: deployed and live at `https://auth.zwshao.com` (`config.json` `authBase` enabled). Legacy browser PAT login is retired. No credentials are committed.

## Upgrade: D1-first fast feedback cache

`schema.sql` adds additive `feedback_meta`, `feedback_votes`, and `feedback_follows` tables so `GET /session` and `POST /feedback` serve directly from D1 (~20–50 ms) after a one-time automatic backfill from `Hoptune/astro-ph-feedback#1`, while asynchronously mirroring writes to the private GitHub issue via `ctx.waitUntil()`. From your local `auth/` directory:

```sh
git pull origin main
npx wrangler d1 execute astro-ph-auth --remote --file=schema.sql
sh build-pages.sh
npx wrangler pages deploy dist --project-name astro-ph-auth --branch main
```

Existing encrypted sessions are preserved. If the Worker is deployed before the SQL migration runs, it falls back gracefully to direct GitHub issue reads/writes.

## One-time setup

1. Create a **private GitHub App** at https://github.com/settings/apps/new . Use a unique name such as Astro-ph Digest Feedback, homepage https://zwshao.com/astro-ph-digest/ and callback https://auth.zwshao.com/callback . Enable expiring user authorization tokens. Disable webhooks (not used). Repository permissions: Issues read/write and mandatory Metadata read-only. No other permissions. Only allow installation on your own account. Install it on **Hoptune/astro-ph-feedback only**, not the public digest or personal website. The OAuth flow uses a GitHub App user token so the existing owner-authored issue log and daily automation remain compatible.
2. Create a client secret for the app and retain the client ID. Enter the secret only into Cloudflare's secret manager or Wrangler's interactive secret prompt; never send it in chat, write it in configuration, or commit it. No App private key is required for this user OAuth flow.
3. Create or use a Cloudflare account. Use a separate **Cloudflare Pages Direct Upload project**, not a Workers custom domain. Namecheap can continue managing DNS; no nameserver or apex record changes are needed. Cloudflare Pages supports external-DNS custom subdomains.
4. In a local checkout, enter auth/ and run:

```sh
npx wrangler login
npx wrangler pages project create astro-ph-auth --production-branch main
npx wrangler d1 create astro-ph-auth
cp wrangler.example.toml wrangler.toml
```

If the project name is unavailable, select an available name and use it consistently in the commands, configuration and CNAME target. Replace the database ID and GitHub App client ID placeholders in the local wrangler.toml (not the secret). Then:

```sh
npx wrangler d1 execute astro-ph-auth --remote --file=schema.sql
npx wrangler pages secret put GITHUB_CLIENT_SECRET --project-name astro-ph-auth
openssl rand -base64 32 | npx wrangler pages secret put SESSION_ENCRYPTION_KEY --project-name astro-ph-auth
sh build-pages.sh
npx wrangler pages deploy dist --project-name astro-ph-auth --branch main
```

If the dashboard requires an initial deployment before adding secrets, deploy the isolated dist folder first, then add both secrets and redeploy; the frontend must remain disabled. The build copies only worker.mjs to dist/_worker.js, not configuration or credentials. Keep the encryption key secure; changing it invalidates old sessions. Only production bindings are needed; do not expose secrets or bind production session storage to untrusted previews.

In Cloudflare dashboard, open Workers & Pages → the new Pages project → Custom domains → Set up a domain. Enter auth.zwshao.com and follow the provided DNS instructions. In Namecheap, if it manages the authoritative DNS, open Domain List → Manage → Advanced DNS → Host Records → Add New Record. Add CNAME, Host auth, Value the actual assigned project hostname (for example astro-ph-auth.pages.dev), TTL Automatic. **Associate the custom domain with the Pages project before creating the CNAME.** Do not change existing @, www, mail, GitHub Pages records or nameservers. Do not overwrite a preexisting auth record without checking its purpose. If another provider actually manages authoritative DNS, add the same record there instead. Wait for Cloudflare to report the domain and HTTPS certificate active before testing. A pages.dev URL is not a substitute for the same-site custom domain.

5. Verify https://auth.zwshao.com/health, then authorize using https://auth.zwshao.com/login . Only when backend and owner login are verified, set public config.json authBase to https://auth.zwshao.com and deploy. Verify browser restoration after reload, a real owner-approved test vote and its withdrawal in private issue #1, author follow/unfollow, logout, and a signed-out/unauthorized request. Do not fabricate test feedback or leave it active. Rollback: set authBase to null and redeploy; existing token login remains.

## Security and architecture

OAuth authorization code flow uses one-use state and PKCE, expiring state records, owner username and numeric account verification, and verification that the feedback repo is private. GitHub access and rotating refresh tokens are AES-GCM encrypted in a private D1 session row, tied to a hashed random session ID. Host-only Secure HttpOnly SameSite=Lax cookie expires after 30 days; reload restores the session, and tokens renew server-side while authorized. Sign-out deletes the server session. The Worker permits authenticated reads and validated feedback writes only from the exact portal origin; no arbitrary GitHub proxy, no raw token in API responses, no private data in logs or public files. Expired state and session rows are cleaned at login; this Pages deployment does not use a scheduled Worker. Browser feedback events retain the existing schema and are authored by the owner; no change to the daily reader is necessary. Session expiry, GitHub revocation or refresh failure can require signing in again.

Tests: node --test auth/worker.test.mjs (Node 22+; mocked GitHub and SQLite adapter, not a real OAuth/D1 deployment). Live integration remains to be verified.

References: https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app and https://developers.cloudflare.com/pages/configuration/custom-domains/ and https://developers.cloudflare.com/pages/functions/advanced-mode/

## Upgrade: owner-only webpage DeepSeek generation

The initial feedback-only app setup above predates the DeepSeek controls. To enable them, edit your existing GitHub App → Permissions & events → Repository permissions → Actions: Read and write; retain Issues read/write and Metadata read-only. Save and approve the updated permissions in the app installation settings. Add Hoptune/astro-ph-digest to the selected repositories, retaining Hoptune/astro-ph-feedback; do not add other repositories. Configure DEEPSEEK_API_KEY in the public digest repository's Actions secrets (not Cloudflare). In the existing local auth directory:

```sh
git pull origin main
npx wrangler d1 execute astro-ph-auth --remote --file=schema.sql
sh build-pages.sh
npx wrangler pages deploy dist --project-name astro-ph-auth --branch main
```

The migration is additive and preserves encrypted sessions. Sign out and back in if the new permissions are not reflected. Use the header Generate digest button; choose a verified archived announcement date and model. Successful results are archived separately from GPT reports. No need to regenerate the client secret, encryption key or database. A paid run requires an explicit owner request. Verify dispatch and status only after the owner completes setup. Earlier feedback-only permission guidance is superseded for this feature.

## Retired GPT event trigger

On-demand GPT website requests are retired. Keep scheduled ChatGPT digest publication and browsing of both report providers. The website only dispatches DeepSeek. Pull requests write permission is no longer required by this app; revoke it if previously granted solely for this feature. To deactivate the old deployed routes, rebuild and redeploy the auth Pages function from the local auth directory: `git pull origin main`, `sh build-pages.sh`, `npx wrangler pages deploy dist --project-name astro-ph-auth --branch main`. No D1 migration or new secrets are needed.
