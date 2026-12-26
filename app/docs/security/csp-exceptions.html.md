# CSP exceptions

📚 Docs · Security

[Docs](https://slopstopper.dev/docs.html) › [Security](https://slopstopper.dev/docs/security/index.html) › CSP exceptions

This file is the **single source of truth** for every per-path Content-Security-Policy relaxation on the SlopStopper site. The `ss:hygiene:csp-exceptions` check fails the build if `worker/headers.json` and this file disagree.

## Why this exists

The SlopStopper site ships a strict `default-src 'self'; style-src 'self'` CSP on every path, with one third-party origin in `script-src`: the host's own analytics beacon (see [Site-wide baseline](https://slopstopper.dev/docs/security/csp-exceptions.html#site-wide-baseline)). This is one of the security properties the suite advertises, and the DAST workflow exercises it.

But almost every real-world adopter eventually needs to admit *something* third-party: Google Tag Manager, Sentry, Intercom, an analytics tag, an embedded video, a comments widget. Telling adopters "just don't" is unhelpful. The honest answer is a pattern:

1. **Default to the strictest CSP you can.** Set it once for the whole site (the `/*` entry in `worker/headers.json`).
2. **Relax per page, not site-wide.** When you need a third-party on one page, add a new entry to `worker/headers.json` scoped to that exact path. The Cloudflare Worker (`worker/index.ts`) imports the JSON and applies the matching headers on every response. The rest of the site stays strict, so XSS or supply-chain issues stay contained.
3. **Pin external scripts with SRI** wherever the host supports it. SRI locks the relaxation to one exact bundle hash, so a compromise of the third-party CDN can't ship new JavaScript to your visitors. The cost is that when the third-party releases a new version, your SRI hash stops matching and the widget silently breaks until you refresh it. Make sure there's a fallback link on the page so the page stays useful in that window.
4. **Document every exception here.** What origin you let in, on which page, what data leaves, who approved it, and how to refresh the SRI hash. The hygiene check verifies that what's in `worker/headers.json` matches what's documented here. Say it to visitors too: `app/privacy.html` lists every service the pages reach and what leaves the site, so a new exception is a new entry there as well, with the page's "last checked" date moved.
5. **Let DAST keep flagging the relaxed pages.** A scanner flagging a documented exception is correct behaviour, because that's how you find *un*documented relaxations later. The DAST workflow on this repo consults this file via [the DAST gate module](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/dast_gate.py): ZAP CSP findings whose URL path is listed under `## Exceptions` below are reported separately and do **not** fail the build, while any non-CSP finding or any High-severity (riskcode 3) CSP finding still blocks. PR comments call out the swallowed findings so they stay visible in review.

This pattern is what this site does for Giscus. If you're adopting SlopStopper and need to admit GTM or any other third-party, copy the shape below.

## Schema

Each exception is a `### /path` heading under `## Exceptions` followed by these fields:

| Field | Purpose |
| --- | --- |
| `**Origin allowed:**` | One or more origins added to the CSP for this path |
| `**Directives added:**` | Which CSP directives changed (script-src, frame-src, style-src, …), with what each now allows |
| `**Loader SRI:**` | `sha384-…` hash of the external script, or `n/a` if SRI is not applicable / unsupported |
| `**Why:**` | One sentence on what feature this enables and why a third-party is required |
| `**Approved by:**` | PR number where this was reviewed |
| `**Data leaving site:**` | What visitor data the third-party will receive (IP, UA, GitHub identity, page URL, etc.) |
| `**Refresh policy:**` | When and how to update the SRI hash |

The check parser is literal, so keep the field labels exactly as above, and give every field a value.

Between them the first two fields list everything the path's policy allows beyond `'self'`, written as the policy writes it: an origin, a bare host (`cdn.example.com`), a scheme (`data:`, `https:`), `*`, or a keyword such as `'unsafe-inline'`. One that is allowed and not listed is drift.

A `### /*` entry is checked the same way against the site-wide policy. It is optional, and it has a cost: see [Site-wide baseline](https://slopstopper.dev/docs/security/csp-exceptions.html#site-wide-baseline).

## Computing an SRI hash

```sh
curl -sSL https://giscus.app/client.js | openssl dgst -sha384 -binary | openssl base64 -A
# prepend "sha384-" to the output
```

Re-run when the widget breaks after a third-party release.

---

## Site-wide baseline

The `/*` entry in `worker/headers.json` is the policy every page gets. It allows one origin that is not this site:

- **Origin allowed:** `https://static.cloudflareinsights.com`
- **Directives added:** `script-src https://static.cloudflareinsights.com`. Nothing else: with Cloudflare's automatic setup the beacon reports to this site's own `/cdn-cgi/rum`, which `default-src 'self'` already allows
- **Loader SRI:** n/a in this repo. Cloudflare adds the `<script>` tag to each page as it serves it and puts its own `integrity` hash on the tag, so there is no hash here to refresh
- **Why:** [Cloudflare Web Analytics](https://developers.cloudflare.com/web-analytics/) counts page views and measures load performance for real visitors. Cloudflare injects the beacon into every HTML page on the production zone, so it cannot be scoped to one path; blocked, it logs a console error on every page and collects nothing
- **Approved by:** the pull request that added this section (see `git log -S static.cloudflareinsights.com -- worker/headers.json`)
- **Data leaving site:** nothing leaves for a third-party origin beyond the script download, which gives `static.cloudflareinsights.com` the visitor's IP and User-Agent. The beacon then reports each page view and its load timings to Cloudflare through this site's own address. It sets no cookies. `app/privacy.html` says the same to visitors
- **Refresh policy:** none. To stop using it, turn Web Analytics off for the zone in the Cloudflare dashboard and remove the origin from both entries in `worker/headers.json` in the same pull request

This is not an entry under `## Exceptions`, on purpose. An exception tells the DAST gate to let Medium CSP findings through on its path, and a site-wide one would do that for every page. The baseline gets no such allowance: a CSP finding on it fails DAST like any other. The one accepted finding is on Cloudflare's own `/cdn-cgi/` paths, which the scan requests because pages like this one name them. The Worker never serves those and so cannot put headers on them; `.zap/rules.tsv` accepts "CSP Header Not Set" under `/cdn-cgi/` alone. Every per-path entry below repeats the baseline origin, because a per-path policy replaces the site-wide one rather than adding to it.

---

## Exceptions

### `/feedback.html`

- **Origin allowed:** `https://giscus.app`, plus the site-wide baseline's `https://static.cloudflareinsights.com` (this path's policy replaces the baseline, so it repeats it)
- **Directives added:** `script-src https://giscus.app`, `frame-src https://giscus.app`, `style-src 'unsafe-inline' https://giscus.app` (Giscus loader injects `https://giscus.app/default.css` into the parent page; without this allow-list entry the iframe loads but collapses to zero height)
- **Loader SRI:** `sha384-UwLZGbJGvkTzz0719+xEzUm/idqwzs0yZN8aB9Se5vUXHbyRyDWw9yqZTIsOsJ7x` (last refreshed when this exception was added; see refresh policy below)
- **Why:** Embedded GitHub Discussions comments via [Giscus](https://giscus.app) so visitors can leave feedback directly on the page without leaving the site
- **Approved by:** PR introducing the feedback page (see `git log app/feedback.html`)
- **Data leaving site:**

  - Nothing until the visitor presses "Load comments from Giscus": `app/feedback.js` inserts the loader on that click, so reading the page sends nothing to `giscus.app`
  - After the click: visitor IP, User-Agent and referrer go to `giscus.app` when the iframe is fetched
  - For commenters: GitHub identity (login, avatar URL) goes to `giscus.app` and back to `github.com` when posting
  - Nothing else beyond the site-wide analytics beacon described under the baseline above
- **Refresh policy:**

  - The SRI hash above must be refreshed when Giscus publishes a new release of their loader script. Refresh procedure:

    1. Recompute the hash with the `curl … openssl` command above
    2. Update the `integrity` value in `app/feedback.js` (the loader is inserted from there, not from a `<script>` tag in the page)
    3. Update the `**Loader SRI:**` line above to match
    4. Open a PR, and the `ss:hygiene:csp-exceptions` check will green-light when both sides match
  - The COOP/COEP overrides on this path (`same-origin-allow-popups` / `unsafe-none`) are also part of this exception, so the GitHub OAuth popup can communicate back during sign-in
- **Fallback if Giscus is unavailable or SRI mismatch:** The page renders a static link to the Feedback discussion category (`https://github.com/hungovercoders/slopstopper/discussions/categories/feedback`) so visitors can still reach the same destination

> **Note on the `/feedback` pretty URL.** Netlify used to serve `/feedback` implicitly from `/feedback.html`, which required a duplicate exception entry. On Cloudflare, `worker/index.ts` redirects `/feedback` → `/feedback.html` with a 301, so a single entry for the canonical `.html` path covers both visit shapes.

---

## Adopters: how to use this in your own repo

1. Keep your default `/*` entry in `worker/headers.json` (or your host's equivalent) strict by default

   - On a host that can't send headers, the CSP is a `<meta>` tag per page: set `headers.format: meta` with `headers.source` at the built HTML root. The policy most pages share is the baseline; a page allowing an extra origin is the exception to document here
2. Add a new entry per page that needs a relaxation; **list the full replacement directives**, not just additions
3. Add an entry to this file mirroring the schema above
4. Install `ss-hygiene-csp-exceptions-check.yml` via the SlopStopper installer so its check enforces drift between `worker/headers.json` and this file
5. Keep DAST in your pipeline. The SlopStopper DAST gate (`cli/slopstopper/dast_gate.py`) already consults this file: Medium-severity CSP findings on documented paths are surfaced in the PR comment but do **not** block the build. Undocumented relaxations still fail DAST, as does any non-CSP finding or any High-severity finding (even CSP, even on a documented path)
6. If your repo has no third-party widgets, you can ignore this file entirely, because the DAST gate handles its absence as "no exceptions" and blocks all riskcode ≥ 2 findings normally

[Security](https://slopstopper.dev/docs/security/index.html) · [API Headers & CORS](https://slopstopper.dev/docs/security/api-headers.html) · [CSP exceptions](https://slopstopper.dev/docs/security/csp-exceptions.html) · [Dynamic Application Security Testing (DAST)](https://slopstopper.dev/docs/security/dast.html) · [HTTPS Redirect and HSTS](https://slopstopper.dev/docs/security/https.html) · [Licence Inventory](https://slopstopper.dev/docs/security/licences.html) · [Static Application Security Testing (SAST)](https://slopstopper.dev/docs/security/sast.html) · [Secrets Detection](https://slopstopper.dev/docs/security/secrets.html) · [Dependency Vulnerability Scanning](https://slopstopper.dev/docs/security/vulnerability.html)
