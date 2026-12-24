import { test, expect } from '@playwright/test';

/**
 * Portable smoke tests for any web app.
 *
 * Checks each page returns 200, that its own stylesheets, scripts, images,
 * fonts and media load, that it logs no errors, and that it responds within
 * an acceptable time. It makes no site-specific assertions (title,
 * selectors) because the accessibility audit covers content; this just
 * proves the pages are reachable and don't crash.
 *
 * Configuration:
 *   SMOKE_TEST_URL  base URL to hit (required when running outside a repo
 *                     with its own webServer config)
 *   SMOKE_PAGES     comma-separated list of paths to check, default '/'
 *                     e.g. '/,/about,/pricing'
 *   SMOKE_TIMEOUT   per-request timeout in ms, default 5000
 *   SMOKE_PRIVACY_URL  path of the privacy statement (the CLI derives it from
 *                     `privacy.page` / `privacy.url` in .slopstopper.yml);
 *                     when set, every page must link to it. Unset = no check.
 *   SMOKE_CONSOLE_ERRORS  '0' stops a console.error from the site's own
 *                     pages and scripts failing the test (the CLI fills it
 *                     from `smoke.console_errors` in .slopstopper.yml).
 *                     An uncaught exception always fails.
 *
 * Usage:
 *   SMOKE_TEST_URL=https://your-site task ss:reliability:smoke
 *   SMOKE_TEST_URL=https://your-site SMOKE_PAGES='/,/login' task ss:reliability:smoke
 */

const targetUrl = process.env.SMOKE_TEST_URL || process.env.BASE_URL || 'http://localhost:8080';

/**
 * A configured page path, resolved under the base URL. Paths are relative to
 * the base even with a leading `/`, so `/about` under
 * `https://org.github.io/project/` is `/project/about`, never the host root.
 */
function pageUrl(path: string): string {
  const base = targetUrl.endsWith('/') ? targetUrl : `${targetUrl}/`;
  return new URL(path.replace(/^\/+/, ''), base).href;
}

const pagesToCheck = (process.env.SMOKE_PAGES ?? '/')
  .split(',')
  .map((s) => s.trim())
  .filter(Boolean);

const maxLoadMs = parseInt(process.env.SMOKE_TIMEOUT || '5000', 10);

// `/privacy/`, `/privacy`, `/privacy.html` and `/privacy/index.html` are the
// same page (clean-URL hosts serve one as the other); so is `/privacy.html`
// under a subpath base (`/project/privacy.html` on GitHub Pages).
function privacyKey(url: string): string {
  return new URL(url, targetUrl).pathname
    .replace(/\/index\.html?$/, '')
    .replace(/\.html?$/, '')
    .replace(/\/+$/, '');
}
const privacyRaw = (process.env.SMOKE_PRIVACY_URL ?? '').trim();
const privacyPath = privacyRaw ? privacyKey(privacyRaw) : '';
function linksToPrivacy(hrefs: string[]): boolean {
  return hrefs.some((href) => {
    try {
      const pathname = privacyKey(href);
      return pathname === privacyPath || pathname.endsWith(privacyPath);
    } catch {
      return false;
    }
  });
}

const failOnConsoleErrors = !['0', 'false', 'no', 'off'].includes(
  (process.env.SMOKE_CONSOLE_ERRORS ?? '').trim().toLowerCase(),
);

// What a page is built from. A fetch or XHR that answers 4xx is left out:
// an app asking "who am I?" and being told 401 is working as designed.
const ASSET_TYPES = new Set(['stylesheet', 'script', 'image', 'font', 'media']);

function sameOrigin(url: string, origin: string): boolean {
  try {
    return new URL(url).origin === origin;
  } catch {
    return false;
  }
}

