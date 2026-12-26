# What the suite checks.

Features

Each check is one GitHub Actions workflow in your repo and one `task ss:<loop>:<check>` command on your machine, running the same code. Each tab lists the checks in a loop and the workflow behind each. The last tab shows how this site deploys, which the suite leaves to your host.

[Profiles](https://slopstopper.dev/features.html#profiles) · [What feedback looks like](https://slopstopper.dev/features.html#feedback) · [Inner & outer loop](https://slopstopper.dev/features.html#loops)

## The five loops

[🔒 Security](https://slopstopper.dev/features.html#security) [✅ Reliability](https://slopstopper.dev/features.html#reliability) [🧹 Hygiene](https://slopstopper.dev/features.html#hygiene) [🤖 Operational](https://slopstopper.dev/features.html#operational) [🚀 Deployment](https://slopstopper.dev/features.html#deployment)

## 🔒 Security

Block vulnerable code and leaked credentials before they merge, with static analysis, dynamic scanning, secrets detection and dependency CVE checks on every change.

- **SAST.** Semgrep flags vulnerabilities in source code before merge
- **DAST.** OWASP ZAP probes a running site for common web vulnerabilities, or an API through its OpenAPI spec
- **Secrets.** Gitleaks scans every commit for accidentally committed credentials
- **Dependencies.** Trivy checks every dependency for known CVEs
- **API Headers & CORS.** Audits a JSON API's response headers and CORS policy, such as a wildcard origin sent with credentials
- **HTTPS redirect & HSTS.** Asks the deployed site whether plain `http://` redirects to https and whether the https response sends `Strict-Transport-Security`
- **Licences.** Every resolved dependency's licence against your allowlist; the dependency review judges what each PR adds

[Learn more about Security →](https://slopstopper.dev/docs/security/index.html)

### What runs, and how it is wired

**SAST (Semgrep)**

```yaml
name: SlopStopper · SAST Analysis
    on:
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
    jobs:
      sast:
        name: Static Application Security Testing with Semgrep
        runs-on: ubuntu-latest
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
            with:
              tools: semgrep   # the version pinned in the action
          - run: task ss:security:sast
          - if: github.event_name == 'pull_request'
            run: slopstopper emit security:sast --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-sast-check.yml)

**DAST (OWASP ZAP)**

```yaml
name: SlopStopper · DAST Analysis
    on:
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
      deployment_status:
      schedule: [{ cron: '30 7 * * *' }]
      workflow_dispatch: { inputs: { url: { type: string } } }
    jobs:
      dast:
        name: Dynamic Application Security Testing with OWASP ZAP
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci && npm run build && slopstopper serve &
          - run: task ss:security:dast -- http://localhost:8080
          - if: github.event_name == 'pull_request'
            run: slopstopper emit security:dast --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-dast-check.yml)

**Secrets (Gitleaks)**

```yaml
name: SlopStopper · Secrets Detection
    on:
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
    jobs:
      secrets:
        name: Detect Secrets with Gitleaks
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
            with: { fetch-depth: 0 }
          - uses: ./.github/actions/ss-setup
            with:
              tools: gitleaks   # pinned, and checked against its SHA-256
          - run: task ss:security:secrets
          - if: github.event_name == 'pull_request'
            run: slopstopper emit security:secrets --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-secrets-check.yml)

**Dependencies (Trivy + Dependency Review)**

```yaml
name: SlopStopper · Dependency Vulnerability Scan
    on:
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
    jobs:
      dependencies:
        name: Scan Dependencies with Trivy
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
            with:
              tools: trivy   # pinned, and checked against its SHA-256
          - run: task ss:security:vulnerability:all
          - if: github.event_name == 'pull_request'
            run: slopstopper emit security:vulnerability:all --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-vulnerability-all-check.yml)  
[View dependency-review workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-vulnerability-new-check.yml)

**Licences (the whole resolved tree)**

```yaml
name: SlopStopper · Licence Inventory
    on:
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
    jobs:
      licences:
        name: Judge dependency licences
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: task ss:security:licences   # package-lock.json + pip inspect, no tool
          - if: github.event_name == 'pull_request'
            run: slopstopper emit security:licences --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-licences-check.yml)

## ✅ Reliability

Check that the deployed site or API works: pages serve, navigation works, load time and accessibility are within budget, search engines and assistants can find the pages, and the API honours its contract. Each check runs against a local build on each PR and against the live URL after each deploy.

- **Smoke Tests.** Every listed page serves and renders
- **E2E Journeys.** Playwright walks every nav link, anchor, disclosure and the back button from each start page
- **Broken-Link Checks.** Crawls internal anchors from key pages and fails on 4xx/5xx destinations
- **Accessibility.** Axe-core audits every page against WCAG 2.1 AA
- **Core Web Vitals.** Lighthouse CI measures LCP, INP and CLS
- **SEO & Social-Share.** Lighthouse SEO budget + OpenGraph / Twitter Card / canonical presence check
- **llms.txt.** Validates the `/llms.txt` AI-discoverability map (llmstxt.org): H1 title, summary and links to key content
- **Markdown for agents.** Asks each page for a markdown version of itself (`Accept: text/markdown`, a `rel="alternate"` link or a `.md` twin) and fails one that is offered and is not the page
- **robots.txt.** Guards against an accidental blanket `Disallow: /` that de-indexes the whole site, and requires a `Sitemap:` pointer
- **sitemap.xml.** Crawls the site and cross-checks the sitemap: a reachable page missing from it, or an entry that 404s, fails
- **API Health.** Probes a JSON API's health endpoint and asserts its contract: status, content type and the body fields you declare
- **API Latency.** Samples each endpoint and gates on the median response time and payload size

[Learn more about Reliability →](https://slopstopper.dev/docs/reliability/index.html)

### What runs, and how it is wired

**Smoke Tests (Playwright)**

```yaml
name: SlopStopper · Reliability Smoke Tests
    on:
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
      deployment_status:
      schedule: [ { cron: '17 */6 * * *' } ]   # every six hours
    jobs:
      smoke-test:
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:smoke -- --ci
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:smoke --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-smoke-tests.yml)

