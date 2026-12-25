# Adopting SlopStopper

📚 Docs · Runbooks

[Docs](https://slopstopper.dev/docs.html) › [Runbooks](https://slopstopper.dev/docs/runbooks/index.html) › Adopting SlopStopper

Everything an adopter needs once: prerequisites, the install command, what the installer writes, what each check needs from you, how to run the suite, configure it and move the CLI pin.

## Prerequisites

mise pins + installs `slopstopper-cli`; each check subprocess-invokes its own tool (`semgrep`, `gitleaks`, `trivy`, `docker`, `node`). `slopstopper doctor` reports what's missing or won't run, and which `ss-*` workflows GitHub has disabled for inactivity.

- **[mise](https://mise.jdx.dev)** is required. It installs the pinned `slopstopper-cli` + `task`, activated per-directory (CI uses `jdx/mise-action`)
- **Python 3.11+** must be on PATH, because mise's pipx backend needs it

Per-check tools (skip any check your profile drops):

| Tool | Needed by | Install hint |
| --- | --- | --- |
| `node` 20+ | Reliability checks (Playwright + Lighthouse), `slopstopper serve` | [nodejs.org](https://nodejs.org/) |
| `gh` | `slopstopper emit` (PR comments + issues from CI) | [cli.github.com](https://cli.github.com/) |
| `semgrep` | `security:sast` | `pip install --user semgrep` |
| `gitleaks` | `security:secrets` | `brew install gitleaks` |
| `trivy` | `security:vulnerability:all` | `brew install aquasecurity/trivy/trivy` |
| `docker` | `security:dast` | [docs.docker.com/get-docker](https://docs.docker.com/get-docker/) |

Optional: **bash** for `install.sh`, **Task v3.x** for the `task ss:*` shims. `security:licences` needs no tool: it reads `package-lock.json` and `pip inspect`.

The installer never writes a `LICENSE` or `NOTICE` file. Which licence a repo carries is the owner's legal choice, not a default a tool should pick, and the two licence checks judge dependencies, not the repo itself; `.github/dependency-review-config.yml` is the only licence file it seeds.

## Install

From the root of the repo you are adding it to:

```sh
curl -fsSL https://raw.githubusercontent.com/hungovercoders/slopstopper/main/install.sh | bash
```

For an API or a library, name the repo's shape so only the checks that fit are installed ([PROFILES.md](https://slopstopper.dev/docs/architecture/profiles.html) says what each keeps):

```sh
curl -fsSL https://raw.githubusercontent.com/hungovercoders/slopstopper/main/install.sh | bash -s -- --profile api
curl -fsSL https://raw.githubusercontent.com/hungovercoders/slopstopper/main/install.sh | bash -s -- --profile library
```

`install.sh` pins `slopstopper-cli` in `mise.toml`, installs it through mise, then runs `slopstopper install`, which writes everything the next section lists. Re-running the same command is how you refresh (see [Update](https://slopstopper.dev/docs/runbooks/install.html#update)). With the CLI already on PATH, `slopstopper install [--profile …]` alone writes the suite. Commit what landed and open a pull request: the checks run on it and report back in one summary comment.

To try a check before installing anything into a repo:

```sh
pipx install slopstopper-cli
slopstopper checks list              # every check
slopstopper doctor                   # which external tools are missing
slopstopper run hygiene:docs-size    # one check; the report lands in .ss/reports/
```

## What gets installed

Everything SlopStopper owns lives under the `ss` namespace so it can't clash with files you already have.

| Item | Description |
| --- | --- |
| `slopstopper-cli` (Python) | The product itself, which every check runs through. Pinned per-repo in `mise.toml` (`"pipx:slopstopper-cli"`) and installed via mise. |
| `.github/workflows/ss-*.yml` | Security, hygiene, reliability and operational workflows |
| `.github/actions/ss-*/` | Composite steps the workflows share (setup, URL resolution); replaced on refresh |
| `Taskfile.ss.yml` | Thin `task ss:*` shims that call the CLI, for the local dev loop |
| `Taskfile.yml` | Created if missing (else: prints the include block to paste in) |
| `.githooks/pre-push` | Pre-push hygiene gate (`--no-hooks` opts out; defers to husky/lefthook/pre-commit) |
| `mise.toml` | Toolchain pin (`slopstopper-cli`, `task`), read locally and in CI; moved by `--upgrade-cli`/`--cli-version`. A refresh never moves it, so the installer warns when the shims it just wrote name a check the pinned CLI lacks |
| `.slopstopper.yml` | Config starter with profile, URLs, headers and page lists (never overwritten) |
| `README.md`, `AGENTS.md`, `CLAUDE.md`, `docs/README.md` | AGENTS.md-first entry-file scaffolds, seeded only when absent |
| `.claude/skills/slopstopper-*/` | The `slopstopper-install` and `slopstopper-triage` Claude Code skills (`--no-skills` opts out) |
| `slopstopper` repo topic | Added via `gh` when it can reach the repo, so adopters can be found with `gh search repos --topic slopstopper` (`--no-topic` opts out) |
| `.ss/reports/` | The `.gitignore`d directory the CLI writes reports to |
| `package.json` | Created (or `devDependencies` merged into an existing file; a `package-lock.json` next to it is regenerated when the merge changed the manifest, since the browser workflows run `npm ci`) |

Bundled Playwright specs, lighthouserc dev/prod, and the local-CI static server live inside the wheel. To customise one, `slopstopper templates eject <name>` copies it into `.ss/`.

## What you get

There are five feedback loops. The first four run on every PR and push to `main`. The `ui` profile runs all of them; `api` and `library` drop the browser checks. Deployment is how slopstopper.dev itself ships and is not installed (see the end of this section):

| Loop | What it does | Tools | Docs |
| --- | --- | --- | --- |
| 🔒 **Security** | SAST, DAST, secrets detection, dependency CVEs, API header + CORS audit, HTTP→HTTPS redirect + HSTS | Semgrep, OWASP ZAP, Gitleaks, Trivy | [Security →](https://slopstopper.dev/docs/security/index.html) |
| 🧹 **Hygiene** | Complexity caps, docs structure/accuracy/size and entry-file checks, CSP drift, the privacy statement, OpenAPI drift, auto-labelled PRs | Lizard, stdlib Python | [Hygiene →](https://slopstopper.dev/docs/hygiene/index.html) |
| ✅ **Reliability** | E2E + smoke tests, broken-link audits, accessibility (WCAG 2.1 AA), Core Web Vitals, SEO metatags, llms.txt, markdown for agents, robots.txt, sitemap.xml, API health + latency | Playwright, axe-core, Lighthouse CI, stdlib Python | [Reliability →](https://slopstopper.dev/docs/reliability/index.html) |
| 🤖 **Runbooks** | One rolling PR comment summarises every check; failed workflows auto-raise issues; an agentic doc updater opens weekly sync PRs | GitHub Actions, gh-aw | [Runbooks →](https://slopstopper.dev/docs/runbooks/index.html) |
| 🚀 **Deployment** | How slopstopper.dev ships, to copy; `install.sh` installs no deploy, only the post-deploy check trigger on a Cloudflare repo | Cloudflare Workers Builds | [Deployment →](https://github.com/hungovercoders/slopstopper/blob/main/docs/deployment/README.md) |

## What each check needs

Three portability layers. Layer 1 runs on install; layers 2–3 need a little config:

| Layer | Checks | What you provide |
| --- | --- | --- |
| **1. Static analysis** (any code) | SAST, Secrets, Trivy, Dependency Review, Complexity, Doc Structure/Accuracy/Size, Entry Files, Auto-label PRs, Workflow-failure tracker | Nothing |
| **2. Deployed surface** (need a URL) | Smoke, E2E, Broken Links, Accessibility, Core Web Vitals, SEO Metatags, llms.txt, Agent Markdown, robots.txt, sitemap.xml, DAST, HTTPS Redirect, Playwright, API Health/Latency/Headers, OpenAPI Drift | `urls.production` / `urls.preview` in `.slopstopper.yml` ([per-check env vars](https://slopstopper.dev/docs/reliability/index.html) also work) |
| **3. Agentic doc-updater** | Weekly doc-sync PRs | `COPILOT_GITHUB_TOKEN` repo secret |
| **Cloudflare repos only** | `ss-cloudflare-deployed.yml`: after each Workers Builds deploy, runs the layer-2 checks against the preview (PRs) or `urls.production` (main) | wrangler config (at the root or one directory down) or `worker/` in the repo; `urls.production` for the live site |

To drop a check, delete its workflow or list it under `workflows.disabled`. Re-runs respect both.

## Same commands, both loops

`task ss:<category>:<check>` is the canonical interface. People, agents and CI all go through it, so a check is run the same way as the rest of your repo's tasks. The shims call `slopstopper-cli`; pass `--no-task` to `install.sh` to skip Task and have workflows call the CLI directly.

```sh
task ss:hygiene:complexity                    # the canonical form
task ss:reliability:accessibility -- http://localhost:8080
task ss:security:sast                         # CI runs the same line
slopstopper run hygiene:complexity            # underlying CLI if you skip Task
```

## Configure

Most checks need nothing from you. For the rest:

**[`.slopstopper.yml`](https://github.com/hungovercoders/slopstopper/blob/main/.slopstopper.yml.example)** at the repo root is the config file. `install.sh` seeds a starter (`profile`, URLs, page lists, `headers.source: null`) so the first PR is green; the link is the full schema. Survives reinstalls.

**Repo secrets** (under Settings → Secrets and variables → Actions):

- `COPILOT_GITHUB_TOKEN`, used by the agentic doc-updater, a [gh-aw](https://github.github.com/gh-aw/) workflow. Setup: [`docs/hygiene/DOC_UPDATER.md`](https://slopstopper.dev/docs/hygiene/doc-updater.html).

Deploy needs no secrets, because Cloudflare Workers Builds connects via the GitHub App.

**Repo variables** (same page, Variables tab), all optional: `SLOPSTOPPER_CHECKS_ON_DEPLOY=true` skips the push-to-`main` run of the URL-driven checks once your deploys run them, `SLOPSTOPPER_TIMEOUT_MINUTES` raises each check job's 30-minute limit, and `SLOPSTOPPER_RUNNER` names the runner image the check jobs use in place of `ubuntu-latest`. [What the outer loop leaves out](https://slopstopper.dev/docs/architecture/index.html#what-the-outer-loop-leaves-out) says when to set each. A refresh never touches them.

**Thresholds** (complexity ceiling, doc size, entry-file token budgets and the rest) are keys in [`.slopstopper.yml.example`](https://github.com/hungovercoders/slopstopper/blob/main/.slopstopper.yml.example). Lighthouse budgets ship inside the wheel; override via `.ss/`.

**Docs layout.** The docs checks enforce AGENTS.md-first. `AGENTS.md` stays under ~2k tokens with explicit routes, `CLAUDE.md` is exactly `@AGENTS.md`, `docs/README.md` is the map and every doc is routed. A fresh install seeds the scaffolds; an existing repo gets paste-ready fixes in the `entry-files` report.

## Update

Re-run the [install command](https://slopstopper.dev/docs/runbooks/install.html#install): it rewrites the workflows, shims, hook and skills from the files the **pinned** `slopstopper-cli` ships, and your config and customisations survive. `slopstopper install` on its own does the same; run it from the pinned CLI (`mise exec -- slopstopper install`) so the shims match the version CI runs.

Move the pin when ready (rewrites `mise.toml`; commit so CI matches). See [UPGRADE_CLI.md](https://slopstopper.dev/docs/runbooks/upgrade-cli.html):

```sh
bash install.sh --upgrade-cli        # latest
bash install.sh --cli-version X.Y.Z  # exact
```

If the repo has a ruleset from `slopstopper ruleset`, a refresh rewrites its file when the checks change; apply it again in the same pull request ([RULESET.md](https://slopstopper.dev/docs/runbooks/ruleset.html)).

Many repos? A fork of [slopstopper-steward](https://github.com/hungovercoders/slopstopper-steward) does this for each, one PR per repo ([STEWARD.md](https://slopstopper.dev/docs/architecture/steward.html)).

To refresh only the Claude Code skills, run `curl -fsSL https://raw.githubusercontent.com/hungovercoders/slopstopper/main/install-skill.sh | bash`. [INSTALL_SKILLS.md](https://slopstopper.dev/docs/runbooks/install-skills.html) has the detail.

## Releases and provenance

Published to PyPI on every release tag, each attached to [GitHub Releases](https://github.com/hungovercoders/slopstopper/releases/latest) with a Sigstore build-provenance attestation, which you verify with `gh attestation verify <wheel> --owner hungovercoders`. The CLI has one third-party Python dependency, `lizard` (for `hygiene:complexity`); every other tool runs via `subprocess`. Credits and licences live in [`ATTRIBUTIONS.md`](https://github.com/hungovercoders/slopstopper/blob/main/ATTRIBUTIONS.md).

[Runbooks](https://slopstopper.dev/docs/runbooks/index.html) · [Adopting SlopStopper](https://slopstopper.dev/docs/runbooks/install.html) · [Install the SlopStopper Claude Code skills](https://slopstopper.dev/docs/runbooks/install-skills.html) · [Require the checks before a merge](https://slopstopper.dev/docs/runbooks/ruleset.html) · [Upgrade the pinned slopstopper-cli](https://slopstopper.dev/docs/runbooks/upgrade-cli.html)