test.describe('Smoke Tests', () => {
  test.use({ baseURL: targetUrl });

  for (const path of pagesToCheck) {
    test(`${path} returns 200 and loads cleanly`, async ({ page }) => {
      const errors: Error[] = [];
      page.on('pageerror', (e) => errors.push(e));

      // Collected for every origin, then narrowed to the page's own once the
      // navigation has settled on one (a base URL can redirect to another).
      const assets: { url: string; problem: string }[] = [];
      page.on('response', (r) => {
        if (r.status() >= 400 && ASSET_TYPES.has(r.request().resourceType())) {
          assets.push({ url: r.url(), problem: `returned ${r.status()}` });
        }
      });
      page.on('requestfailed', (r) => {
        const reason = r.failure()?.errorText ?? 'failed';
        // The browser cancels requests of its own accord (a navigation away,
        // a media element that has buffered enough); that is not a failure.
        if (ASSET_TYPES.has(r.resourceType()) && !reason.includes('ERR_ABORTED')) {
          assets.push({ url: r.url(), problem: reason });
        }
      });
      const consoleErrors: { source: string; text: string }[] = [];
      page.on('console', (m) => {
        // Chromium logs every failed request as a console error; the asset
        // list above already holds the ones that matter.
        if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) {
          consoleErrors.push({ source: m.location().url, text: m.text() });
        }
      });

      const startTime = Date.now();
      const response = await page.goto(pageUrl(path));
      const loadTime = Date.now() - startTime;

      expect(response, `${path}: navigation returned no response`).not.toBeNull();
      expect(response!.status(), `${path} should return 200`).toBe(200);

      await page.waitForLoadState('networkidle');

      expect(errors, `${path}: page emitted JS errors: ${errors.map((e) => e.message).join('; ')}`)
        .toHaveLength(0);

      const origin = new URL(page.url()).origin;
      const brokenAssets = assets
        .filter((a) => sameOrigin(a.url, origin))
        .map((a) => `${new URL(a.url).pathname} ${a.problem}`);
      expect(brokenAssets, `${path}: the page's own assets did not load: ${brokenAssets.join('; ')}`)
        .toHaveLength(0);

      if (failOnConsoleErrors) {
        // A third-party script's complaints are not this site's to fix; an
        // inline script reports the page itself as its source.
        const logged = consoleErrors
          .filter((e) => !e.source || sameOrigin(e.source, origin))
          .map((e) => e.text);
        expect(
          logged,
          `${path}: the page logged console errors: ${logged.join('; ')}. Set smoke.console_errors: false in .slopstopper.yml to allow them.`,
        ).toHaveLength(0);
      }

      expect(loadTime, `${path}: load took ${loadTime}ms (limit ${maxLoadMs}ms)`)
        .toBeLessThan(maxLoadMs);

      if (privacyPath) {
        const hrefs = await page.locator('a[href]').evaluateAll((anchors) =>
          anchors.map((a) => (a as HTMLAnchorElement).getAttribute('href') ?? ''),
        );
        expect(
          linksToPrivacy(hrefs),
          `${path}: no link to the privacy statement (${privacyPath}). Every page's footer should link it; set privacy.require_link: false in .slopstopper.yml to drop this.`,
        ).toBe(true);
      }
    });
  }

  test('homepage has at least one stylesheet linked', async ({ page }) => {
    await page.goto(pageUrl(pagesToCheck[0]));
    const stylesheets = await page.locator('link[rel="stylesheet"]').count();
    expect(stylesheets, 'expected at least one <link rel="stylesheet"> on the homepage')
      .toBeGreaterThan(0);
  });

  // Opt-in via SMOKE_OG_IMAGE_PATH (default: /og-image.png for backward compat).
  // Set to empty string in your .slopstopper.yml under smoke.og_image_path to
  // disable it if you ship per-post share images instead of one
  // site-wide image.
  const ogImagePath = process.env.SMOKE_OG_IMAGE_PATH ?? '/og-image.png';
  if (ogImagePath) {
    test(`og image (${ogImagePath}) is publicly shareable`, async ({ request }) => {
      const response = await request.get(pageUrl(ogImagePath));
      expect(response.status(), `expected ${ogImagePath} to return 200`).toBe(200);
      expect(response.headers()['content-type']).toContain('image/png');
      expect(response.headers()['cross-origin-resource-policy']).toBe('cross-origin');
    });
  }
});
