# The tools behind the checks.

Tools

The CLI drives one tool per check and reads its result, so you do not configure the tools yourself. They are listed by loop, after the pieces the installer adds to a repo. Open a card for how each is wired in.

## The tools, by loop

[The suite](https://slopstopper.dev/tools.html#the-suite) [Security](https://slopstopper.dev/tools.html#security) [Reliability](https://slopstopper.dev/tools.html#reliability) [Hygiene](https://slopstopper.dev/tools.html#hygiene)

The suite

## What the installer adds.

The CLI that runs the checks, the workflows that call it in CI, the `task ss:*` commands that call it anywhere, and the hook that runs the fast checks before a push.

### 🐍 slopstopper-cli

MIT

The Python package that runs each check, writes its report and posts the pull request comment. `pipx install slopstopper-cli` to try it; in a repo it is pinned in `mise.toml`. Each [release](https://github.com/hungovercoders/slopstopper/releases/latest) carries its changelog and signed artifacts.

**The commands**

```sh
slopstopper checks list                       # see what's available
    slopstopper doctor                            # verify external tools
    slopstopper run hygiene:docs-size             # run a check (writes .ss/reports/...)
    slopstopper emit hygiene:docs-size --target pr-comment
    slopstopper templates eject playwright.config.js
    slopstopper serve                              # bundled static server
```

Bare `slopstopper` prints the commands and a quick start. Every subcommand has examples in `--help`.

[View slopstopper-cli on GitHub →](https://github.com/hungovercoders/slopstopper/tree/main/cli)

### ⚙️ GitHub Actions

Platform

One workflow per check, run on every pull request and push to `main`: set up the toolchain, `slopstopper run …`, report. Which workflows land is the [profile's](https://slopstopper.dev/features.html#profiles) choice, and the verdicts come back as [one comment on the pull request](https://slopstopper.dev/features.html#feedback).

**See it in action**

[View all workflows on GitHub →](https://github.com/hungovercoders/slopstopper/tree/main/.github/workflows)  
[View live runs →](https://github.com/hungovercoders/slopstopper/actions)

### 📋 Task

MIT

`task ss:<loop>:<check>` is how people, agents and CI all run a check, so there is one command to learn. [Task](https://taskfile.dev) is optional: `install.sh --no-task` has the workflows call the CLI directly.

**Taskfile excerpt**

```yaml
tasks:
  hygiene:docs-size:
    cmds: [slopstopper run hygiene:docs-size]
  reliability:accessibility:
    cmds: [slopstopper run reliability:accessibility -- "{{.CLI_ARGS}}"]
```

Run from your repo with `task ss:hygiene:docs-size`, `task ss:reliability:accessibility -- https://example.com`, etc.

[View Taskfile.ss.yml →](https://github.com/hungovercoders/slopstopper/blob/main/Taskfile.ss.yml)

### 🪝 Git hooks

GPL-2.0

A **pre-push** hook runs the static hygiene checks (`task ss:hygiene:test`) before every push; the browser and server checks stay in CI. It leaves an existing husky, lefthook or pre-commit setup alone. `install.sh --no-hooks` skips it, `git push --no-verify` bypasses one push.

**.githooks/pre-push (installed)**

```sh
# Runs through `mise exec` because git hooks don't source your shell profile.
exec mise exec -- task ss:hygiene:test
```

The same command CI runs.

[View .githooks/pre-push →](https://github.com/hungovercoders/slopstopper/blob/main/.githooks/pre-push)

Security

## The security tools.

Static analysis, a scan of the running site or API, dependency CVEs and licences, and leaked credentials.

### 🔍 Semgrep

LGPL-2.1

Static analysis (SAST): scans your source for vulnerability patterns before it merges. The engine is LGPL-2.1; the registry rules it downloads at run time carry Semgrep's own rules licence, which the SAST doc covers.

[The SAST check →](https://slopstopper.dev/docs/security/sast.html)

**Workflow excerpt**

```yaml
jobs:
      sast:
        name: Static Application Security Testing with Semgrep
        steps:
          - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
          - uses: ./.github/actions/ss-setup
            with:
              tools: semgrep   # the version pinned in the action
          - run: task ss:security:sast
```

[View source →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-sast-check.yml)

### 🕷️ OWASP ZAP

Apache-2.0

Dynamic scanning (DAST): probes the running deployment for XSS, injection and insecure headers. It spiders an HTML site, or exercises an API through its OpenAPI spec when `api.openapi.spec` names one.

[The DAST check →](https://slopstopper.dev/docs/security/dast.html)

**Workflow excerpt**

```yaml
jobs:
  dast:
    name: Dynamic Application Security Testing with OWASP ZAP
    steps:
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
      - uses: ./.github/actions/ss-setup
      - run: slopstopper serve &
      - run: task ss:security:dast -- http://localhost:8080
```

[View source →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-dast-check.yml)

### 🛡️ Trivy

Apache-2.0

Scans every dependency for known CVEs, gating on severity.

[The dependency check →](https://slopstopper.dev/docs/security/vulnerability.html)

**Workflow excerpt**

```yaml
jobs:
  dependencies:
    name: Scan Dependencies with Trivy
    steps:
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
      - uses: ./.github/actions/ss-setup
        with:
          tools: trivy   # pinned, and checked against its SHA-256
      - run: task ss:security:vulnerability:all   # trivy fs, HIGH+CRITICAL gate
```

[View source →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-vulnerability-all-check.yml)

### ⚖️ Licence inventory

stdlib Python

Judges every resolved dependency's licence against your allowlist, read from the lockfiles, so a transitive package under a denied licence cannot hide.

[The licence check →](https://slopstopper.dev/docs/security/licences.html)

**Workflow excerpt**

```yaml
jobs:
  licences:
    name: Judge dependency licences
    steps:
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
      - uses: ./.github/actions/ss-setup
      - run: task ss:security:licences   # against .github/dependency-review-config.yml
```

[View source →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-licences-check.yml)

### 🔑 Gitleaks

MIT

Scans every commit, history included, for committed credentials and tokens.

[The secrets check →](https://slopstopper.dev/docs/security/secrets.html)

**Workflow excerpt**

```yaml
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
```

[View source →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-security-secrets-check.yml)

Reliability

## The reliability tools.

A browser, an accessibility engine, a performance auditor, and four audits written in plain Python inside the CLI, so they add no dependencies.

### 🎭 Playwright

Apache-2.0

Runs the smoke, E2E, broken-link and accessibility checks against any URL. The specs ship inside the CLI; `slopstopper templates eject` copies one out to customise.

[The E2E check →](https://slopstopper.dev/docs/reliability/e2e.html)

**playwright.config.js (bundled)**

```yaml
export default defineConfig({
      testDir: './tests',                 // points at the bundled spec dir
      use: {
        baseURL: process.env.SMOKE_TEST_URL || 'http://localhost:8080',
      },
      projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
    });
```

[View cli/slopstopper/data/playwright.config.js →](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/playwright.config.js)

### ♿ axe-core

MPL-2.0

Audits every page against WCAG 2.1 AA, on each pull request, after each deploy and daily.

[The accessibility check →](https://slopstopper.dev/docs/reliability/accessibility.html)

**Workflow excerpt**

```yaml
name: SlopStopper · Accessibility Check
on:
  pull_request:      { branches: [main] }
  push:              { branches: [main] }
  deployment_status:
  schedule: [ { cron: '19 6 * * *' } ]    # daily
```

[View source →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-accessibility-check.yml)  
[View accessibility spec →](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/tests/accessibility.spec.ts)

### ⚡ Lighthouse CI

Apache-2.0

Measures Core Web Vitals and the performance, accessibility, best-practice and SEO scores against budgets you set.

[The Core Web Vitals check →](https://slopstopper.dev/docs/reliability/cwv.html)

**lighthouserc.json (bundled)**

```yaml
{
  "ci": {
    "collect": { "url": ["http://localhost:8080/"] },
    "assert":  {
      "preset": "lighthouse:no-pwa",
      "assertions": {
        "categories:performance": ["error", { "minScore": 0.7 }],
        "categories:seo":         ["error", { "minScore": 0.9 }]
      }
    }
  }
}
```

Eject with `slopstopper templates eject lighthouserc.json` to customise.

[View bundled lighthouserc.json →](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/lighthouserc.json)  
[View workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-core-web-vitals.yml)

### 🔎 SEO Metatag Check

MIT

Asserts the tags a search engine and a link preview read on each page: title, description, canonical, OpenGraph and Twitter Card, with the share image reachable.

[The SEO check →](https://slopstopper.dev/docs/reliability/seo.html)

**Taskfile excerpt**

```yaml
reliability:seo:
  desc: Validate SEO + social-share metatags on a live URL
  cmds:
    - slopstopper run reliability:seo -- {{.CLI_ARGS}}
  # Env: SEO_TEST_URL, SEO_PAGES (csv, default /),
  #      SEO_REQUIRE_OG_IMAGE, SEO_VERIFY_OG_IMAGE, SEO_MIN_TEXT_CHARS
  # Config: reliability.seo.min_text_chars
```

[View check script →](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/checks/seo.py)  
[View workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-seo-check.yml)

### 📄 llms.txt Check

MIT

Audits `/llms.txt`, the [llmstxt.org](https://llmstxt.org/) map that lets an AI assistant read your key pages without parsing HTML: a title, a summary and links that resolve.

[The llms.txt check →](https://slopstopper.dev/docs/reliability/llms-txt.html)

**Taskfile excerpt**

```yaml
reliability:llms-txt:
  desc: Validate the llms.txt AI-discoverability map on a live URL
  cmds:
    - slopstopper run reliability:llms-txt -- {{.CLI_ARGS}}
  # Env: LLMS_TXT_TEST_URL, LLMS_TXT_PATH (default /llms.txt)
  # Config: reliability.llms_txt.{check_links, require_summary}
```

[View check script →](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/checks/llms_txt.py)  
[View workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-llms-txt-check.yml)

### 📝 Markdown for Agents Check

MIT

Asks each page for a markdown version of itself, the form an AI agent reads most cheaply: `Accept: text/markdown`, a `rel="alternate"` link in the head, or a `.md` twin. A markdown version that is offered and is not the page fails; the report gives each page's size in tokens.

[The markdown for agents check →](https://slopstopper.dev/docs/reliability/agent-markdown.html)

**Taskfile excerpt**

```yaml
reliability:agent-markdown:
  desc: Check each page offers a sound markdown version of itself for AI agents
  cmds:
    - slopstopper run reliability:agent-markdown -- {{.CLI_ARGS}}
  # Env: AGENT_MARKDOWN_TEST_URL, AGENT_MARKDOWN_PAGES, AGENT_MARKDOWN_REQUIRE
  # Config: reliability.agent_markdown.{require, routes, min_share, max_tokens}
```

[View check script →](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/checks/agent_markdown.py)  
[View workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-agent-markdown-check.yml)

### 🤖 robots.txt Check

MIT

Audits `/robots.txt`: a stray `Disallow: /` that would de-index the whole site fails, and a `Sitemap:` pointer is required.

[The robots.txt check →](https://slopstopper.dev/docs/reliability/robots-txt.html)

**Taskfile excerpt**

```yaml
reliability:robots-txt:
  desc: Audit robots.txt for discoverability + accidental de-indexing on a live URL
  cmds:
    - slopstopper run reliability:robots-txt -- {{.CLI_ARGS}}
  # Env: ROBOTS_TXT_TEST_URL, ROBOTS_TXT_PATH (default /robots.txt)
  # Config: reliability.robots_txt.{allow_disallow_all, check_links, ai_answers, ai_training, ai_extra_agents}
```

[View check script →](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/checks/robots_txt.py)  
[View workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-robots-txt-check.yml)

### 🗺️ sitemap Check

MIT

Crawls the site and cross-checks `sitemap.xml` against the pages it reaches: a page missing from the sitemap, or an entry that 404s, fails.

[The sitemap check →](https://slopstopper.dev/docs/reliability/sitemap.html)

**Taskfile excerpt**

```yaml
reliability:sitemap:
  desc: Audit sitemap.xml completeness + drift by crawling a live URL
  cmds:
    - slopstopper run reliability:sitemap -- {{.CLI_ARGS}}
  # Env: SITEMAP_TEST_URL, SITEMAP_PATH (default /sitemap.xml)
  # Config: reliability.sitemap.{max_pages, ignore_paths, allow_orphans,
  #         require_llms_complete, sitemap_path, llms_path}
```

[View check script →](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/checks/sitemap.py)  
[View workflow →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-sitemap-check.yml)

Hygiene

## The hygiene tools.

A complexity gauge and a seeded Markdown linter. The docs checks are plain Python inside the CLI and need no tool.

### 🐛 Lizard

MIT

Caps cyclomatic complexity per function across every language it parses. It ships with the CLI, so there is nothing to install.

[The hygiene checks →](https://slopstopper.dev/docs/hygiene/index.html)

**Workflow excerpt**

```yaml
jobs:
      complexity:
        steps:
          - uses: ./.github/actions/ss-setup
          - run: task ss:hygiene:complexity   # fails above hygiene.complexity.max_ccn (15)
```

[View source →](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-hygiene-complexity-check.yml)

### 📝 markdownlint

MIT

Installed but not enforced: the installer adds `markdownlint-cli` and a starter config for you to wire in. The suite checks what docs say and where they are, and leaves Markdown style to your house rules.

**Seeded config**

[View the starter .markdownlint.json →](https://github.com/hungovercoders/slopstopper/blob/main/templates/markdownlint.json.example)

slopstopper-cli has one Python dependency, `lizard`; every other tool above is run as a separate process and installed only for the checks you use. Full attribution, licences and upstream links: [ATTRIBUTIONS.md](https://github.com/hungovercoders/slopstopper/blob/main/ATTRIBUTIONS.md).