**E2E Journeys (Playwright)**

```yaml
name: SlopStopper · E2E Check
    on:
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
      deployment_status:
      schedule: [ { cron: '13 5 * * *' } ]   # daily
    jobs:
      e2e:
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - uses: ./.github/actions/ss-playwright
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:e2e -- --ci
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:e2e --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-e2e-check.yml)

**Broken-Link Checks**

```yaml
name: SlopStopper · Reliability Broken Links
    on:
      pull_request: { branches: [main] }
      push:         { branches: [main] }
      deployment_status:
      schedule: [ { cron: '9 8 * * *' } ]
    jobs:
      broken-links:
        runs-on: ubuntu-latest
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:broken-links -- --ci
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:broken-links --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-broken-links-check.yml)

**Accessibility (axe-core)**

```yaml
name: SlopStopper · Accessibility Check
    on:
      pull_request:      { branches: [main] }
      push:              { branches: [main] }
      deployment_status:
      schedule: [ { cron: '19 6 * * *' } ]    # daily
    jobs:
      a11y:
        name: Accessibility Audit (axe-core / WCAG 2.1 AA)
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:accessibility -- --ci
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:accessibility --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-accessibility-check.yml)

**Core Web Vitals (Lighthouse CI)**

```yaml
name: SlopStopper · Core Web Vitals
    on:
      deployment_status:
      schedule: [ { cron: '23 0 * * *' } ]   # nightly prod
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
    jobs:
      cwv:
        name: Core Web Vitals (Lighthouse CI)
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci && npm run build
          - run: slopstopper serve &
          - run: task ss:reliability:cwv -- --url http://localhost:8080
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:cwv --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-core-web-vitals.yml)

**SEO & Social-Share (OpenGraph + Twitter Card)**

