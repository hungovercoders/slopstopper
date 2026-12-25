# Privacy

🔏 The small print

What this site collects, what its host keeps, and which other services its pages reach. A tool whose checks audit other sites' headers and third-party loads should be able to say exactly what its own site does, so this page is kept in step with the site's configuration.

What this site collects

## Page views and load times. No cookies.

There are no accounts, no forms and no cookies. One analytics script runs: Cloudflare Web Analytics, which counts page views and measures how quickly pages load.

The pages are static. Apart from that one, the only scripts they load are the site's own: `theme.js`, which switches between the light and dark theme, `copy.js`, which powers the copy buttons on code blocks, `tabs.js`, which turns the features and tools pages' sections into tabs, and `feedback.js`, which loads the comments widget on the feedback page when you ask for it. The Content-Security-Policy on every path allows styles from this origin alone, scripts from this origin and from `static.cloudflareinsights.com` (where Cloudflare serves its analytics script), and none inline, so no other snippet can run even if one were injected. One page relaxes that policy further for the comments widget. Both are described below.

One setting stays in your browser: pressing the theme toggle in the header stores your choice of light or dark (the word `light` or `dark`, nothing else) in your browser's local storage, so the next page keeps it. It never leaves your browser, is cleared when you switch back to the theme your device already prefers, and is never written at all if you leave the toggle alone.

Hosting

## Cloudflare serves the pages.

Like any host, [Cloudflare](https://www.cloudflare.com/) processes your IP address and browser details to deliver each page. It keeps aggregate traffic statistics (how many requests, from which countries, with which status codes). Per-request logging (Cloudflare's Workers Logs) is switched off for this site, so no record of your individual visit is kept for the maintainers to read. The Worker that serves the site only redirects and serves files; it logs nothing of its own. Cloudflare's handling of that data is described in [its privacy policy](https://www.cloudflare.com/privacypolicy/). Nothing from it is combined with anything else or used to identify you.

Other services the pages reach

## Cloudflare Web Analytics on every page, Giscus on the feedback page.

- **Cloudflare Web Analytics, on every page.** As it serves each page, Cloudflare adds a script from `static.cloudflareinsights.com`. The script uses your browser's own performance measurements to report the page view and how quickly the page loaded. It sends that to Cloudflare through this site's own address, not to a separate analytics domain, and it sets no cookies. Fetching the script gives Cloudflare your IP address and browser details, as fetching the page already does. Cloudflare states that Web Analytics does not collect or use visitors' personal data; see [its description of the service](https://developers.cloudflare.com/web-analytics/about/). The maintainers see totals only: which pages are read and how fast they load.
- **Giscus, on the feedback page only, and only when you ask.** [The feedback page](https://slopstopper.dev/feedback.html) offers comments from [Giscus](https://giscus.app). Nothing is fetched from `giscus.app` until you press "Load comments"; pressing it loads a script from Giscus in an iframe under a page-scoped exception to the site's Content-Security-Policy, and sends your IP address, browser details and the page address to Giscus. Reading the page without pressing it sends nothing to anyone but Cloudflare. Commenting means signing in to GitHub, so GitHub and Giscus both see that visit and your GitHub identity, and the comment itself is stored as a GitHub Discussion on the SlopStopper repository. See [Giscus's privacy policy](https://github.com/giscus/giscus/blob/main/PRIVACY-POLICY.md) and [GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement). The exception, what leaves the site through it, and how the loader is pinned are written up in [the CSP exceptions doc](https://slopstopper.dev/docs/security/csp-exceptions.html).
- **Fonts** are served from this site, not from a font service.
- **Links** go to GitHub and hungovercoders.com. Following one is a visit to that site, under its own policy.

The CLI and the workflows

## They send nothing to this site.

The `slopstopper-cli` package and the `ss-*` workflows run in your own repository and your own CI. They send nothing to slopstopper.dev. The tools they drive fetch their own inputs from their own sources (Semgrep its rules, Playwright its browsers, Trivy its vulnerability database), and the Lighthouse report stays in your repo unless you opt in to its public upload.

Questions

## Ask on GitHub.

[Open an issue](https://github.com/hungovercoders/slopstopper/issues/new/choose) if anything here is unclear or looks out of date. This page was last checked against the site's configuration (`app/`, `worker/headers.json` and `wrangler.jsonc`) on 24 December 2026.
