import { test, expect } from '@playwright/test';

const targetUrl =
  process.env.BROKEN_LINKS_TEST_URL ||
  process.env.SMOKE_TEST_URL ||
  process.env.BASE_URL ||
  'http://localhost:8080';

const pagesToScan = (process.env.BROKEN_LINKS_PAGES ?? '/')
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

test.describe('Broken Link Checks', () => {
  test.use({ baseURL: targetUrl });

  test('internal links return successful responses', async ({ page, request }) => {
    const configuredRoot = pageUrl('/');
    const links = new Set<string>();
    const unreachablePages: string[] = [];

    for (const path of pagesToScan) {
      const response = await page.goto(pageUrl(path));
      // A page that does not answer has no links to collect, and an empty
      // list would read as "no broken links".
      if (!response || response.status() >= 400) {
        unreachablePages.push(`${path} returned ${response ? response.status() : 'no response'}`);
        continue;
      }
      // The base may redirect to another origin (http to https, apex to
      // www). The site is then wherever the browser landed, so links are
      // judged against that origin as well as the configured one.
      const landedRoot = configuredRoot.replace(new URL(configuredRoot).origin, new URL(page.url()).origin);

      const hrefs = await page.locator('a[href]').evaluateAll((anchors) =>
        anchors
          .map((a) => a.getAttribute('href'))
          .filter((href): href is string => Boolean(href)),
      );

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
    }

    expect(unreachablePages, `page(s) to scan did not load:\n${unreachablePages.join('\n')}`).toEqual([]);

    const brokenLinks: string[] = [];
    for (const link of links) {
      const response = await request.get(link);
      if (response.status() >= 400) {
        const url = new URL(link);
        brokenLinks.push(`${url.pathname}${url.search} returned ${response.status()}`);
      }
    }

    expect(brokenLinks, brokenLinks.join('\n')).toEqual([]);
  });
});