```yaml
name: SlopStopper · SEO Metatag Check
    on:
      pull_request: { branches: [main] }
      push:         { branches: [main] }
      deployment_status:
      schedule: [ { cron: '43 7 * * *' } ]    # daily
    jobs:
      seo:
        name: SEO Metatag Audit (OpenGraph + Twitter Card + canonical)
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:seo   # title, description, canonical,
                                                   # og:*, twitter:*, og:image fetch
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:seo --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-seo-check.yml)

**llms.txt (AI-discoverability)**

```yaml
name: SlopStopper · llms.txt Check
    on:
      pull_request: { branches: [main] }
      push:         { branches: [main] }
      deployment_status:
      schedule: [ { cron: '26 7 * * *' } ]    # daily
    jobs:
      llms-txt:
        name: llms.txt AI-discoverability audit
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:llms-txt -- --check-links   # H1, summary,
                                                   # links present + reachable
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:llms-txt --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-llms-txt-check.yml)

**Markdown for agents**

```yaml
name: SlopStopper · Agent Markdown Check
    on:
      pull_request: { branches: [main] }
      push:         { branches: [main] }
      deployment_status:
      schedule: [ { cron: '41 7 * * *' } ]    # daily
    jobs:
      agent-markdown:
        name: Markdown for agents audit
        steps:
          - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:agent-markdown -- "$TARGET_URL"   # Accept: text/markdown,
                                                   # rel=alternate link, .md twin
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:agent-markdown --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-agent-markdown-check.yml)

**robots.txt (discoverability + de-index guard)**

```yaml
name: SlopStopper · robots.txt Check
    on:
      pull_request: { branches: [main] }
      push:         { branches: [main] }
      deployment_status:
      schedule: [ { cron: '33 7 * * *' } ]    # daily
    jobs:
      robots-txt:
        name: robots.txt discoverability audit
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:robots-txt -- --check-links  # no blanket
                                           # Disallow: / ; Sitemap: present
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:robots-txt --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-robots-txt-check.yml)

**sitemap.xml (completeness + drift)**

```yaml
name: SlopStopper · sitemap Check
    on:
      pull_request: { branches: [main] }
      push:         { branches: [main] }
      deployment_status:
      schedule: [ { cron: '38 7 * * *' } ]    # daily
    jobs:
      sitemap:
        name: sitemap completeness audit
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: npm ci
          - run: npm run build && slopstopper serve &
          - run: task ss:reliability:sitemap -- http://localhost:8080
                        # crawl vs sitemap: no missing pages,
                        # no dead <loc> entries
          - if: github.event_name == 'pull_request'
            run: slopstopper emit reliability:sitemap --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-sitemap-check.yml)

## 🧹 Hygiene

Keep code readable and docs accurate, for people and agents: a complexity cap, docs that are routed and within budget, and no doc that refers to something the repo no longer has.

- **Complexity.** Lizard caps cyclomatic complexity per function (CCN ≤ 15 by default, tunable in `.slopstopper.yml`) across every language it parses
- **Entry Files.** `README.md` and `AGENTS.md` stay under a token budget, and `CLAUDE.md` is exactly `@AGENTS.md`, so an agent's first read is short and routes onward
- **Doc Structure.** Every doc under `docs/` is reachable by an explicit "before you X, read Y" route, within a hop and line limit
- **Doc Accuracy.** No doc links a file, task or workflow the repo no longer has
- **Doc Size.** Reports how the docs are growing. Advisory only
- **CSP Exceptions Drift.** Every per-page relaxation of the Content Security Policy is documented, and the doc matches the headers
- **Privacy Statement.** A site whose host keeps traffic data has a privacy page naming the host, every third-party origin the CSP allows, and a date
- **OpenAPI Drift.** The committed spec matches what the live API serves; the doc-accuracy check for an API
- **Auto-label PRs.** PRs labelled from the paths changed
- **Local pre-push gate.** A git hook runs the fast hygiene checks before every push

[Learn more about Hygiene →](https://slopstopper.dev/docs/hygiene/index.html)

### What runs, and how it is wired

**Complexity (Lizard)**

```yaml
name: SlopStopper · Code Complexity Check
    on:
      pull_request: { branches: [ main ] }
      push:         { branches: [ main ] }
    jobs:
      complexity-check:
        name: Check Code Complexity with Lizard
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup   # Lizard comes with the CLI
          - run: task ss:hygiene:complexity
          - if: github.event_name == 'pull_request'
            run: slopstopper emit hygiene:complexity --target pr-comment
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-complexity-check.yml)

