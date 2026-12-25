# PR feedback: one summary, compact detail

📚 Docs · Architecture

[Docs](https://slopstopper.dev/docs.html) › [Architecture](https://slopstopper.dev/docs/architecture/index.html) › PR feedback: one summary, compact detail

Every pull request gets one summary comment, and a failing check adds a short comment of its own; this page is why, and the format of each.

Every check writes a standalone report with an H1, an overall verdict, per-item sections, folded evidence and a "How to Fix" section. That is the right shape for a file you open deliberately and the wrong shape for twenty-nine of them stacked on a pull request, where the one thing a reviewer wants to know is whether anything failed.

Feedback arrives in two layers.

**One summary comment.** [`ss-pr-summary.yml`](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-pr-summary.yml) renders a single rolling comment covering every check:

```
## ❌ SlopStopper: 2 of 29 checks failed

| | Check | |
|---|---|---|
| ❌ | **Complexity** | logs → |
| ❌ | **SEO**        | logs → |

<details><summary>The other 27 checks</summary>…</details>
```

A green PR gets three lines and a group listing; a red one leads with the failures and folds the rest away.

It re-renders each time a check finishes on the PR's head commit: the checks the pull request started, and the preview checks `ss-cloudflare-deployed.yml` dispatches on its branch once the preview is up. A pull request from a fork gets the summary too.

**Compact per-check comments.** `slopstopper emit <check> --target pr-comment` no longer posts the report. It posts a verdict line, the failing items, and the report folded into a `<details>`:

```
### ❌ SEO: 2 issues

- og:image is missing
- canonical points at another domain

<details><summary>Full report and evidence</summary>…</details>
<sub>slopstopper · `reliability:seo` · head `abc1234` · run →</sub>
```

With `--on-pass=delete` a passing check *removes* its comment, so on a green PR the summary is the only thing there.

## Design decisions

**The summary reads GitHub, not the checks.** It is built from the workflow runs already recorded against the head commit (`GET /repos/{repo}/actions/runs?head_sha=…`), so it needs no coordination with the 29 check workflows and cannot race them into a half-written comment. The alternative is for each check to edit its own section of one shared comment. That is a read-modify-write on a single resource from 25 concurrent jobs, where a lost update silently drops a check's status. Reading the runs makes the comment a pure function of state GitHub already holds, so every re-render converges on the truth regardless of what order the checks finish in.

It fires on `workflow_run: completed` with `cancel-in-progress: false`, so the last render, which sees every conclusion, is the one that sticks. `workflow_run` only triggers for workflows on the default branch and cannot glob, so the triggering workflow list is explicit and has to grow when a check workflow is added.

**The verdict comes from the workflow, not from parsing the report.** `--status pass|fail` is passed in, because where "did it pass" lives is the workflow's knowledge, not the report's: every check's own step carries the verdict as its exit code (0 / 1 / 2, documented in [contributing](https://github.com/hungovercoders/slopstopper/blob/main/docs/contributing/README.md#exit-codes)), except `hygiene:docs-size`, which is advisory and always exits 0 while its report says `❌ Status: THRESHOLDS EXCEEDED`. Inferring a verdict from report text would get that one wrong, in the direction that hides failures. With no `--status`, the verdict is the exit code the check's last `slopstopper run` recorded (0 pass, 1 fail, 2 error), and `fail` when none was recorded, so a miswired workflow over-reports rather than silently greenwashing.

A workflow passes `--status` from its check step's outcome, which is success or failure: it cannot tell a finding (exit 1) from a check that could not run (exit 2: a missing tool, a scanner that died). `emit` can, from the recorded exit code, so a `--status fail` over a recorded 2 is posted as `⚠️ could not run`, and `emit --target issue` neither opens nor closes an issue for it. The job still fails: a check that did not run is not a pass.

A report too long for one comment (GitHub rejects a body over 65,536 characters and posts nothing) is cut at a line end, with a line saying the full report is in the run's artifacts. `emit` exits 2 when it could not post at all: no `gh`, no pull request in the event, no report, or a target the check declares no metadata for.

There is a third value, `warn`, for exactly the advisory case: it renders `### ⚠️ Docs Size: has alerts` and keeps the comment, so the per-check comment doesn't contradict the ✅ that check's green job gets in the summary table. `--on-pass=delete` only fires on `pass`.

**Naming isn't re-declared.** A check's label in a comment comes from `profiles.CHECK_WORKFLOWS` (check → workflow file) chained through `badges.WORKFLOW_DISPLAY` (workflow file → human label), so the string on a PR comment, a README badge and the summary table is the same string from the same place.

**Comments are found by a hidden marker.** Bodies carry `<!-- slopstopper:check=<name> -->`, so the upsert is exact rather than "does the body still contain the report's H1". The old discriminator substring is still tried as a fallback, so comments posted by an earlier CLI are updated in place instead of duplicated.

**Issues follow the same rule.** `emit --target issue` runs only for a non-PR run on `main`, so a preview or a branch dispatch never opens a production issue. The issue carries the `slopstopper` label (as does every issue or PR the suite raises: the workflow-failure tracker's and the doc updater's too, so `gh issue list --label slopstopper` finds all of them, and the `slopstopper` repo topic the installer sets finds the repos) plus the check's own labels (created when the repo lacks them; if one still can't be applied the issue is created unlabelled, and the body marker finds it next time), the `slopstopper:check=` marker and a `<!-- slopstopper:workflow=<file>.yml -->` marker. The workflow-failure tracker skips its generic issue only when an open issue carries the failing workflow's own marker, so one check's issue never silences another check's failure.

[Architecture](https://slopstopper.dev/docs/architecture/index.html) · [PR feedback: one summary, compact detail](https://slopstopper.dev/docs/architecture/pr-feedback.html) · [Project-shape profiles](https://slopstopper.dev/docs/architecture/profiles.html) · [slopstopper-steward: the org-wide operator](https://slopstopper.dev/docs/architecture/steward.html)
