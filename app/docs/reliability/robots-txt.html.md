# robots.txt Discoverability Check

📚 Docs · Reliability

[Docs](https://slopstopper.dev/docs.html) › [Reliability](https://slopstopper.dev/docs/reliability/index.html) › robots.txt Discoverability Check

Audits your site's `/robots.txt`: a stray `Disallow: /` that would de-index the whole site fails, and a `Sitemap:` pointer is required. `/robots.txt` is the [Robots Exclusion Protocol](https://www.rfc-editor.org/rfc/rfc9309.html) file every crawler reads first, and a `Disallow: /` leaked from a staging config silently removes a whole public site from search. It complements [`ss:reliability:seo`](https://slopstopper.dev/docs/reliability/seo.html) (what human crawlers read) and [`ss:reliability:llms-txt`](https://slopstopper.dev/docs/reliability/llms-txt.html) (what AI assistants read).

## What gets validated

The check fetches `/robots.txt` and asserts it is present and does not sabotage discoverability.

**Hard-fail (exit 1):**

- The file is reachable (HTTP 200)
- The body is non-empty
- The `User-agent: *` group has no blanket `Disallow: /` (or `/*` or `*`, which crawlers read the same way), unless `allow_disallow_all` says otherwise
- At least one `Sitemap:` directive is present
- The AI agents are let in, or kept out, as `ai_answers` and `ai_training` say (only once you set them; see [AI agents](https://slopstopper.dev/docs/reliability/robots-txt.html#ai-agents))

**Advisory (notes only):**

- Content-Type is `text/plain`
- No `Llms:` line. It is not a robots.txt directive: no crawler reads it, Lighthouse's `robots-txt` audit counts it as an unknown directive and scores the file 0 (which costs the Core Web Vitals SEO category), and `/llms.txt` is found at its own path, which the `llms-txt` check covers
- When `check_links` is on, the `Sitemap:` URLs are HEAD-verified as reachable (non-4xx/5xx)

Lighthouse's SEO audit (run by `ss:reliability:cwv`) already checks that robots.txt *parses*, but it buries accidental blanket blocking and a missing sitemap pointer. This check surfaces those two failures as a named, first-class gate.

## Configuration

Read from environment variables or `.slopstopper.yml`'s `reliability.robots_txt` block:

| Variable / key | Default | Purpose |
| --- | --- | --- |
| `ROBOTS_TXT_TEST_URL` | (none, required) | Base URL to audit |
| `ROBOTS_TXT_PATH` | `/robots.txt` | Path to the file |
| `reliability.robots_txt.allow_disallow_all` | `false` | Permit a blanket `Disallow: /` (`--allow-disallow-all`) |
| `reliability.robots_txt.check_links` | `false` | HEAD-verify Sitemap: URLs resolve (`--check-links`) |
| `reliability.robots_txt.ai_answers` | `ignore` | `allow`, `block` or `ignore` for the agents that fetch a page to answer a question (`--ai-answers`) |
| `reliability.robots_txt.ai_training` | `ignore` | `allow`, `block` or `ignore` for the crawlers that collect training data (`--ai-training`) |
| `reliability.robots_txt.ai_extra_agents` | `[]` | More user agents to assess: `Name` (answers) or `Name:training` |

A `require_llms` key is ignored with a note.

## AI agents

A `robots.txt` can shut out the AI agents by name while `User-agent: *` stays open, and a CDN can add such a block with no change in your repo: Cloudflare's managed `robots.txt` prepends one when its AI policies are set to block. Nothing errors. The site stops appearing in AI answers, or keeps feeding training crawlers you meant to turn away.

The report always carries a table of the known AI agents, whether this file disallows each from the whole site, and which `User-agent` group decided it:

| Fetches for | Agents assessed |
| --- | --- |
| answers (an AI search index, or an assistant fetching for a person) | `OAI-SearchBot`, `ChatGPT-User`, `Claude-SearchBot`, `Claude-User`, `PerplexityBot`, `Perplexity-User` |
| training (data a model is trained on) | `GPTBot`, `ClaudeBot`, `Google-Extended`, `Applebot-Extended`, `CCBot`, `meta-externalagent`, `Bytespider`, `Amazonbot` |

The table fails nothing until you say what you intend. The two uses are separate switches because a site can want one and not the other:

```yaml
reliability:
  robots_txt:
    ai_answers: allow     # fail when a search or assistant agent is disallowed
    ai_training: block    # fail when a training crawler is not disallowed
```

An agent counts as disallowed when the group it obeys (the one that names it, else `User-agent: *`) has a `Disallow` matching every path and no `Allow` that does. The list of names goes out of date: add to it with `ai_extra_agents`, and read an agent that is not in the table as not assessed. A `Content-Signal:` line under `User-agent: *` is shown beside the table, and one that contradicts your setting is a note. It is not a standard directive, so it never fails the check.

Run the check against the deployed site to see what a CDN adds: a pull request's run reads the file from the local build. `robots.txt` is a request, not a barrier. Keeping a crawler out for certain takes a block at the CDN or the server.

## Running it

```sh
# Audit a deployed site
task ss:reliability:robots-txt -- https://your-site.example.com

# Audit the local build and verify the referenced URLs resolve
ROBOTS_TXT_TEST_URL=http://localhost:8080 \
task ss:reliability:robots-txt -- --check-links
```

Generated reports are written to:

- `.ss/reports/robots-txt/robots-txt-report.md` (human-readable)
- `.ss/reports/robots-txt/robots-txt-report.json` (machine-readable)

## Authoring a robots.txt

A minimal, healthy file for a public site:

```
User-agent: *
Allow: /

Sitemap: https://example.com/sitemap.xml
```

This site's own file, [`app/robots.txt`](https://github.com/hungovercoders/slopstopper/blob/main/app/robots.txt), is the canonical example.

## Why this exists

A single wrong line in robots.txt can de-index a whole site, and the failure is silent, because nothing errors and traffic evaporates over the following weeks. A deploy-time gate turns that slow, invisible failure into a red check on the PR that introduced it. The sitemap-pointer assertion completes the picture: crawlers that read robots.txt find the URL inventory rather than guessing.

## CI integration

The [`ss-reliability-robots-txt-check.yml`](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-robots-txt-check.yml) workflow runs on every PR, every push to `main`, on `deployment_status` success, daily, and on a `url` dispatch (which is how `ss-cloudflare-deployed.yml` runs it after a Workers Builds deploy). PR runs comment back with pass/fail and a link to the artefact.

[Reliability Testing](https://slopstopper.dev/docs/reliability/index.html) · [Accessibility Monitoring](https://slopstopper.dev/docs/reliability/accessibility.html) · [Markdown for Agents Check](https://slopstopper.dev/docs/reliability/agent-markdown.html) · [Core Web Vitals](https://slopstopper.dev/docs/reliability/cwv.html) · [E2E Journeys](https://slopstopper.dev/docs/reliability/e2e.html) · [llms.txt AI-Discoverability Check](https://slopstopper.dev/docs/reliability/llms-txt.html) · [robots.txt Discoverability Check](https://slopstopper.dev/docs/reliability/robots-txt.html) · [SEO & Social-Share Metatag Check](https://slopstopper.dev/docs/reliability/seo.html) · [sitemap.xml Completeness + Drift Check](https://slopstopper.dev/docs/reliability/sitemap.html)