**Doc Structure, Accuracy & Entry Files**

```yaml
name: SlopStopper · Hygiene - Documentation Accuracy Check
    on:
      schedule: [ { cron: '47 6 * * 1' } ]   # weekly
      pull_request:                         # every PR, no paths filter: a deleted
      push:         { branches: [ main ] }  # file anywhere can break a link
```

[View accuracy workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-docs-accuracy-check.yml)  
[View structure workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-docs-structure-check.yml)  
[View size-monitor workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-docs-size-check.yml)  
[View entry-files workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-entry-files-check.yml)

**CSP Exceptions Drift**

```yaml
name: SlopStopper · Hygiene - CSP Exceptions Drift Check
    on:
      pull_request:
      push: { branches: [main] }
    jobs:
      check-csp-exceptions:
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: task ss:hygiene:csp-exceptions
          - if: github.event_name == 'pull_request'
            run: slopstopper emit hygiene:csp-exceptions --target pr-comment
```

Strict `default-src 'self'` CSP is the default. Per-path exceptions (Giscus on `/feedback.html`) must be documented in `CSP_EXCEPTIONS.md` with SRI hashes and a fallback. This check fails the build if `worker/headers.json` and `CSP_EXCEPTIONS.md` disagree.

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-csp-exceptions-check.yml)  
[View the exceptions doc →](https://slopstopper.dev/docs/security/csp-exceptions.html)

**Privacy Statement**

```yaml
name: SlopStopper · Hygiene - Privacy Statement Check
    on:
      pull_request:
      push: { branches: [main] }
    jobs:
      check-privacy:
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
          - run: task ss:hygiene:privacy
          - if: github.event_name == 'pull_request'
            run: slopstopper emit hygiene:privacy --target pr-comment
```

A site with no cookies or analytics still has something to disclose: the host processes each visitor's IP address, and so does any origin the CSP lets a page reach. This check finds `privacy.html` (or `privacy.md`, anywhere in the tree) and fails unless it names the host, each allowed origin and a date. The smoke test adds the footer rule: every audited page links to it. `api` and `library` repos skip it.

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-privacy-check.yml)  
[See this site's statement →](https://slopstopper.dev/privacy.html)

**Auto-label PRs**

```yaml
name: SlopStopper · Hygiene - Auto Label PRs
    on:
      pull_request:
        types: [opened, synchronize, reopened]
    jobs:
      label:
        steps:
          - uses: actions/labeler@8558fd74291d67161a8a78ce36a881fa63b766a9 # v5
            with: { sync-labels: true }
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-auto-label-pr.yml)

**Local pre-push gate**

```sh
# .githooks/pre-push (wired via core.hooksPath by install.sh)
    # Runs the fast static hygiene checks before every push.
    exec mise exec -- task ss:hygiene:test
```

The same `task ss:hygiene:test` that CI runs, so the hook, your terminal and CI run one command. Only the static hygiene subset runs locally (seconds, no server); the server/browser checks stay in CI. `install.sh` won't override an existing `husky` / `lefthook` / `pre-commit` setup; opt out with `--no-hooks`, or bypass a single push with `git push --no-verify`.

[View the hook on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.githooks/pre-push)  
[Inner-loop docs →](https://slopstopper.dev/docs/architecture/index.html)

## 🤖 Operational

The housekeeping around the checks: a red run on `main` raises an issue, and the docs follow the code.

- **Failure Alerts.** A failed workflow run on `main` opens a tracking issue, or updates the open one, and closes it when the run is green again
- **Doc Auto-Updater.** A weekly agent reads what merged and opens a pull request with the doc fixes it implies

[Learn more about the doc updater →](https://slopstopper.dev/docs/hygiene/doc-updater.html)

### What runs, and how it is wired

**Failure Alerts**

```yaml
name: SlopStopper · Raise Issue on Workflow Failure
    on:
      workflow_run:
        workflows: ["SAST Analysis", "DAST Analysis", ...]
        types: [completed]
    jobs:
      raise-issue:
        if: github.event.workflow_run.conclusion == 'failure'
            && github.event.workflow_run.head_branch == 'main'
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-workflow-failure-issue.yml)

