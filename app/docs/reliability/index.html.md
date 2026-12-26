# Reliability Testing

📚 Docs · Reliability

[Docs](https://slopstopper.dev/docs.html) › Reliability

## Overview

The checks that prove the deployed site or API works for a visitor, each run against any reachable URL. Smoke, broken links, API health and API latency are covered below; eight more have a page each.

## Routes

| When you are… | Do this |
| --- | --- |
| fixing an axe-core finding or tuning the WCAG audit | Read [ACCESSIBILITY.md](https://slopstopper.dev/docs/reliability/accessibility.html), the audit, its thresholds and report |
| fixing a broken user journey, or adding journeys specific to your site | Read [E2E.md](https://slopstopper.dev/docs/reliability/e2e.html), the nav, anchor, disclosure and back-button walk |
| tuning Lighthouse budgets or debugging a Core Web Vitals failure | Read [CWV.md](https://slopstopper.dev/docs/reliability/cwv.html), Lighthouse CI configuration and the budget files |
| fixing a missing or wrong SEO / social-share metatag | Read [SEO.md](https://slopstopper.dev/docs/reliability/seo.html), what the metatag audit asserts |
| adding or fixing the site's `llms.txt` | Read [LLMS_TXT.md](https://slopstopper.dev/docs/reliability/llms-txt.html), the llmstxt.org shape the check asserts |
| offering pages as markdown to AI agents, or when that check fires | Read [AGENT_MARKDOWN.md](https://slopstopper.dev/docs/reliability/agent-markdown.html), the three routes and what fails |
| changing `robots.txt`, or when the de-index guard fires | Read [ROBOTS_TXT.md](https://slopstopper.dev/docs/reliability/robots-txt.html), discoverability rules and the guard |
| adding pages, or when the sitemap drift check fires | Read [SITEMAP.md](https://slopstopper.dev/docs/reliability/sitemap.html), completeness + drift against the served site |

## Checks

Every reliability check, generated from the CLI's registry by `task contributing:tables`:

| Check | Run it | Workflow | What it does |
| --- | --- | --- | --- |
| `reliability:accessibility` | `task ss:reliability:accessibility` | `ss-reliability-accessibility-check.yml` | Accessibility audit (Playwright + axe-core wrapper). |
| `reliability:agent-markdown` | `task ss:reliability:agent-markdown` | `ss-reliability-agent-markdown-check.yml` | Markdown-for-agents audit (in-CLI implementation). |
| `reliability:api-health` | `task ss:reliability:api-health` | `ss-reliability-api-health-check.yml` | API health/readiness endpoint audit (in-CLI implementation). |
| `reliability:api-latency` | `task ss:reliability:api-latency` | `ss-reliability-api-latency-check.yml` | API latency + payload budget audit (in-CLI implementation). |
| `reliability:broken-links` | `task ss:reliability:broken-links` | `ss-reliability-broken-links-check.yml` | Broken-link checks (Playwright wrapper). |
| `reliability:cwv` | `task ss:reliability:cwv` | `ss-reliability-core-web-vitals.yml` | Core Web Vitals audit (Lighthouse CI wrapper). |
| `reliability:e2e` | `task ss:reliability:e2e` | `ss-reliability-e2e-check.yml` | End-to-end user journeys against a live URL (Playwright wrapper). |
| `reliability:llms-txt` | `task ss:reliability:llms-txt` | `ss-reliability-llms-txt-check.yml` | llms.txt AI-discoverability audit (in-CLI implementation). |
| `reliability:robots-txt` | `task ss:reliability:robots-txt` | `ss-reliability-robots-txt-check.yml` | robots.txt discoverability + de-index guard audit (in-CLI implementation). |
| `reliability:seo` | `task ss:reliability:seo` | `ss-reliability-seo-check.yml` | SEO + social-share metatag audit (in-CLI implementation). |
| `reliability:sitemap` | `task ss:reliability:sitemap` | `ss-reliability-sitemap-check.yml` | sitemap.xml completeness + drift audit (in-CLI implementation). |
| `reliability:smoke` | `task ss:reliability:smoke` | `ss-reliability-smoke-tests.yml` | Smoke tests against a live URL (Playwright wrapper). |

## Configuration (env vars)

Every reliability check takes its base URL as a positional argument (`task ss:reliability:<check> -- https://host/`; a sub-path such as `https://user.github.io/proj/` is kept, and every page path is resolved under it) or from `<CHECK>_TEST_URL`. Accessibility and broken-links also read `SMOKE_TEST_URL` when their own variable is unset. With no URL from any of these a check exits 2 and names the variable it wants; none falls back to a local address. Each check's own variables (pages, thresholds, paths) are in its section below or its doc: [ACCESSIBILITY.md](https://slopstopper.dev/docs/reliability/accessibility.html), [E2E.md](https://slopstopper.dev/docs/reliability/e2e.html), [CWV.md](https://slopstopper.dev/docs/reliability/cwv.html), [SEO.md](https://slopstopper.dev/docs/reliability/seo.html), [LLMS_TXT.md](https://slopstopper.dev/docs/reliability/llms-txt.html), [ROBOTS_TXT.md](https://slopstopper.dev/docs/reliability/robots-txt.html), [SITEMAP.md](https://slopstopper.dev/docs/reliability/sitemap.html). `.slopstopper.yml` (`pages.*`, `api.*`, `reliability.*`) is the committed form of the same settings.

## API Health Check

The API-shaped analogue of the smoke test. Smoke drives a browser over HTML pages; this probes the one endpoint an API is expected to expose for exactly this purpose, and asserts the contract around it.

**Why not just point smoke at `/health`:** smoke asserts DOM-shaped things that a JSON endpoint will never satisfy, such as a `<title>`, a linked stylesheet and a shareable og-image. A health endpoint also has assertions of its own. `{"status": "degraded"}` returned with HTTP 200 is a **pass** to any reachability probe and a **failure** here, which is the whole reason a health endpoint returns a body at all.

### What it checks

| Assertion | Hard fail? | Knob |
| --- | --- | --- |
| Endpoint reachable | yes | none |
| Status code matches | yes | `api.health.expect_status` (default 200) |
| JSON content-type (`application/json`, `+json` suffixes) | yes | `api.health.require_json` |
| Body parses as JSON and is non-empty | yes | `api.health.require_json` |
| An empty body | only with `require_json`, or with fields declared | a `204`/`205` answer has no body and passes; `require_json: false` asserts nothing about the body |
| Declared fields present (dot-paths, e.g. `deps.db`) | yes | `api.health.require_fields` |
| Declared fields match an expected value | yes | `api.health.expect_fields` |
| Response time | only with a budget set | `api.health.max_response_ms` |

### Configuration

```yaml
# .slopstopper.yml
api:
  base_path: ''          # prefix the API is served under, e.g. /api/v1
  health:
    path: /health        # unset → the check skips gracefully (exit 0)
    expect_status: 200
    require_json: true
    require_fields: [status, deps.db]
    expect_fields:
      status: ok
    max_response_ms:     # unset → timing reported, never enforced
```

With `api.health.path` unset the check exits 0 with a note, which is the same contract as [`hygiene:csp-exceptions`](https://slopstopper.dev/docs/security/index.html#csp-exceptions) with `headers.source: null`. An unconfigured check is not a failing check, so a fresh install's first PR is green.

### Running locally

```sh
# Pass the base URL positionally (works for any reliability check)
task ss:reliability:api-health -- https://api.example.com

# Override config from the command line
task ss:reliability:api-health -- https://api.example.com \
  --path /readyz --expect-status 204 --max-response-ms 500

# Or set the env var
API_HEALTH_TEST_URL=https://api.example.com task ss:reliability:api-health
```

Report: `.ss/reports/api-health/api-health-report.{md,json}`.

### Running in CI

`ss-reliability-api-health-check.yml` audits `urls.preview` on pull requests and `urls.production` on pushes to main, schedules, `deployment_status` events and the Cloudflare post-deploy dispatch. Unlike the browser checks it **never builds and serves the repo locally**, because an API isn't a static bundle `slopstopper serve` can host, and guessing a start command would be worse than not guessing. With neither URL configured the PR run emits a notice and skips; the deployed-main and scheduled runs still cover the endpoint.

The check ships under the `api` [project-shape profile](https://slopstopper.dev/docs/architecture/profiles.html), and under `ui` once the repo shows an API (a spec, a server framework or an API check configured under `api.*`). It stays inert until configured.

## API Latency Check

The API-shaped analogue of Core Web Vitals. There is no rendering on a JSON API, so the equivalent question is narrower and more answerable: how long does the endpoint take to answer, and how much does it send back. Each configured path is sampled several times; the check reports the **median**, the **slowest** sample and the response size.

**Why not p95:** five samples cannot support a 95th percentile, and calling `max()` a percentile would dress up one noisy reading as statistics. Budgets gate on the **median**, which resists flakes because one slow sample from a shared CI runner moves the maximum and not the middle. `slowest_ms` is an opt-in tail ceiling for anyone who wants one.

### What it checks

| Assertion | Hard fail? | Knob |
| --- | --- | --- |
| Every sample completes | yes | none |
| Status is 2xx/3xx | yes | none |
| Median response time | only with a budget set | `api.latency.median_ms` |
| Slowest sample | only with a budget set | `api.latency.slowest_ms` |
| Response size | only with a budget set | `api.latency.max_bytes` |

Reachability is the floor and never opt-in: a 500 that answers in 3ms is not fast, and a timing from a connection error is not a measurement. Everything else is advisory until you set a budget.

### Configuration

```yaml
# .slopstopper.yml
api:
  base_path: ''          # prefix the API is served under, e.g. /api/v1
  latency:
    paths: []            # empty → the check skips gracefully (exit 0)
    samples: 5           # measured requests per endpoint
    warmup: 1            # discarded first requests (DNS, TLS, cold start)
    median_ms:           # unset → timings reported, never enforced
    slowest_ms:
    max_bytes:
```

Warmup requests are thrown away rather than averaged in: the first hit pays for DNS, the TCP and TLS handshake and whatever cold start the platform imposes, none of which is the steady-state latency a budget is about. The measured samples reuse the connection the warmup opened, so they time the request alone. Two cases still open a connection per sample, and their timings include the handshake: a run behind a proxy (`HTTPS_PROXY`), and an endpoint that answers with a redirect.

**Derive budgets from numbers you have observed, not from numbers that sound right.** A guessed budget on a shared runner is noise, and a check people learn to ignore is worse than no check. Run it with no budgets for a week, read the reports, then set one.

### Running locally

```sh
task ss:reliability:api-latency -- https://api.example.com

# Override config from the command line
task ss:reliability:api-latency -- https://api.example.com \
  --path /v1/items --samples 9 --median-ms 400 --max-bytes 200000

# Or set the env vars
API_LATENCY_TEST_URL=https://api.example.com \
  API_LATENCY_PATHS=/health,/v1/items task ss:reliability:api-latency
```

Report: `.ss/reports/api-latency/api-latency-report.{md,json}`.

### Running in CI

`ss-reliability-api-latency-check.yml` resolves its URL exactly as the API health workflow does (`urls.preview` on pull requests, `urls.production` on main, schedules, `deployment_status` events and the Cloudflare post-deploy dispatch) and never builds or serves the repo locally.

One caveat specific to this check: **timings from a preview environment are not timings from production.** A cold-started preview deploy is slower and noisier. Either set budgets loose enough for it, or leave them unset on PRs and rely on the scheduled production run.

Ships under `api`, and under `ui` once the repo shows an API (see [profiles](https://slopstopper.dev/docs/architecture/profiles.html)). Inert until configured.

## Broken Link Checks

The broken-link check can run against any site you provide via `BROKEN_LINKS_TEST_URL`. It visits each path in `BROKEN_LINKS_PAGES`, collects all anchor links, keeps only same-origin HTTP(S) links, then asserts each destination returns a non-4xx/5xx status. Each page is its own test, so pages are scanned in parallel (see [Pages checked at once](https://slopstopper.dev/docs/reliability/index.html#pages-checked-at-once)) and a failure names the page: `/missing.html returned 404 (linked from /about)`. A page's links are requested eight at a time with 15 seconds each, and the test's time limit grows with the number of links, so a page with hundreds of them is not cut off at Playwright's default 30 seconds. A link that does not answer in time is reported as broken. External links are intentionally skipped to reduce noise from third-party outages, rate limits, or bot protections outside your control.

### Running broken-link checks locally

```sh
# Pass URL directly
task ss:reliability:broken-links -- https://your-site.example.com

# Or set environment variables
BROKEN_LINKS_TEST_URL=https://your-site.example.com \
BROKEN_LINKS_PAGES="/,/features.html,/tools.html" \
task ss:reliability:broken-links
```

### Running broken-link checks in CI

```sh
BROKEN_LINKS_TEST_URL=https://your-site.example.com \
BROKEN_LINKS_PAGES="/,/features.html,/tools.html" \
task ss:reliability:broken-links -- --ci
```

For live `slopstopper.dev`, the workflow seeds `/,/features.html,/tools.html` so links from the three main pages are validated on every scheduled/deploy/PR run.

## Smoke Tests

Smoke tests are lightweight, critical-path tests that verify a deployed site is functioning correctly. These tests run against live URLs (production or staging) and check for:

- Page availability (200 status codes)
- Core navigation functionality
- Asset loading
- Response times
- Critical content rendering

### Running smoke tests locally

```sh
# Pass URL as a positional argument (works for any reliability check)
task ss:reliability:smoke -- https://your-site.example.com

# Add --ci for retries + HTML report + a worker per core
task ss:reliability:smoke -- https://your-site.example.com --ci

# Or set the env var (handy when chaining `BROKEN_LINKS_PAGES=… SMOKE_TEST_URL=…`)
SMOKE_TEST_URL=https://your-site.example.com task ss:reliability:smoke
```

`task ss:reliability:smoke` shells through to `slopstopper run reliability:smoke`, which launches the bundled Playwright spec via the config baked into the `slopstopper-cli` wheel. The config is [`cli/slopstopper/data/playwright.config.js`](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/playwright.config.js) and the spec is [`cli/slopstopper/data/tests/smoke.spec.ts`](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/tests/smoke.spec.ts). Adopters don't vendor those files; the CLI owns them. To customise, run `slopstopper templates eject playwright.config.js` to drop an editable copy into `.ss/`; the CLI picks `.ss/<filename>` up automatically. Each run copies the resolved config and spec (your override if there is one, else the bundled file) into `.ss/.run/` so Playwright can reach your `node_modules`; that directory ignores itself and is rewritten on every run, so don't edit it.

### Running in CI

The canonical shape is the ready-to-run workflow the installer copies to [`.github/workflows/ss-reliability-smoke-tests.yml`](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-smoke-tests.yml). It runs on PRs, pushes to `main` (skipped where [the deploy's run covers them](https://slopstopper.dev/docs/architecture/index.html#what-the-outer-loop-leaves-out)), a six-hourly schedule, `deployment_status` events, and `workflow_dispatch` (which is how `ss-cloudflare-deployed.yml` runs it after a Workers Builds deploy); on failure it opens (or updates) a tracking issue, and on recovery it closes it. The job calls:

```yaml
- name: Run smoke tests
  run: task ss:reliability:smoke -- ${{ steps.url.outputs.url }} --ci
```

That is the same Task command you ran locally, with the positional URL resolved from the trigger context.

### What the Smoke Tests Check

1. **Homepage Availability** - Ensures the main page loads with 200 status
2. **Secondary Pages** - Verifies all critical pages are accessible
3. **Navigation** - Tests basic user navigation flows
4. **Static Assets** - Fails when one of the page's own stylesheets, scripts, images, fonts or media files answers 4xx/5xx or does not load. Assets on another origin are not judged
5. **Performance** - Validates pages load within acceptable timeframes (\< 5s)
6. **Error Detection** - Fails on an uncaught exception, and on a `console.error` from the site's own pages and scripts (`smoke.console_errors: false` allows those; a third-party script's are never counted)

### Test configuration

The portable spec is configured via [`cli/slopstopper/data/playwright.config.js`](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/playwright.config.js), which is bundled in the `slopstopper-cli` wheel. `testDir: './tests'` resolves to `.ss/.run/tests/`, where each run stages the spec, so SlopStopper's specs never collide with your own `tests/` directory. An ejected config is staged there too, so any relative path in it resolves from `.ss/.run/`. To customise, eject an editable copy into your repo's `.ss/` directory:

```sh
slopstopper templates eject playwright.config.js
```

The CLI's template resolver prefers `.ss/<filename>` over the bundled version, so edits to the ejected copy take effect immediately.

### Pages checked at once

Smoke, e2e, accessibility and broken-links open several pages in parallel: one per core in CI (`--ci`), where the check is all the runner is doing, and Playwright's default of half the cores on your machine. `reliability.workers` in `.slopstopper.yml` sets it, as a count or a share of the cores:

```yaml
reliability:
  workers: 1        # or 2, or 50%
```

`PLAYWRIGHT_WORKERS` in the environment wins over the key. Set `1` when parallel requests trip a rate limit or a WAF on the audited site. An ejected config under `.ss/` overrides the bundled one, so a copy ejected by an earlier release still says `workers: 1` in CI: delete it, then eject again and re-apply your edits if you still need them.

### How the local server routes

On a pull request these checks audit your build on `slopstopper serve`, so it has to route like the host you deploy to. `serve.html_handling` in `.slopstopper.yml` (or `SERVE_HTML_HANDLING`) picks how:

| Value | `/about` | `/docs` | `/docs/` | For |
| --- | --- | --- | --- | --- |
| `auto` (default) | serves the HTML file of that name | 301 to `/docs/` | serves that directory's index page | Cloudflare Pages, Netlify, GitHub Pages and most static hosts |
| `none` | 404 | 404 | 404 | a host with no HTML handling: only the file the URL names is served, and `/` is `/index.html` |

The redirect matters for links: served at `/docs`, a page's `href="guide.html"` would resolve to `/guide.html`, a broken link that does not exist on the host.

### Adding pages to the smoke check

The portable smoke spec at [`cli/slopstopper/data/tests/smoke.spec.ts`](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/tests/smoke.spec.ts) iterates over `SMOKE_PAGES`. Adding coverage is an env var, not a code change:

```sh
SMOKE_TEST_URL=https://your-site.example.com \
  SMOKE_PAGES="/,/login,/pricing,/about" \
  task ss:reliability:smoke
```

For assertions beyond "page returns 200 and loads cleanly" (e.g. specific element visibility), add your own specs under your repo's own `tests/` directory. A `playwright.config.js` you write in your repo root picks those up; SlopStopper's bundled config does not.

### Troubleshooting

- CI installs Chromium through one composite action, [`.github/actions/ss-playwright`](https://github.com/hungovercoders/slopstopper/blob/main/.github/actions/ss-playwright/action.yml): the browser with `npx playwright install chromium`, five minutes per attempt and one retry, so a stalled download fails the job instead of holding it for hours. The system packages (`npx playwright install-deps chromium`) are a separate, bounded step that runs on self-hosted runners only: a GitHub-hosted image already carries every library Chromium needs, and the phase spent its minutes on fonts no check uses. Pass `install-deps: true` to the action to force it, `false` to skip it everywhere.
- The browser directory (`~/.cache/ms-playwright`) is cached on the Playwright version `npm ci` resolved, so a second run on the same version skips the download and a lockfile bump downloads afresh. Restore and save are separate steps: a completed download is saved whatever the check's verdict, so a red PR re-runs warm, and a stalled restore gives up after two minutes rather than ten. To discard a cache by hand, delete it under the repo's Actions → Caches.
- Timeouts and retries live in the bundled Playwright config: `slopstopper templates eject playwright.config.js` and edit the copy under `.ss/`.

[Reliability Testing](https://slopstopper.dev/docs/reliability/index.html) · [Accessibility Monitoring](https://slopstopper.dev/docs/reliability/accessibility.html) · [Markdown for Agents Check](https://slopstopper.dev/docs/reliability/agent-markdown.html) · [Core Web Vitals](https://slopstopper.dev/docs/reliability/cwv.html) · [E2E Journeys](https://slopstopper.dev/docs/reliability/e2e.html) · [llms.txt AI-Discoverability Check](https://slopstopper.dev/docs/reliability/llms-txt.html) · [robots.txt Discoverability Check](https://slopstopper.dev/docs/reliability/robots-txt.html) · [SEO & Social-Share Metatag Check](https://slopstopper.dev/docs/reliability/seo.html) · [sitemap.xml Completeness + Drift Check](https://slopstopper.dev/docs/reliability/sitemap.html)
