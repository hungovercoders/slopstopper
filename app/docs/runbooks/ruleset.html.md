# Require the checks before a merge

📚 Docs · Runbooks

[Docs](https://slopstopper.dev/docs.html) › [Runbooks](https://slopstopper.dev/docs/runbooks/index.html) › Require the checks before a merge

Make the installed SlopStopper checks required on the default branch, so a pull request cannot merge until each one has run and passed. The suite reports every check on every pull request; this is what turns a red one from a warning into a stop.

`slopstopper ruleset` writes a GitHub [repository ruleset](https://docs.github.com/en/repositories/configuring-branches-and-other-settings-in-your-repository/managing-rulesets/about-rulesets) as a JSON file and, when asked, applies it. It is opt-in: `slopstopper install` never creates one, because a ruleset changes who can merge.

## Before you start

- **Get the checks green first.** A required check that is red blocks every pull request, the one that would fix it included.
- **You need admin rights** on the repository to apply a ruleset. Anyone can write the file.
- **A private repository needs a paid GitHub plan** for rulesets. On a free plan the file is still written; GitHub refuses the apply and says so.
- **Direct pushes to the default branch stop working.** A required status check means a commit reaches the branch only through a pull request whose checks passed. A bot or script that pushes to the default branch needs a bypass (see [What is yours to change](https://slopstopper.dev/docs/runbooks/ruleset.html#what-is-yours-to-change)).

## Write the file

From the repo root:

```sh
slopstopper ruleset
```

This writes `.github/rulesets/slopstopper.json` and prints the checks it requires, one per installed `ss-*.yml` workflow, read from the workflows on disk. A `library` repo therefore requires fewer than a `ui` one, and a workflow you deleted is not required. Commit the file: the diff is the record of what became required, and when.

A workflow is left out, and named with the reason, when its check cannot be relied on to report on every pull request: its trigger has a `paths:` filter, a job has a computed or matrix name, or the repo's profile switches it off. No shipped workflow is left out for the first two; one you edited may be.

## Put it in force

```sh
slopstopper ruleset --apply
```

`--apply` writes the file, then creates the ruleset with `gh`. Without `gh` or without admin rights, import the file instead: **Settings → Rules → Rulesets → New ruleset → Import a ruleset**.

It refuses while GitHub has a required workflow switched off (it disables scheduled workflows after 60 days without activity) and prints the command that enables each one. Such a workflow runs on no trigger, so its check would never report.

## After a refresh

A refresh can add, remove or rename a check. `slopstopper install` rewrites an existing `.github/rulesets/slopstopper.json` to match and says so, but the ruleset on GitHub keeps the old list until you apply the new one:

```sh
slopstopper ruleset --check    # exit 1 when the file is out of date
slopstopper ruleset --apply
```

Do this in the same pull request as the refresh. A ruleset that still names a check which no longer runs leaves every pull request waiting on it, shown as "Expected — Waiting for status to be reported".

## What is yours to change

Slopstopper owns the list of required checks and nothing else.

- **In the file:** the name, `enforcement`, `bypass_actors`, `conditions` and any other rule are kept as you wrote them when the file is regenerated. Set `strict_required_status_checks_policy` to `true` to require a branch to be up to date before it merges.
- **On GitHub:** `--apply` on a ruleset that already exists sends only its rules, with the list of checks replaced. A bypass you added in the settings page, or a change of enforcement, stays. For the same reason a later edit to another field of the file does not reach a ruleset that already exists: make that change in the settings page, or delete the ruleset there and apply again.
- **Your own required checks** (a test suite, a build) go in a ruleset of your own. GitHub applies every ruleset that matches a branch, and a check added to this one is removed on the next regenerate.
- **To stop requiring the checks,** disable or delete the ruleset in the settings page and delete the file, or a later `--apply` recreates it.

Each check is pinned to the GitHub Actions app, so a commit status of the same name from another source does not satisfy it. The app id is github.com's. On GitHub Enterprise Server run `slopstopper ruleset --source any` once; the file then keeps that choice.

## Exit codes and JSON

| Code | Meaning |
| --- | --- |
| 0 | the file was written or already matched; with `--check`, it matches; with `--apply`, GitHub accepted it |
| 1 | with `--check`, the file is out of date with the installed workflows |
| 2 | no installed workflow reports on pull requests, there is no file to compare, the file is not a ruleset, or GitHub refused |

`--json` prints one object: `{path, exists, current, written, applied, required, left_out, added, removed}`, or `{error}` with exit 2.

[Runbooks](https://slopstopper.dev/docs/runbooks/index.html) · [Adopting SlopStopper](https://slopstopper.dev/docs/runbooks/install.html) · [Install the SlopStopper Claude Code skills](https://slopstopper.dev/docs/runbooks/install-skills.html) · [Require the checks before a merge](https://slopstopper.dev/docs/runbooks/ruleset.html) · [Upgrade the pinned slopstopper-cli](https://slopstopper.dev/docs/runbooks/upgrade-cli.html)
