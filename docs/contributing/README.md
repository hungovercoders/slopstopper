# Contributing

This document defines the default way to contribute to this project.

## Prerequisites

- Install Task (Taskfile runner): [taskfile.dev/installation](https://taskfile.dev/installation/)
- Verify installation: `task --version`

## Canonical interface: Taskfile (the `ss` namespace)

**Agents and contributors must use `task ss:<name>` instead of raw commands**
wherever possible. SlopStopper's task definitions live in
[`Taskfile.ss.yml`](../../Taskfile.ss.yml); the root
[`Taskfile.yml`](../../Taskfile.yml) is a thin integration layer that imports
them under the `ss` namespace via `includes:`. This keeps SlopStopper's
tasks isolated from anything a consumer has in their own root Taskfile.

The Taskfile is the single source of truth for build, test, lint and scan
operations so developers, AI agents and CI all run the same thing, with
no drift and no version skew.

Run `task --list` for the full set. The most-used ones:

| Task | What it does |
| ---- | ------------ |
| `task contributing:setup` | `npm install`, the CLI as an editable install in `cli/.venv` (the one every contributor task and pytest use), Playwright's Chromium, and the pre-push hook |
| `task contributing:test` | The CLI's pytest suite under `cli/tests/` (what `ci-cli.yml` runs) |
| `task contributing:run` | Serve `app/` on port 8080 via `slopstopper serve` (`PORT=…` to change it; `test:site` follows) |
| `task contributing:test:site` | Playwright smoke + a11y against `SITE_URL` (default the server above); `-- --ci` passes through |
| `task contributing:lint` | markdownlint over `docs/` (advisory, not a CI gate) |
| `task contributing:learn:check` | Run every marked command block of the course under `docs/learn/` in its sandbox, the demo repo for the check lessons or a scratch clone for the rest (`scripts/learncheck.py`, what the `learn` shards in `ci-cli.yml` run); `-- --page 03` for one lesson |
| `task contributing:learn:tapes` | Write each lesson's VHS tape, `docs/learn/tapes/NN.tape`, from its marked blocks (`scripts/learntapes.py`); `-- --check` reports stale tapes, which the `learn` job also does |
| `task contributing:learn:site` | Write the site's page for each lesson under `app/learn/`, plus the lesson entries in `app/sitemap.xml` and `app/llms.txt`, from `docs/learn/` (`scripts/learnsite.py`); `-- --check` reports stale pages, which `cli/tests/test_learn_site.py` and the `learn` job also do |
| `task contributing:docs:site` | Write the site's page for each reference doc under `app/docs/`, plus the section list on `app/docs.html` and the doc entries in `app/sitemap.xml` and `app/llms.txt`, from `docs/` (`scripts/docsite.py`; the converter is `scripts/sitemd.py`, shared with the lessons); `-- --check` reports stale pages, which `cli/tests/test_docs_site.py` also does |
| `task contributing:docs:diagrams` | Render each `mermaid` fence in `docs/` to an SVG per theme under `app/assets/docs/diagrams/` (`scripts/diagrams.js`, Playwright; installs mermaid into `.ss/mermaid/` on first use), then rewrite the doc pages with the images' sizes. Run it when `contributing:docs:site` reports a diagram not rendered |
| `task contributing:learn:record` | Record the lesson tapes as episode b-roll into `dist/learn/NN.mp4` via `demos/render.sh` (needs vhs, ttyd, ffmpeg); `-- 08` for one |
| `task contributing:tables` | Regenerate the per-category check tables and the README badges from the CLI's registry; `cli/tests/test_check_tables.py` fails while they are stale |
| `task ss:hygiene:complexity` | Cyclomatic complexity check (Lizard) |
| `task ss:hygiene:entry-files` | Enforce <2k token budget on entry files |
| `task ss:hygiene:docs-accuracy` | Catch broken links + stale task/workflow refs |
| `task ss:security:sast` | Static security scan (Semgrep) |
| `task ss:security:dast` | Dynamic security scan (OWASP ZAP) |
| `task ss:security:secrets` | Secrets detection (Gitleaks) |
| `task ss:security:vulnerability:all` | Dependency CVE scan (Trivy) |
| `task ss:reliability:smoke` | Smoke tests against a URL |
| `task ss:reliability:accessibility` | axe-core WCAG 2.1 AA audit |
| `task ss:reliability:cwv` | Lighthouse CI / Core Web Vitals |

For CI-style output (retries, HTML reports, fail-on-flake), pass
`--ci` through the Task `--` separator the same way the workflows do,
for example `task ss:reliability:accessibility -- --ci`. The same Task command
runs in both loops, and the flag toggles the run shape.

## Exit codes

Every check returns the same three codes, and CI gates on them directly,
so there is no per-check post-processing step deciding the verdict.

| Code | Meaning |
|---|---|
| `0` | Ran; nothing to fail on. Includes a graceful skip, because an unconfigured check is not a failing check |
| `1` | Ran; the repo failed it. Findings over a threshold, drift, a budget exceeded |
| `2` | Could not run. Missing tool, missing input, unreadable report, an argument the check has no parser for |

The full contract, and why it matters, is in the `slopstopper.checks`
package docstring; `cli/tests/test_exit_code_contract.py` checks every
check's docstring against what its code can actually return.

## Machine-readable output

The commands below take `--json` and then print one JSON value and
nothing else on stdout, so a skill, a workflow or a script reads it
instead of parsing the decorated text. The others (`discover`,
`templates`, `badges`, `cloudflare preview-url`) already print a single
plain value a shell can use. These shapes are a contract like the exit
codes: add a key freely, never rename or remove one without a note in the
CLI README. `cli/tests/test_cli.py` pins them, `cli/tests/test_demo.py` the `demo` row and `cli/tests/test_ruleset.py` the `ruleset` row.

| Command | Prints |
|---|---|
| `run --json <check>` | `{check, exit_code, status, failures, reports}`. `status` names the exit code (`pass`, `fail`, `cannot-run`); `failures` is the report's `- ❌` bullets, the same list the PR comment shows; `reports` is every file the check wrote this run under its report directory. A report an earlier run left behind counts as neither, so a check that could not run reports no failures. The check's own output goes to stderr |
| `doctor --json` | `{ok, exit_code, tools, workflows}`. Each tool row has `tool`, `needed_by`, `path`, `version`, `status` (`ok`, `missing`, `broken`, `skipped`), `problem` and `hint`; `workflows.checked` is false when GitHub could not be asked, else `workflows.disabled` lists `{name, state, inactive, fix}` |
| `profile list --json` | a list of `{name, default, summary, detail, disables, disables_without_api}` |
| `profile show --json` | `{profile, origin, configured, warning, summary, disabled: [{workflow, source}], re_enabled}` |
| `profile detect --json` | `{suggested, reason, active, matches}` |
| `profile expand <n> --json` | `{profile, workflows}`, or `{error}` with exit 2 |
| `profile disabled --json` | `{disabled}` |
| `config get <key> [<default>] --json` | the value as JSON: a list stays a list, an unset key prints the default (an explicit `""` included), or `null` when none was given |
| `checks list --json` | a list of `{name, summary, workflow, disabled}` |
| `demo --json` | `{out, written, skipped, failures}`: the directory, the files written and the ones left alone, and every deliberate finding as `{check, finding, fix}` |
| `ruleset --json` | `{path, exists, current, written, applied, required, left_out, added, removed}`: `required` is `[{context, workflow}]`, `left_out` is `[{workflow, reason}]`, `added`/`removed` are the checks the file gained and lost, `applied` is `created`, `updated` or `null`; or `{error}` with exit 2 |

## Quick verification checklist

Run these before opening a PR. Each one mirrors the equivalent CI check
exactly:

```bash
task contributing:test                # CLI pytest suite (ci-cli.yml)
task ss:hygiene:test                  # Full hygiene suite (also the pre-push hook)
task contributing:run                 # Serve app/ on :8080 in a separate terminal
task contributing:test:site           # Playwright smoke + a11y against it
task ss:reliability:cwv -- --url http://localhost:8080   # Lighthouse CI
task ss:security:sast                 # Semgrep
```

Or call the CLI directly if you'd rather skip the `task` shim layer
(`slopstopper serve &`, `slopstopper run reliability:smoke`, etc.), since
the shims are thin and call the same code path either way.

## The CLI test suite (pytest)

The product is the Python package under [`cli/`](../../cli/); its tests
live in `cli/tests/` and are the first thing to run after any change to a
check, the installer, or a workflow (several tests, such as `cli/tests/test_workflow_triggers.py`,
read the workflow files and the skills as fixtures, so a YAML edit
can fail a Python test).

```bash
task contributing:test                       # whole suite
task contributing:test -- -k docs_size       # filter (any pytest args after --)
task contributing:test -- -n 0 --pdb         # one process instead of one per core
task -t cli/Taskfile.yml test                # same thing, without the alias
```

The target creates and reuses a project-local venv at `cli/.venv/`
(gitignored) with the `test` extra installed, so it doesn't fight system
Python under PEP 668. CI runs the identical target from
[`ci-cli.yml`](../../.github/workflows/ci-cli.yml) on every pull request
and every push to `main`, whatever the change touches: the tests read
files all over the repo. A red run on `main` or the nightly schedule
raises a `❌ Workflow Failure:` issue.

## Workflow

- Create a focused branch for each change.
- Keep pull requests small and reviewable.
- Link changes to relevant decisions or issues when applicable.

## Pre-Merge Checks

- Verify tests and checks pass.
- Confirm documentation is updated when behavior or structure changes.
- Ensure no accidental scope creep is included.

## Actions are pinned to commits

Every third-party action in the hand-written workflows is pinned to a commit as `uses: owner/repo@<sha> # vN`, never to a tag. A tag can be moved; the job that publishes to PyPI with `id-token: write` should not run whatever a moved tag points at. Dependabot (`.github/dependabot.yml`) opens a weekly PR when a new release lands and updates both the SHA and the version comment, so pinning costs nothing day to day. `cli/tests/test_action_pins.py` fails on any floating ref. The gh-aw lock file is generated and carries its own pins, so edit the `.md` source and recompile, never the lock.

## Commit conventions

[Conventional Commits](https://www.conventionalcommits.org/):
`<type>(<scope>): <description>` where type is one of `feat`, `fix`,
`docs`, `style`, `test`, `chore`, `refactor`. Examples:

- `feat(site): add Taskfile bridge + live issue/PR links`
- `fix(install): correct REPO_URL after rename`
- `docs(agents): refresh visual conventions`

## Coding Conventions

- Prefer clarity over cleverness.
- Keep changes minimal and localized.
- Follow existing project style and naming patterns.

## Routes

| When you are…                                                              | Do this                                                                             |
| -------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| changing anything that ships to adopters (a check, workflow, skill, config key, template, page) | Read [CHANGE_MAP.md](CHANGE_MAP.md) before you start. It lists every surface each kind of change must touch |
| about to add a workflow, task, report path or external resource            | Read [PITFALLS.md](PITFALLS.md) first for workflow naming, the task namespace, CSP and brand contrast |
| re-recording the README demos, or adding a tape for a new command          | Read [DEMOS.md](DEMOS.md) for the tapes, the render pipeline and what each recording needs |
| changing the demo repo `slopstopper demo` writes, or pointing a lesson, a tape or an eval at it | Read [FIXTURE.md](FIXTURE.md) for what it contains, the findings it must keep, and the test that pins them |
