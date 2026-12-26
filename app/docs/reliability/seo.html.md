# SEO & Social-Share Metatag Check

📚 Docs · Reliability

[Docs](https://slopstopper.dev/docs.html) › [Reliability](https://slopstopper.dev/docs/reliability/index.html) › SEO & Social-Share Metatag Check

Asserts the tags a search engine and a link preview read on each page: title, description, canonical, OpenGraph and Twitter Card, with the share image reachable.

Two complementary checks share the job:

1. **Lighthouse SEO category** runs as part of `ss:reliability:cwv`, gated at score ≥ 0.9 (see [`cli/slopstopper/data/lighthouserc.json`](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/lighthouserc.json)). It covers the SEO basics of meta description, `viewport`, `lang`, canonical, robots, indexability and link-text quality.
2. **SEO metatag check** is `ss:reliability:seo`, implemented in [`cli/slopstopper/checks/seo.py`](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/checks/seo.py). It validates the social-share tags Lighthouse does **not** flag (OpenGraph + Twitter Card) plus reachability of the OG image.

## What gets validated

For each page in `SEO_PAGES`, the script asserts the following are present and non-empty:

**Core SEO**

- `<title>` (warns if > 70 chars)
- `<meta name="description">` (warns if > 160 chars)
- `<meta name="viewport">`
- `<link rel="canonical">` (noted if it is not an absolute URL)

The head is everything before the first element that belongs in the body, so a page that leaves out the optional `<head>` and `<body>` tags (as a minifier does) is read like any other.

**OpenGraph**

- `og:title`, `og:description`, `og:type`, `og:url`
- `og:image` (skip it with `SEO_REQUIRE_OG_IMAGE=0`)
- `og:url` and `og:image` are absolute `http(s)` URLs. A share crawler reads them away from the page, so a relative `og.png` names no image.
- If `og:image` is present and `SEO_VERIFY_OG_IMAGE` is not `0`, the script HEAD-fetches the URL and asserts a 200 response with an `image/*` content type.
- On a run against `localhost`, a share image on the site's own origin (the one `og:url` or the canonical names) is fetched from the build under test, not from production: the build is what is being audited, and production may not carry a new image yet. An image on another origin, and every image on a deployed run, is fetched where the tag points. `SEO_OG_IMAGE_BASE` (`--og-image-base`) sets the origin to fetch from explicitly.

**Twitter Card**

- `twitter:card` (warns if not `summary`, `summary_large_image`, `app` or `player`)
- `twitter:title`, `twitter:description`
- `twitter:image` (same toggle as `og:image`). It must be an absolute URL, and where it names a different file from `og:image` it is fetched and verified the same way.

OpenGraph and Twitter tags are found under `property=` or `name=`; pages write either and the crawlers read either.

**Content in the served HTML**

- The page's visible text, as the server sends it, reaches `min_text_chars` (50 non-space characters, about a sentence: the floor separates a page with nothing to read from a page, and a short page passes). Scripts, styles, templates and the `<noscript>` fallback are not text. On a page with a `<main>` element the text is measured inside it, so a server-rendered header and footer around an empty `<main>` does not pass.
- An `<h1>` is present in the served HTML (a note when it is not).

The browser checks (smoke, accessibility, E2E) run scripts, so a page that is empty until JavaScript runs passes all of them. A client that runs none reads the empty shell: most AI agents, link-preview fetchers and some crawlers. This is the one assertion in the suite about what such a client gets. A page that is an app by design, with nothing to read, stays out of `pages.seo`, or the floor is lowered.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `SEO_TEST_URL` | (none, required) | Base URL to audit |
| `SEO_PAGES` | `/` | Comma-separated paths, e.g. `/,/features.html,/tools.html` |
| `SEO_REQUIRE_OG_IMAGE` | `1` | `0` to skip OG/Twitter image presence assertions |
| `SEO_VERIFY_OG_IMAGE` | `1` | `0` to skip the HEAD reachability check on the image URL |
| `SEO_MIN_TEXT_CHARS` / `reliability.seo.min_text_chars` | `50` | Visible text a served page must carry, in non-space characters (`--min-text-chars`); `0` turns the assertion off |

## Running it

```sh
# Audit a deployed site
task ss:reliability:seo -- https://your-site.example.com

# Audit the local build with specific paths
SEO_TEST_URL=http://localhost:8080 \
SEO_PAGES="/,/features.html,/tools.html" \
task ss:reliability:seo

# Skip the og:image reachability check (useful if the image lives behind auth or a CDN)
SEO_TEST_URL=https://your-site.com \
SEO_VERIFY_OG_IMAGE=0 \
task ss:reliability:seo
```

Generated reports are written to:

- `.ss/reports/seo/seo-metatags-report.md` (human-readable)
- `.ss/reports/seo/seo-metatags-report.json` (machine-readable)

## Why this exists

Lighthouse's SEO category passes a site with no OpenGraph or Twitter Card metadata as long as the basics (description, viewport, canonical) are present. But the moment that site gets shared in Slack, Twitter/X, LinkedIn or Discord, the preview is empty, with no image, no title and no description. This check closes that gap. It's also what tools like [metatags.io](https://metatags.io/) verify by eye; this check makes the same verification deterministic and CI-gated.

## CI integration

The [`ss-reliability-seo-check.yml`](https://github.com/hungovercoders/slopstopper/blob/main/.github/workflows/ss-reliability-seo-check.yml) workflow runs on every PR, every push to `main`, on `deployment_status` success, daily, and on a `url` dispatch (which is how `ss-cloudflare-deployed.yml` runs it after a Workers Builds deploy). PR runs comment back with pass/fail and a link to the artefact.

[Reliability Testing](https://slopstopper.dev/docs/reliability/index.html) · [Accessibility Monitoring](https://slopstopper.dev/docs/reliability/accessibility.html) · [Markdown for Agents Check](https://slopstopper.dev/docs/reliability/agent-markdown.html) · [Core Web Vitals](https://slopstopper.dev/docs/reliability/cwv.html) · [E2E Journeys](https://slopstopper.dev/docs/reliability/e2e.html) · [llms.txt AI-Discoverability Check](https://slopstopper.dev/docs/reliability/llms-txt.html) · [robots.txt Discoverability Check](https://slopstopper.dev/docs/reliability/robots-txt.html) · [SEO & Social-Share Metatag Check](https://slopstopper.dev/docs/reliability/seo.html) · [sitemap.xml Completeness + Drift Check](https://slopstopper.dev/docs/reliability/sitemap.html)
