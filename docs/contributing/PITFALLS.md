# Common pitfalls when extending SlopStopper

A short list of the most-hit gotchas. Each one has bitten somebody
before; the rule is "do the obvious thing the obvious way."

## Quality checks

- **Adding a quality check workflow but forgetting to add a matching
  Task target.** CI and local diverge, so contributors can't reproduce
  the failure. Every workflow that runs a check must invoke
  `task ss:<category>:<action>`; the same target must exist in
  [`Taskfile.ss.yml`](../../Taskfile.ss.yml).
- **Putting analysis output anywhere other than under
  `.ss/reports/<category>/`.** It won't be `.gitignore`d and could
  pollute the consumer's repo when they install SlopStopper.
- **Invoking a task without the `ss:` prefix.** A bare `hygiene:complexity`
  gives "Task not found"; the target is `task ss:hygiene:complexity`, because
  all SlopStopper tasks live under the `ss` namespace via the root
  `Taskfile.yml`'s `includes:` block. Use `task ss:hygiene:complexity`.

## Workflows

- **Creating a new workflow file without the `ss-` prefix.** It won't
  get grouped with the rest in the Actions UI, and consumers risk a
  clash when they install. Always name new workflows
  `ss-<category>-<action>.yml`. The single exception is
  `copilot-setup-steps.yml`, whose name is fixed by the platform.
- **Inlining `npx playwright install` in a workflow step.** The apt phase,
  the time-boxed download and the browser cache live once in
  `.github/actions/ss-playwright`; a workflow that needs Chromium runs
  `npm ci` and then `uses:` that action with `timeout-minutes` on the
  step, because composite steps carry no timeout of their own. A shape
  test fails on any copy.

- **Installing a scanner in a workflow step.** `pip install <tool>` or
  `curl … | tar` runs whatever upstream published that day. Put the
  tool, its version and its SHA-256 in
  `.github/actions/ss-setup/install-tool.sh` and ask for it with `tools:`
  on the ss-setup step. `cli/tests/test_pinned_tools.py` fails on a copy.
- **Adding a workflow that runs on `pull_request` without the
  concurrency block.** Each push to a PR starts every check again, and
  without the group above `jobs:` the runs on the replaced commit carry
  on to the end. Copy the block from
  [`ss-reliability-smoke-tests.yml`](../../.github/workflows/ss-reliability-smoke-tests.yml):
  it cancels only within one PR, so nothing on `main` is ever cancelled.
- **Putting a `paths:` filter on a shipped workflow's `pull_request`
  trigger, or giving a job a matrix or a computed name.** The check then
  cannot be required: a workflow that never starts leaves a required
  check waiting for ever, and a job whose shown name is not the one in
  the file cannot be named in a ruleset. Keep one fixed `name:` per job
  and skip work inside the job. `cli/tests/test_ruleset.py` fails on any
  of the three.
- **Adding a job without `timeout-minutes`.** A hang then runs to
  GitHub's six-hour limit. A check job takes the line every other check
  has, `${{ fromJSON(vars.SLOPSTOPPER_TIMEOUT_MINUTES || '30') }}`, so an
  adopter can raise it without editing a file a refresh rewrites.
- **Hard-coding `runs-on: ubuntu-latest` or the branch `main` in a shipped
  workflow.** A check job runs on `${{ vars.SLOPSTOPPER_RUNNER ||
  'ubuntu-latest' }}`, so an adopter can stay on the previous image while
  a tool catches up. The branch is named only in the forms
  `installer._BRANCH_FORMS` rewrites for a repo whose default branch is
  not `main`; `cli/tests/test_install_default_branch.py` fails on any other.
- **Backgrounding a server with the step's output attached.** `server &`
  leaves the runner waiting five seconds after the step ends, in every
  job that does it. Send the output to a file under `$RUNNER_TEMP` and
  print it in the step that stops the server, as the "Start local
  server" steps do.
- **Starting a job after every passing workflow.** `workflow_run` cannot
  filter on conclusion, so a job whose `if:` accepts `success` starts a
  runner for each green run on `main`. Do recurring housekeeping on a
  schedule, as the failure tracker's sweep does.
- **Scheduling a workflow on minute 0.** GitHub delays the top of the
  hour most and drops runs when it is busy. Pick an odd minute that no
  other workflow uses. A shape test fails on either.

## CSP and headers

- **Adding any external resource.** CSP blocks it silently in
  production; test in DevTools first. If the resource is genuinely
  required, open a per-path exception in
  [`worker/headers.json`](../../worker/headers.json) and document it
  in [`docs/security/CSP_EXCEPTIONS.md`](../security/CSP_EXCEPTIONS.md),
  because the `ss:hygiene:csp-exceptions` check fails the build if they
  drift apart.
- **Adding a third-party script, form or analytics snippet without
  updating the privacy page.** `app/privacy.html` and the footer line on
  every page state what the site collects and which services its pages
  reach. They are only true while that list matches `worker/headers.json`
  and the pages; a new origin, embed or form is a change to both, in the
  same PR, with the page's "last checked" date moved. `ss:hygiene:privacy`
  fails until the page names the new origin.

## Site (`app/`)

- **Editing `app/index.html` but forgetting `aria-current="page"` on
  the active nav link.** It is an accessibility regression that
  axe-core catches on every PR.
- **Tweaking `--accent` to use it as text colour.** It fails AA contrast.
  Use `--accent-deep` for text on light backgrounds, `--accent` for
  decorative shapes only.
- **Adding to one HTML page's header but not the others.** There is
  no build step or SSI, so the nav drifts. Change one, change all seven,
  then `task contributing:learn:site` and `task contributing:docs:site`
  to copy the chrome into the generated pages.
- **Linking a page to a doc on GitHub.** Every reference doc an adopter
  reads is a page under `app/docs/` (`scripts/sitemd.py`'s `doc_page`
  gives the path), so a "learn more" link stays on the site. A GitHub
  link is for source (a workflow, a check module, a Taskfile) and for
  the docs about working on this repository, which the site does not
  carry: the site is for users, and contributing goes through GitHub.
- **Writing a hex colour into page CSS or an inline SVG.** It stays
  that colour in the dark theme. Every colour is a token from
  `app/shared.css` (`var(--ink)` works in an SVG attribute), and the
  dark palette is declared twice there, so a new token goes in all
  three places. The accessibility audit has to pass with the OS set to
  dark as well as light.
