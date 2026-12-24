import { test, expect } from '@playwright/test';

const targetUrl =
  process.env.BROKEN_LINKS_TEST_URL ||
  process.env.SMOKE_TEST_URL ||
  process.env.BASE_URL ||
  'http://localhost:8080';

const pagesToScan = (process.env.BROKEN_LINKS_PAGES || '/')
  .split(',')
  .map((s) => s.trim())
  .filter(Boolean);

/**
 * A configured page path, resolved under the base URL. Paths are relative to
 * the base even with a leading `/`, so `/about` under
 * `https://org.github.io/project/` is `/project/about`, never the host root.
 */
function pageUrl(path: string): string {
  const base = targetUrl.endsWith('/') ? targetUrl : `${targetUrl}/`;
  return new URL(path.replace(/^\/+/, ''), base).href;
}

// How many links are requested at once, and how long one may take. A site
// with hundreds of links is checked in batches so the test neither waits
// on them one by one nor opens hundreds of connections to the server.
const CONCURRENCY = 8;
const LINK_TIMEOUT_MS = 15_000;
// Navigation plus collecting the links, before any link is requested.
const PAGE_BUDGET_MS = 30_000;

// What each link answered. Pages share most of their links (the nav, the
// footer), so within a worker a link is requested once however many pages
// carry it.
const answers = new Map<string, Promise<string | null>>();

/** Null when the link answers below 400, else what went wrong. */
function check(request: import('@playwright/test').APIRequestContext, link: string): Promise<string | null> {
  let answer = answers.get(link);
  if (!answer) {
    answer = request
      .get(link, { timeout: LINK_TIMEOUT_MS })
      .then((response) => (response.status() >= 400 ? `returned ${response.status()}` : null))
      .catch((error: Error) => `did not answer (${error.message.split('\n')[0]})`);
    answers.set(link, answer);
  }
  return answer;
}

test.describe('Broken Link Checks', () => {
  test.use({ baseURL: targetUrl });

  // One test per page, so pages are scanned in parallel and a failure
  // names the page whose link is broken.
  for (const path of pagesToScan) {
    test(`${path}: internal links return successful responses`, async ({ page, request }) => {
      const configuredRoot = pageUrl('/');

      const response = await page.goto(pageUrl(path));
      // A page that does not answer has no links to collect, and an empty
      // list would read as "no broken links".
      expect(
        response && response.status() < 400,
        `page to scan did not load: ${path} returned ${response ? response.status() : 'no response'}`,
      ).toBe(true);
      // The base may redirect to another origin (http to https, apex to
      // www). The site is then wherever the browser landed, so links are
      // judged against that origin as well as the configured one.
      const landedRoot = configuredRoot.replace(new URL(configuredRoot).origin, new URL(page.url()).origin);

      const hrefs = await page.locator('a[href]').evaluateAll((anchors) =>
        anchors
          .map((a) => a.getAttribute('href'))
          .filter((href): href is string => Boolean(href)),
      );

      const links = new Set<string>();
      for (const href of hrefs) {
        if (/^(#|mailto:|tel:|javascript:|data:|vbscript:)/i.test(href)) {
          continue;
        }

        const resolved = new URL(href, page.url());
        // Off-site, or on this host but outside the base path (another
        // project's site under the same github.io origin): not ours to check.
        if (!resolved.href.startsWith(configuredRoot) && !resolved.href.startsWith(landedRoot)) {
          continue;
        }

        // Fragments do not affect HTTP retrieval, so the link is checked without one.
        resolved.hash = '';
        links.add(resolved.href);
      }

      // The default 30 s covers a page with a handful of links. One with
      // hundreds needs time in proportion, or the timeout is reported as
      // a verdict on the site.
      const batches = Math.ceil(links.size / CONCURRENCY);
      test.setTimeout(PAGE_BUDGET_MS + batches * LINK_TIMEOUT_MS);

      const queue = [...links];
      const brokenLinks: string[] = [];
      for (let start = 0; start < queue.length; start += CONCURRENCY) {
        const batch = queue.slice(start, start + CONCURRENCY);
        const problems = await Promise.all(batch.map((link) => check(request, link)));
        problems.forEach((problem, index) => {
          if (problem) {
            const url = new URL(batch[index]);
            brokenLinks.push(`${url.pathname}${url.search} ${problem} (linked from ${path})`);
          }
        });
      }

      expect(brokenLinks, brokenLinks.join('\n')).toEqual([]);
    });
  }
});
