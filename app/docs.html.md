# How slopstopper works.

📚 Docs

What each check enforces and why, how to read the report it writes and fix what it found, how to install the suite into a repo and tune it to the repo's shape, and how every check reports into a pull request.

Start here

## Pick a starting point.

### Install it in your repo

What you need first, what the installer writes, which tools each check needs on the runner, and how to configure the suite and move the pin.

[Adopting SlopStopper →](https://slopstopper.dev/docs/runbooks/install.html)

### Fix a red check

Each check has a page: what it enforces, what a finding looks like, which setting tunes it, and where its report lands. Pick the loop: [hygiene](https://slopstopper.dev/docs/hygiene/index.html), [security](https://slopstopper.dev/docs/security/index.html) or [reliability](https://slopstopper.dev/docs/reliability/index.html).

[Start with reliability →](https://slopstopper.dev/docs/reliability/index.html)

### Tailor it to the repo

An API has no pages to audit and a library serves nothing. Profiles pick the checks that fit, and one setting takes back any single check.

[Project-shape profiles →](https://slopstopper.dev/docs/architecture/profiles.html)

Using slopstopper

## The reference docs.

Each loop has a page per check: hygiene keeps code and docs readable to people and agents, security catches leaked secrets, unsafe code and vulnerable dependencies, and reliability proves the running site or API works for a visitor. The runbooks cover installing and updating; the architecture pages cover profiles, the pull request feedback and running the suite across an organisation.

### [Runbooks](https://slopstopper.dev/docs/runbooks/index.html)

What you do once around the suite: install it into a repo, install the Claude Code skills, move the CLI pin, make the checks required, and, for the project itself, cut a release.

- [Adopting SlopStopper](https://slopstopper.dev/docs/runbooks/install.html) Everything an adopter needs once: prerequisites, the install command, what the installer writes, what each check needs from you, how to run the suite, configure it and move the CLI pin.
- [Install the SlopStopper Claude Code skills](https://slopstopper.dev/docs/runbooks/install-skills.html) Install or refresh the two Claude Code skills on their own, without re-running the whole installer. Where install.sh puts the whole suite into a repo, install-skill.sh writes just the skills.
- [Require the checks before a merge](https://slopstopper.dev/docs/runbooks/ruleset.html) Make the installed SlopStopper checks required on the default branch, so a pull request cannot merge until each one has run and passed.
- [Upgrade the pinned slopstopper-cli](https://slopstopper.dev/docs/runbooks/upgrade-cli.html) Move a repo's pinned slopstopper-cli to a newer release.

### [Hygiene](https://slopstopper.dev/docs/hygiene/index.html)

The checks that keep code readable and docs true, for people and for agents: what each enforces, which setting tunes it, and how to fix what it finds.

- [Agentic Documentation Updater](https://slopstopper.dev/docs/hygiene/doc-updater.html) A weekly agent reads what merged, finds the docs that drifted from it, and opens a pull request with the fixes. It runs on GitHub Agentic Workflows (gh-aw) with the GitHub Copilot CLI engine.

### [Security](https://slopstopper.dev/docs/security/index.html)

The security checks: what each one looks at, how it blocks, and where to tune it. One page per check; read the one whose trigger matches.

- [API Headers & CORS](https://slopstopper.dev/docs/security/api-headers.html) Audits a JSON API's response headers and CORS policy, where a permissive policy on a credentialed API is a cross-origin data leak.
- [CSP exceptions](https://slopstopper.dev/docs/security/csp-exceptions.html) This file is the single source of truth for every per-path Content-Security-Policy relaxation on the SlopStopper site.
- [Dynamic Application Security Testing (DAST)](https://slopstopper.dev/docs/security/dast.html) OWASP ZAP scans your running site, or your API through its OpenAPI spec, for runtime security issues.
- [HTTPS Redirect and HSTS](https://slopstopper.dev/docs/security/https.html) Checks that a deployed site sends every visitor to https:// and keeps them there.
- [Licence Inventory](https://slopstopper.dev/docs/security/licences.html) security:licences judges every dependency the lockfiles resolve to against the repo's licence allowlist, so a transitive package under a denied licence cannot sit in the tree unnoticed.
- [Static Application Security Testing (SAST)](https://slopstopper.dev/docs/security/sast.html) Semgrep scans your source code for security bugs and unsafe patterns before they merge.
- [Secrets Detection](https://slopstopper.dev/docs/security/secrets.html) Gitleaks scans your source and your git history for committed credentials, API keys and other secrets.
- [Dependency Vulnerability Scanning](https://slopstopper.dev/docs/security/vulnerability.html) Trivy scans your dependencies for known CVEs.

### [Reliability](https://slopstopper.dev/docs/reliability/index.html)

The checks that prove the deployed site or API works for a visitor, each run against any reachable URL. Smoke, broken links, API health and API latency are covered below; eight more have a page each.

- [Accessibility Monitoring](https://slopstopper.dev/docs/reliability/accessibility.html) axe-core audits every page against WCAG 2.1 AA, on every pull request, push to main and deploy, and daily.
- [Markdown for Agents Check](https://slopstopper.dev/docs/reliability/agent-markdown.html) Asks each page for a markdown version of itself and checks that what comes back is the page.
- [Core Web Vitals](https://slopstopper.dev/docs/reliability/cwv.html) reliability:cwv runs Lighthouse CI against a URL and fails the build when a page's performance falls below budget. It is the browser-side speed check; API Latency is its analogue for a JSON API.
- [E2E Journeys](https://slopstopper.dev/docs/reliability/e2e.html) The E2E check proves a visitor can get around: it drives a browser through the journeys any HTML site offers, without knowing anything about yours.
- [llms.txt AI-Discoverability Check](https://slopstopper.dev/docs/reliability/llms-txt.html) Audits your site's /llms.txt, the llmstxt.org map that lets an AI assistant read your key pages without parsing HTML.
- [robots.txt Discoverability Check](https://slopstopper.dev/docs/reliability/robots-txt.html) Audits your site's /robots.txt: a stray Disallow: / that would de-index the whole site fails, and a Sitemap: pointer is required. /robots.txt is the Robots Exclusion Protocol file every crawler…
- [SEO & Social-Share Metatag Check](https://slopstopper.dev/docs/reliability/seo.html) Asserts the tags a search engine and a link preview read on each page: title, description, canonical, OpenGraph and Twitter Card, with the share image reachable.
- [sitemap.xml Completeness + Drift Check](https://slopstopper.dev/docs/reliability/sitemap.html) Crawls your site and cross-checks sitemap.xml against the pages it reaches: a reachable page missing from it, or an entry that 404s, fails.

### [Architecture](https://slopstopper.dev/docs/architecture/index.html)

How the suite fits together: the CLI, the workflows and the task ss:\* commands that call it, the toolchain, and the inner and outer loops the checks run in.

- [PR feedback: one summary, compact detail](https://slopstopper.dev/docs/architecture/pr-feedback.html) Every pull request gets one summary comment, and a failing check adds a short comment of its own; this page is why, and the format of each.
- [Project-shape profiles](https://slopstopper.dev/docs/architecture/profiles.html) A profile picks the checks that fit a repo's shape: ui for a website, api for a service with no pages, library for a package that serves nothing.
- [slopstopper-steward: the org-wide operator](https://slopstopper.dev/docs/architecture/steward.html) slopstopper-steward works across a GitHub organisation: it upgrades every repo that has slopstopper installed and works the issues the checks raised, one pull request each.

### [Support](https://slopstopper.dev/docs/support/index.html)

Where to ask a question, report a bug or request a check: an AI assistant first, then an issue on the repository, then a discussion.

Working with an agent

## Let the agent install it and fix what it finds.

Two Claude Code skills ship with the suite: **slopstopper-install** adds the suite to a repo or refreshes it, and **slopstopper-triage** takes a red check from the workflow to the report to the fix. [Installing the skills](https://slopstopper.dev/docs/runbooks/install-skills.html) covers both; [the steward](https://slopstopper.dev/docs/architecture/steward.html) runs them across every repo in an organisation. An assistant reading this site can start from [llms.txt](https://slopstopper.dev/llms.txt), which lists every page with a one-line summary.

Something wrong or missing? [Open an issue](https://github.com/hungovercoders/slopstopper/issues/new/choose).