See it in action: [🔴 Open issues](https://github.com/hungovercoders/slopstopper/issues?q=is%3Aissue+is%3Aopen+label%3Aworkflow-failure) [✅ Closed issues](https://github.com/hungovercoders/slopstopper/issues?q=is%3Aissue+is%3Aclosed+label%3Aworkflow-failure)

**Doc Auto-Updater (agentic)**

```yaml
name: SlopStopper · Hygiene - Documentation Updater
    on:
      schedule: [ { cron: 'weekly' } ]
      workflow_dispatch:
    safe-outputs:
      create-pull-request:
        title-prefix: "[docs] "
        labels: [documentation, automation]
```

[View workflow on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-doc-updater.md)

See it in action: [🔴 Open PRs](https://github.com/hungovercoders/slopstopper/pulls?q=is%3Apr+is%3Aopen+label%3Aautomation+label%3Adocumentation) [✅ Closed PRs](https://github.com/hungovercoders/slopstopper/pulls?q=is%3Apr+is%3Aclosed+label%3Aautomation+label%3Adocumentation)

## 🚀 Deployment

The suite does not deploy anything. This tab shows how slopstopper.dev itself ships, for anyone on Cloudflare to copy: Workers Builds connected to the repo, with no deploy workflow and no secrets. The one workflow the installer adds on a Cloudflare repo runs the URL checks against each preview and, on `main`, against the live site once a deploy finishes.

- **Production Deploy.** Merges to main trigger an automatic release
- **Preview Deploys.** Every PR gets a unique preview URL as a commit check
- **Auto Cleanup.** Preview deploys are removed automatically on PR close

[Learn more about Deployment →](https://github.com/hungovercoders/slopstopper/blob/main/docs/deployment/README.md)

### What runs, and how it is wired

**wrangler.jsonc**

```yaml
{
      "name": "slopstopper",
      "main": "worker/index.ts",
      "compatibility_date": "2026-06-01",
      "assets": {
        "directory": "./app",
        "binding": "ASSETS",
        "run_worker_first": true
      }
    }
```

Cloudflare Workers Builds reads this file from the repo on every push and deploys the Worker with the `app/` directory bound as static assets. There is no build step (`npm run build` is a no-op); Wrangler bundles `worker/index.ts` itself. No GitHub Action involved.

[View wrangler.jsonc →](https://github.com/hungovercoders/slopstopper/blob/main/wrangler.jsonc)

**Headers source-of-truth**

```yaml
[
      {
        "for": "/*",
        "values": {
          "Content-Security-Policy": "default-src 'self'; ...",
          "X-Frame-Options": "DENY"
        }
      }
    ]
```

The Worker imports this JSON and applies per-path headers on every response. `server.js` (local dev / DAST) and the CSP-drift gate read the same file. One source of truth for prod and local.

[View worker/headers.json →](https://github.com/hungovercoders/slopstopper/blob/main/worker/headers.json)

APIs and libraries

## Profiles pick the checks that fit.

The browser checks assume a served site, so `--profile api` swaps them for the API checks, and `--profile library` keeps only the checks that need no URL. `workflows.enabled` in `.slopstopper.yml` takes back any single check. [What each profile keeps →](https://slopstopper.dev/docs/architecture/profiles.html)

What feedback looks like

## One summary comment per pull request.

Every pull request gets one summary comment that updates as checks finish. A failing check adds a short comment of its own with what to fix; a passing one removes it. Below, the summary from [a PR on this repo](https://github.com/hungovercoders/slopstopper/pull/358), and the shape a failing check adds.

**github-actions** bot commented

✅ SlopStopper: all 24 checks passed

🔒 Security: API Headers · DAST · Dependency CVEs · Dependency Review · HTTPS Redirect · SAST · Secrets

🧹 Hygiene: Auto-label PRs · Complexity · Docs Accuracy · Docs Size · Docs Structure · Entry Files · OpenAPI Drift

✅ Reliability: Accessibility · API Health · API Latency · Broken Links · Core Web Vitals · llms.txt · robots.txt · SEO · Sitemap · Smoke

head `75d1b28` · updated 2026-10-04 14:50 UTC

*The summary on a green pull request.*

**github-actions** bot commented

❌ SEO: 2 issues

- og:image is missing
- canonical points at another domain

▸ Full report and evidence

slopstopper · `reliability:seo` · head `abc1234` · run →

*What one failing check adds: the verdict, the failing items, the full report folded away. [How the feedback is designed →](https://slopstopper.dev/docs/architecture/pr-feedback.html)*

### Inside the fold

Each failing comment folds the tool's full report. Four examples:

Development loops

## On your machine and in CI.

The same `task ss:*` command runs a check on your machine and in the workflow, so the result you see locally is the result CI sees.

### Inner loop, on your machine

What a developer or agent runs before pushing. The pre-push hook runs the static hygiene checks on the way out.

✏️ Write Codewith AI

🔨 Build & Lintlocally

🧪 Run Testslocally

🪝 Pre-push hooktask ss:hygiene:test

📤 Commit & Pushopen PR

↩ iterate on feedback

### Outer loop, in CI/CD

Every push and pull request, with the verdicts back on the pull request.

📤 Push / PR

🔒 SecuritySAST · DAST · Secrets · CVEs

🧹 HygieneComplexity · Docs

✅ ReliabilityE2E · Smoke · A11y · CWV

🚀 Deployyour host · preview URL

💬 Feedbackto developer

↩ fix & iterate

One source of truth

### The same commands in both loops.

Each check is defined once, in [Taskfile.ss.yml](https://github.com/hungovercoders/slopstopper/blob/main/Taskfile.ss.yml), and both loops call it.

🧑‍💻 Inner loop (local)

- `task ss:hygiene:complexity`
- `task ss:security:sast`
- `task ss:reliability:accessibility`
- `task ss:reliability:smoke`

🤖 Outer loop (CI)

- `task ss:hygiene:complexity`
- `task ss:security:sast`
- `task ss:reliability:accessibility`
- `task ss:reliability:smoke`

**What a Taskfile entry looks like**

Definitions inside `Taskfile.ss.yml` use bare names. The root `Taskfile.yml` imports them under the `ss` namespace via `includes:`, so you invoke them with the prefix (`task ss:reliability:accessibility`). Each shim is a thin pass-through to `slopstopper-cli`, which owns the heavy lifting (Playwright, axe-core, Lighthouse CI, Semgrep, Trivy, ZAP and the rest). The Taskfile is only the canonical way to invoke them:

```yaml
# Taskfile.ss.yml: bare names, defined under the `ss` namespace
reliability:accessibility:
  desc: Run accessibility audit against a live URL
  cmds:
    - slopstopper run reliability:accessibility -- {{.CLI_ARGS}}

# Pass a URL and flags through `--`:
#   task ss:reliability:accessibility -- https://example.com --ci
```

And the wiring in the root `Taskfile.yml` is:

```yaml
# Taskfile.yml: thin integration layer
version: '3'
includes:
  ss:
    taskfile: ./Taskfile.ss.yml
```

[View Taskfile.ss.yml on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/Taskfile.ss.yml)  
[View root Taskfile.yml →](https://github.com/hungovercoders/slopstopper/blob/main/Taskfile.yml)  
[View workflow that calls it →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-accessibility-check.yml)

[↑ Back to top](https://slopstopper.dev/features.html#top)
