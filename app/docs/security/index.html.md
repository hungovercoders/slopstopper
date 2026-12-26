# Security

📚 Docs · Security

[Docs](https://slopstopper.dev/docs.html) › Security

The security checks: what each one looks at, how it blocks, and where to tune it. One page per check; read the one whose trigger matches.

## Routes

| When you are… | Do this |
| --- | --- |
| tuning what SAST blocks, or suppressing a Semgrep finding | Read [SAST.md](https://slopstopper.dev/docs/security/sast.html) for the quick start, severity table, `security.sast.fail_on`, the suppression pattern and this repo's suppressions |
| configuring or debugging the OWASP ZAP scan (baseline or OpenAPI mode), or a static host with a `<meta>` CSP | Read [DAST.md](https://slopstopper.dev/docs/security/dast.html) for local commands, CI wiring, risk levels, the gate (`rules.tsv` alert refs, CSP exceptions), the static-host alerts and `api.openapi.spec` |
| fixing a Trivy CVE finding, or when local and CI disagree on one | Read [VULNERABILITY.md](https://slopstopper.dev/docs/security/vulnerability.html) for the Trivy scan, the licence gate and local/CI parity (DB cache, binary version) |
| judging a dependency's licence, exempting one, or when the inventory says the tree is not installed | Read [LICENCES.md](https://slopstopper.dev/docs/security/licences.html) for what each ecosystem is read from, the purl exemptions, dev scope and the exit-2 cases |
| handling a Gitleaks finding or allowlisting a false positive | Read [SECRETS.md](https://slopstopper.dev/docs/security/secrets.html) for the quick start, the allowlist format and what to do the moment a real secret is detected |
| adding a third-party script, widget or any external resource to a page | Read [CSP_EXCEPTIONS.md](https://slopstopper.dev/docs/security/csp-exceptions.html) first for the strict-default + per-path exception pattern and the live list |
| a site that answers plain `http://` with a page, or sends no HSTS | Read [HTTPS.md](https://slopstopper.dev/docs/security/https.html) for the two requests, the findings, the Cloudflare and `_headers` fixes and the knob |
| auditing CORS, HSTS or `nosniff` on a JSON API | Read [API_HEADERS.md](https://slopstopper.dev/docs/security/api-headers.html) for the findings, the hard-fail split, knobs and commands |

## Checks

Generated from the CLI's registry by `task contributing:tables`:

| Check | Run it | Workflow | What it does |
| --- | --- | --- | --- |
| `security:api-headers` | `task ss:security:api-headers` | `ss-security-api-headers-check.yml` | API response-header + CORS policy audit (in-CLI implementation). |
| `security:dast` | `task ss:security:dast` | `ss-security-dast-check.yml` | Dynamic Application Security Testing (OWASP ZAP). |
| `security:https` | `task ss:security:https` | `ss-security-https-check.yml` | HTTPS redirect + HSTS audit (in-CLI implementation). |
| `security:licences` | `task ss:security:licences` | `ss-security-licences-check.yml` | Licence inventory over the full resolved dependency tree. |
| `security:sast` | `task ss:security:sast` | `ss-security-sast-check.yml` | Static Application Security Testing (Semgrep wrapper). |
| `security:secrets` | `task ss:security:secrets` | `ss-security-secrets-check.yml` | Secrets detection (Gitleaks wrapper). |
| `security:vulnerability:all` | `task ss:security:vulnerability:all` | `ss-security-vulnerability-all-check.yml` | Dependency vulnerability scanning (Trivy wrapper). |

What each one blocks on:

| Check | Tool | Blocks on |
| --- | --- | --- |
| `security:sast` | Semgrep | findings at or above `security.sast.fail_on` (default ERROR) in your own code |
| `security:dast` | OWASP ZAP | High / Medium alerts on the running site or API |
| `security:vulnerability:all` | Trivy | CRITICAL / HIGH CVEs in dependencies |
| `security:licences` | stdlib Python | a resolved dependency whose licence is outside `.github/dependency-review-config.yml` |
| `security:secrets` | Gitleaks | any secret, in files or git history |
| `security:api-headers` | stdlib Python | credentialed CORS wildcards, missing HSTS / `nosniff` |
| `security:https` | stdlib Python | plain `http://` that does not redirect to https, missing HSTS |
| `hygiene:csp-exceptions` | stdlib Python | drift between `worker/headers.json` and the exceptions doc |

Every check follows the same shape: run it locally with the `task` target named after it (`task ss:security:sast`, `task ss:hygiene:csp-exceptions`), read the report its page names under `.ss/reports/`, get a PR comment on pull requests and a GitHub issue when a blocking finding lands on `main`. Disable one by listing its workflow under `workflows.disabled` in `.slopstopper.yml` (or by choosing a [profile](https://slopstopper.dev/docs/architecture/profiles.html) that drops it). `task ss:security:scan` runs SAST, secrets, the dependency scan and the licence inventory in sequence; `task ss:security:scan -- <url>` adds DAST and the API header check against that URL.

## Static Application Security Testing (SAST)

Semgrep pattern-matches **your own source code** for dangerous calls, injection risks and hardcoded secrets. ERROR blocks; WARNING and INFO are reported; `security.sast.fail_on` moves that line. Narrow, documented `nosemgrep` suppressions beat disabling a rule.

## Dynamic Application Security Testing (DAST)

OWASP ZAP scans the running app for common web vulnerabilities. It has two modes. The **baseline** scan spiders an HTML site, and the **API** scan reads an OpenAPI spec and exercises its operations. Only the API scan finds anything on a JSON API.

## Dependency Vulnerability Scanning

Trivy scans the project filesystem for known CVEs in your packages and lock files, on every PR and push and weekly against `main`, since a CVE lands on versions already merged. CRITICAL and HIGH block. A companion GitHub-native workflow (`ss-security-vulnerability-new-check.yml`) reviews newly-added dependencies on PRs and fails on a licence outside the allowlist in `.github/dependency-review-config.yml`. Neither gates on a devDependency advisory: Trivy scans production scope and dependency review fails on runtime scope only. That is Dependabot's job, by design; keep its alerts and security updates enabled. [VULNERABILITY.md](https://slopstopper.dev/docs/security/vulnerability.html) has the three-way table.

## Licence Inventory

`security:licences` applies the same allowlist to the whole resolved tree: npm from `package-lock.json`, Python from `pip inspect`, no tool to install. A transitive package under a denied licence fails it; a licence it cannot read as SPDX is reported, never failed. [LICENCES.md](https://slopstopper.dev/docs/security/licences.html) has the sources, the exemptions and the exit codes.

## Secrets Detection

Gitleaks scans all files **and full git history** for credentials, tokens and private keys. Always blocking; the check never writes the credential to disk. Allowlist known false positives in the file SECRETS.md describes.

## CSP Exceptions

The site ships a strict `default-src 'self'` Content Security Policy on every path; the one third-party origin in it is the host's analytics beacon, which Cloudflare injects into every page and is documented as the site-wide baseline. When a third-party widget is genuinely required on a single page (e.g. Giscus on `/feedback.html`), we admit it via a **scoped, documented, SRI-pinned per-path exception** rather than weakening the site-wide CSP. The [`ss:hygiene:csp-exceptions`](https://github.com/hungovercoders/slopstopper/blob/main/Taskfile.ss.yml) check enforces drift between `worker/headers.json` and the exceptions doc routed above. **For adopters:** this is the pattern to reuse the moment your site needs GTM, Sentry, Intercom or any analytics tag.

## API Headers & CORS

On a JSON API, CORS rather than CSP decides who may read a response. `security:api-headers` audits that policy, plus HSTS and `nosniff`, and splits findings into hard failures and advisory notes.

[Security](https://slopstopper.dev/docs/security/index.html) · [API Headers & CORS](https://slopstopper.dev/docs/security/api-headers.html) · [CSP exceptions](https://slopstopper.dev/docs/security/csp-exceptions.html) · [Dynamic Application Security Testing (DAST)](https://slopstopper.dev/docs/security/dast.html) · [HTTPS Redirect and HSTS](https://slopstopper.dev/docs/security/https.html) · [Licence Inventory](https://slopstopper.dev/docs/security/licences.html) · [Static Application Security Testing (SAST)](https://slopstopper.dev/docs/security/sast.html) · [Secrets Detection](https://slopstopper.dev/docs/security/secrets.html) · [Dependency Vulnerability Scanning](https://slopstopper.dev/docs/security/vulnerability.html)
