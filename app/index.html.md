# Stop the slop.

Catch slop before it ships.

A Python CLI plus GitHub Actions workflows that run security, hygiene and reliability checks on every PR. One command to install into any repo.

Deterministic checks for a software factory run by agents: install it once, and the same checks run before you push and on every pull request.

[Get started →](https://slopstopper.dev/#get-started) [See features](https://slopstopper.dev/features.html)

![A terminal running slopstopper on its own repository: the list of every check, then the entry-files hygiene check passing with every budget in the green.](https://slopstopper.dev/assets/demo.svg)

*Real output from the CLI on this site's own repository, which is built and deployed with the suite it describes.*

How it works

## One command, run from three places.

Every check is one `task ss:<check>` line. Your terminal, the pre-push hook and the GitHub Actions workflow all run that same line, so a check that passes on your machine passes in CI.

- **Your terminal** `task ss:hygiene:test`
- **Pre-push hook** `task ss:hygiene:test`
- **GitHub Actions** `ss-*.yml → task ss:<check>`

**slopstopper-cli** runs one tool per check and reads its result **0** passed · **1** failed · **2** could not run

- **A report** `.ss/reports/<check>/`
- **One PR comment** what passed, what to fix
- **An issue on `main`** opened when red, closed when green

Get started

## Try the CLI, or install the whole suite.

The CLI on its own runs a check locally. The installer adds the whole suite to a repo: the pinned CLI, the GitHub Actions workflows, the `task ss:*` commands and a pre-push hook.

### Try the CLI

```sh
pipx install slopstopper-cli
slopstopper checks list
slopstopper doctor
slopstopper run hygiene:docs-size            # one check; the report lands in .ss/reports/
```

Needs only Python. `slopstopper doctor` lists the tools each check still wants (Node, Semgrep, Gitleaks, Trivy, Docker); install the ones for the checks you use. [What each check needs →](https://slopstopper.dev/docs/runbooks/install.html)

### Install the suite into a repo

```sh
curl -fsSL https://raw.githubusercontent.com/hungovercoders/slopstopper/main/install.sh | bash
```

Needs [mise](https://mise.jdx.dev), which pins `slopstopper-cli` and `task` per repo so your machine and CI run the same version. Re-run the same command any time to refresh.

**What does the installer do?**

It writes `mise.toml` with the CLI pinned, one `.github/workflows/ss-*.yml` workflow per check, `Taskfile.ss.yml` with the `task ss:*` commands those workflows call, a starter `.slopstopper.yml`, the two Claude Code skills, and a pre-push hook that runs the fast hygiene checks before anything leaves your machine (`--no-hooks` skips it; it leaves an existing husky, lefthook or pre-commit setup alone).

Everything else the checks need, such as the Playwright specs and the Lighthouse config, ships inside the CLI; `slopstopper templates eject <name>` copies one out to customise.

[View install.sh on GitHub →](https://github.com/hungovercoders/slopstopper/blob/main/install.sh)

### For an API or a library, pick a profile

```sh
# JSON/gRPC endpoints, no browser surface
curl -fsSL https://raw.githubusercontent.com/hungovercoders/slopstopper/main/install.sh \
  | bash -s -- --profile api

# library, CLI or package: nothing deployed
curl -fsSL https://raw.githubusercontent.com/hungovercoders/slopstopper/main/install.sh \
  | bash -s -- --profile library
```

The browser checks need a served site, so a profile installs only the checks that fit: `api` keeps the API and static checks, `library` the static checks alone. `slopstopper profile detect` suggests one. [What each profile keeps →](https://slopstopper.dev/docs/architecture/profiles.html)

Then `task ss:hygiene:test` runs the fast checks locally and `task --list` shows the rest. Thresholds, page lists, the headers source and which checks run are set in `.slopstopper.yml`; each check's doc page names the setting that tunes it.

The full walkthrough: [Adopting SlopStopper →](https://slopstopper.dev/docs/runbooks/install.html)

Claude Code users

## Let the agent install it and fix what it finds.

The installer also lands two skills in `<repo>/.claude/skills/`: [slopstopper-install](https://github.com/hungovercoders/slopstopper/blob/main/.claude/skills/slopstopper-install/SKILL.md), so "install slopstopper" or "refresh slopstopper" does the right thing, and [slopstopper-triage](https://github.com/hungovercoders/slopstopper/blob/main/.claude/skills/slopstopper-triage/SKILL.md), so "fix this failing check" goes from the workflow to the report to the fix. Everyone who clones the repo gets them. To refresh just the skills:

```sh
curl -fsSL https://raw.githubusercontent.com/hungovercoders/slopstopper/main/install-skill.sh | bash
```

Full runbook: [Installing the skills →](https://slopstopper.dev/docs/runbooks/install-skills.html)

Across an organisation

## The steward keeps your repos up to date.

[slopstopper-steward](https://github.com/hungovercoders/slopstopper-steward) runs across a GitHub organisation on a schedule. It finds the repos with slopstopper installed, moves pins that fell behind, and works the issues the checks raised, one pull request each. It only ever opens pull requests. Each organisation runs its own copy from its own GitHub Actions.

How the two fit together: [The steward and the suite →](https://slopstopper.dev/docs/architecture/steward.html) · Setting one up: [the runbook →](https://github.com/hungovercoders/slopstopper-steward/blob/main/docs/runbooks/SETUP.md)

What you get

## What the checks cover.

Slop is code and docs produced faster than anyone reads them: a key pasted in as an example, a function nobody can follow, a doc naming a task that no longer exists, a page that fails contrast. Four groups of checks catch it, each installed as GitHub Actions workflows and each runnable locally with the same command. The Features page lists the checks and the workflow behind each.

### 🔒 Security

Unsafe code, leaked secrets, vulnerable or badly licensed dependencies, and a scan of the running site or API.

[The security checks →](https://slopstopper.dev/features.html#security)

### 🧹 Hygiene

Code complexity, and docs that stay findable, accurate and within a size budget.

[The hygiene checks →](https://slopstopper.dev/features.html#hygiene)

### ✅ Reliability

Whether the deployed site or API serves, works for a visitor, loads fast, passes accessibility and can be found.

[The reliability checks →](https://slopstopper.dev/features.html#reliability)

### 🤖 Operational

A failed run on `main` opens an issue, and a weekly agent proposes doc fixes for what merged.

[The operational checks →](https://slopstopper.dev/features.html#operational)

The suite does not deploy anything. The Features page shows [how this site deploys](https://slopstopper.dev/features.html#deployment) on Cloudflare, if you want to copy it.
