# From zero to slopstopper

🎓 The course

Twenty-two short lessons, each on one check: what it stops, the tool behind it, what a failure looks like and how to fix it. You start with nothing installed and finish able to read any check's output, fix what it found, tailor the suite to a repo, and add a check of your own.

You will need

## Python, the CLI and a demo repo.

Every lesson but lesson 20 runs in a small repo the CLI writes for you: "Lantern", a status page with one deliberate finding per check. Python 3.11 or newer, then:

```sh
pipx install slopstopper-cli
slopstopper demo                   # writes slopstopper-demo/
cd slopstopper-demo
git init -q -b main && git add -A && git commit -q -m "lantern"
```

Each lesson says which tool it needs beyond the CLI, and `slopstopper doctor` lists what is missing. Lesson 20 edits the CLI itself, so it runs in a checkout of the repository; [the syllabus](https://github.com/hungovercoders/slopstopper/blob/main/docs/learn/README.md) has the setup for it.

The lessons

## Read them in order, or jump to a check.

Each lesson has the same shape: why the check exists, the commands to type and the output to expect, a checkpoint, and an exercise. Start with lesson 0, or jump to the check you came for.

### Start here

What slop is, putting the suite into a repo, and the loop every later lesson repeats.

1. #### [Lesson 0: What slop is, and the five loops](https://slopstopper.dev/learn/00-what-slop-is.html)

   The problem, the thesis, the exit-code contract, the five loops
2. #### [Lesson 1: Install slopstopper into a repo](https://slopstopper.dev/learn/01-install.html)

   `slopstopper install`, the `install.sh` bootstrap, profiles, what landed, `doctor`
3. #### [Lesson 2: Run your first check and read its report](https://slopstopper.dev/learn/02-first-check-complexity.html)

   `hygiene:complexity`, the task → CLI → workflow chain, `.ss/reports/`

### Hygiene

The checks that keep a repo readable to the people and agents working in it.

1. #### [Lesson 3: Entry files: the AGENTS.md-first model](https://slopstopper.dev/learn/03-entry-files.html)

   `hygiene:entry-files`, token budgets, explicit routes
2. #### [Lesson 4: Docs structure: every doc has a route](https://slopstopper.dev/learn/04-docs-structure.html)

   `hygiene:docs-structure`, hops, line caps
3. #### [Lesson 5: Docs accuracy and docs size](https://slopstopper.dev/learn/05-docs-accuracy-and-size.html)

   `hygiene:docs-accuracy`, `hygiene:docs-size`, why one gates and one advises

### Security

Secrets in git history, unsafe code, vulnerable dependencies, headers, and scanning the running site.

1. #### [Lesson 6: Secrets](https://slopstopper.dev/learn/06-secrets.html)

   `security:secrets`, why history is what is scanned, revoke then rewrite
2. #### [Lesson 7: Static analysis](https://slopstopper.dev/learn/07-sast.html)

   `security:sast`, shape not text, the finding, fix the code not the rule
3. #### [Lesson 8: Dependencies and licences](https://slopstopper.dev/learn/08-dependencies.html)

   `security:vulnerability:all`, dependency review
4. #### [Lesson 9: Headers and CSP](https://slopstopper.dev/learn/09-headers-and-csp.html)

   `hygiene:csp-exceptions`, `security:api-headers`, the exceptions ledger, wildcard-plus-credentials
5. #### [Lesson 10: Dynamic scanning](https://slopstopper.dev/learn/10-dast.html)

   `security:dast`, the running thing, the gate, the ledger versus `rules.tsv`

### Reliability

Whether the site serves, works for a visitor, loads fast and can be found, and whether the API keeps its contract.

1. #### [Lesson 11: Smoke and end-to-end](https://slopstopper.dev/learn/11-smoke-and-e2e.html)

   `reliability:smoke`, `reliability:e2e`, does it serve and can a visitor get around
2. #### [Lesson 12: Accessibility](https://slopstopper.dev/learn/12-accessibility.html)

   `reliability:accessibility`, axe impact levels, the contrast rule
3. #### [Lesson 13: Core Web Vitals](https://slopstopper.dev/learn/13-core-web-vitals.html)

   `reliability:cwv`, LCP, TBT and CLS, budgets you tighten to what you measure
4. #### [Lesson 14: SEO and social share](https://slopstopper.dev/learn/14-seo.html)

   `reliability:seo`, the tags search and previews read
5. #### [Lesson 15: Discoverability: robots, sitemap, llms.txt and links](https://slopstopper.dev/learn/15-discoverability.html)

   `reliability:robots-txt`, `reliability:sitemap`, `reliability:llms-txt`, `reliability:broken-links`
6. #### [Lesson 16: API checks](https://slopstopper.dev/learn/16-api-checks.html)

   `reliability:api-health`, `reliability:api-latency`, `hygiene:openapi`, budgets from what you measured

### Running the suite

The workflows, the agent skills, tailoring the suite to a repo's shape, adding a check of your own, and running the suite across an organisation.

1. #### [Lesson 17: CI: the workflows and the PR feedback loop](https://slopstopper.dev/learn/17-ci.html)

   `ss-*.yml`, pinned actions, the PR summary, the issue a red main raises, auto-label, the deploy trigger
2. #### [Lesson 18: Agents: the install and triage skills](https://slopstopper.dev/learn/18-agents.html)

   The two Claude Code skills
3. #### [Lesson 19: Profiles and tailoring](https://slopstopper.dev/learn/19-profiles-and-tailoring.html)

   `profile show`, `detect` and `list`, `workflows.enabled`, the pin in `mise.toml`
4. #### [Lesson 20: Inside slopstopper: add a check](https://slopstopper.dev/learn/20-inside-slopstopper.html)

   The registry, the registration test, the shape every check shares
5. #### [Lesson 21: Across an organisation: the steward](https://slopstopper.dev/learn/21-steward.html)

   What the steward reads to find a repo, judge its pin and work a finding; an upgrade order; running one

Episodes

## A video for each lesson.

Each lesson has an episode to follow, cut from the same terminal at the same size. They are being recorded now, and each one is linked here and in [the syllabus](https://github.com/hungovercoders/slopstopper/blob/main/docs/learn/README.md) as it is published. Something wrong in a lesson? [Open an issue](https://github.com/hungovercoders/slopstopper/issues/new/choose) with its number.
