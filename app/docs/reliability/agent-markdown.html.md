# Markdown for Agents Check

📚 Docs · Reliability

[Docs](https://slopstopper.dev/docs.html) › [Reliability](https://slopstopper.dev/docs/reliability/index.html) › Markdown for Agents Check

Asks each page for a markdown version of itself and checks that what comes back is the page. An AI agent reading a site spends its context on whatever the server sends: a page's HTML carries navigation, scripts and markup around the words, and the same page as markdown is commonly a fraction of the tokens. [`ss:reliability:llms-txt`](https://slopstopper.dev/docs/reliability/llms-txt.html) checks the map of the site; this checks the pages the map points at. [`ss:reliability:seo`](https://slopstopper.dev/docs/reliability/seo.html) checks that the HTML itself is readable without JavaScript.

## The three routes

A page can offer markdown three ways. The check tries them in this order and takes the first that answers:

| Route | What the check does | How a site offers it |
| --- | --- | --- |
| `negotiate` | Requests the page with `Accept: text/markdown` and expects `Content-Type: text/markdown` back | A CDN converts at the edge with no build change (Cloudflare's **Markdown for Agents**, under AI Crawl Control), or the origin does it |
| `link` | Reads the page's head for `<link rel="alternate" type="text/markdown" href="…">` and fetches the `href` | The build writes a markdown file per page and names it in the head |
| `twin` | Fetches the page's URL plus `.md` (`/guide.html.md`, `/docs/index.html.md`: the [llmstxt.org](https://llmstxt.org/) convention), then `.html` swapped for `.md` (`/guide.md`, `/docs/index.md`) | The build writes a markdown file beside each page |

## What gets validated

**Hard-fail (exit 1), whatever `require` says:**

- A `<link rel="alternate" type="text/markdown">` whose `href` is not there, is empty or returns HTML. The page sends every agent to it
- A markdown version that does not contain the page's `<h1>`: it is another page's, or a stale copy
- A markdown version carrying less than `min_share` of the page's visible text (measured against `<main>` when the page has one): a stub, or a conversion of a page that is empty until JavaScript runs
- The page itself does not return HTTP 200

A 200 response whose body is HTML is never accepted as markdown, so a single-page app that answers every path with its index page does not pass by accident.

**Decided by `require`:** a page that offers no markdown version by any route.

| `require` | A page without markdown |
| --- | --- |
| `false` (default) | A note in the report. Serving markdown is an unratified convention, so the check starts by reporting |
| `true` | Fails |
| `deployed` | Fails, except when the audited URL is a loopback host (`localhost`, `127.0.0.1`). A pull-request run audits a local build, where a CDN's conversion cannot be seen; the scheduled and post-deploy runs audit the deployed site, where it can |

**Advisory (notes only):**

- The markdown is served as `text/plain` or `application/octet-stream`, not `text/markdown` (a static host that does not know `.md`)
- A page's markdown is larger than `max_tokens`

The report lists, per page, the markdown URL, the route that found it, its size in tokens and the share of the page's text it carries. Tokens are the server's own `x-markdown-tokens` header when it sends one; otherwise an estimate of four characters to a token, shown with a `~`.

## Configuration

Read from flags, environment variables or `.slopstopper.yml` (precedence in that order):

| Variable / key | Default | Purpose |
| --- | --- | --- |
| `AGENT_MARKDOWN_TEST_URL` | (none, required) | Base URL to audit |
| `AGENT_MARKDOWN_PAGES` / `pages.agent_markdown` | `pages.seo`, then `/` | The pages to ask (`--pages`) |
| `AGENT_MARKDOWN_REQUIRE` / `reliability.agent_markdown.require` | `false` | `false`, `true` or `deployed` (`--require`) |
| `reliability.agent_markdown.routes` | `[negotiate, link, twin]` | The routes tried, in order (`--routes`) |
| `reliability.agent_markdown.min_share` | `0.25` | Markdown text over page text, below which the markdown fails |
| `reliability.agent_markdown.max_tokens` | `25000` | Note when a page's markdown is larger. `0` turns the note off |

## Running it

```sh
# Audit a deployed site: the only run that sees a CDN's conversion
task ss:reliability:agent-markdown -- https://your-site.example.com

# Audit the local build, failing any page without a markdown version
AGENT_MARKDOWN_TEST_URL=http://localhost:8080 \
task ss:reliability:agent-markdown -- --require true --pages /,/docs/
```

Generated reports are written to:

- `.ss/reports/agent-markdown/agent-markdown-report.md` (human-readable)
- `.ss/reports/agent-markdown/agent-markdown-report.json` (machine-readable)

## Offering markdown

Pick one route and set `require` once every page answers.

- **Behind Cloudflare:** turn on Markdown for Agents for the zone. Nothing changes in the repo, and the local build still has no markdown, so use `require: deployed`. Ask a deployed page yourself with `curl -sI -H 'Accept: text/markdown' https://your-site.example.com/`
- **A static site generator:** emit the markdown source beside each page (`/guide.md` next to `/guide.html`). Most generators have a setting or plugin for it. The check finds twins without a `<link>`; add the `<link>` when the file lives somewhere else, or so an agent that does not guess finds it. This works on any host and on a pull request's local build, so `require: true` holds everywhere
- **Plain HTML files, hand-written or built, with no markdown source:** `slopstopper markdown build <dir>`, below
- **A server-rendered app:** answer `Accept: text/markdown` on the page's own route with `Content-Type: text/markdown` and `Vary: Accept`

### `slopstopper markdown build`

```sh
slopstopper markdown build dist            # after the site's build, before the deploy
slopstopper markdown build app --check     # committed twins: exit 1 when one is stale
```

For every `.html` page under the directory it writes `<page>.html.md` beside it (`/index.html.md` for `/`) and adds `<link rel="alternate" type="text/markdown">` to the page's head when the page does not name its twin yet. Static files, so any host serves them and `require: true` holds on a pull request too. slopstopper.dev's own twins are written this way.

- **What becomes the markdown:** the page's `<main>`, else `[role=main]`, the first `<article>`, or the body without its header, footer, nav and aside, with the `<h1>` first (the `<title>` when there is none). Scripts, styles, inline SVG, form controls and anything `hidden` or `aria-hidden` are left out
- **Links** are made absolute under `--base-url`, which defaults to `urls.production`; with neither they stay as written
- **What it touches:** the twin, and one line in a page's head (`--no-link` leaves pages alone). Nothing is deleted; a twin whose page is gone is named for you to remove. `--exclude '<glob>'` skips pages; dot-directories and `node_modules` are always skipped
- **Where to run it:** in the build script when the site has one, so the workflows' local build and the deploy both carry the twins; by hand, with `--check` in CI, when the pages are committed
- **When not to:** a site generated from markdown should publish that source instead, and a page that is empty until JavaScript runs converts to nothing

## Troubleshooting

**Every page reports "No markdown version" on a pull request but the site has Markdown for Agents on:** the pull-request run audits `localhost`, which the CDN is not in front of. That is a note, and `require: deployed` keeps it one.

**"does not contain the page's heading":** open the markdown URL from the report's table. A twin written at build time went stale (`slopstopper markdown build <dir> --check` names it), or the path resolves to a different page's file.

**"carries N characters against the page's M":** the markdown is a stub. When the route is `negotiate`, the converter read an HTML shell that is empty until JavaScript runs: `ss:reliability:seo` fails the same page for the text its served HTML carries.

**A page that should not have a markdown version fails under `require: true`:** list the pages that should in `pages.agent_markdown`; the check asks only those.

## Workflow

`.github/workflows/ss-reliability-agent-markdown-check.yml` runs on pull requests, pushes to `main`, a daily schedule, `deployment_status` events and the post-deploy dispatch from `ss-cloudflare-deployed.yml`. It posts a rolling PR comment while failing and removes it on a pass.

[Reliability Testing](https://slopstopper.dev/docs/reliability/index.html) · [Accessibility Monitoring](https://slopstopper.dev/docs/reliability/accessibility.html) · [Markdown for Agents Check](https://slopstopper.dev/docs/reliability/agent-markdown.html) · [Core Web Vitals](https://slopstopper.dev/docs/reliability/cwv.html) · [E2E Journeys](https://slopstopper.dev/docs/reliability/e2e.html) · [llms.txt AI-Discoverability Check](https://slopstopper.dev/docs/reliability/llms-txt.html) · [robots.txt Discoverability Check](https://slopstopper.dev/docs/reliability/robots-txt.html) · [SEO & Social-Share Metatag Check](https://slopstopper.dev/docs/reliability/seo.html) · [sitemap.xml Completeness + Drift Check](https://slopstopper.dev/docs/reliability/sitemap.html)
