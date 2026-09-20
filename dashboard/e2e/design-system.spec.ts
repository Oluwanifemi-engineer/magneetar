import { test, expect, type Page } from '@playwright/test';
import { ICON_SIZES } from '../src/lib/tokens';

/**
 * Rendered design-system invariants.
 *
 * `legibility.test.ts` scans source, which cannot see two things:
 *   1. an icon sized by a utility class (`className="w-2.5 h-2.5"` → 10px) rather
 *      than by the `size` prop, because nothing links the class to the svg; and
 *   2. anything a runtime style or a third-party component decides.
 *
 * This spec measures what the browser actually laid out, so it catches both. It
 * is the check that found the hand-redrawn lucide icons: a source grep missed
 * them because their only signature is lucide's own viewBox on a hand-written
 * `<svg>`.
 *
 * Icon vs illustration is decided by viewBox, not by guesswork: lucide draws
 * every icon in a 24x24 viewBox, so a 24x24 svg is an icon and must be on the
 * scale. Illustrations (the hero gauge, the dashboard bar chart) use their own
 * viewBoxes and are exempt.
 */

const SCALE: number[] = ICON_SIZES.map(Number);
const ICON_VIEWBOX = '0 0 24 24';
const TEXT_FLOOR_PX = 11;

/** Public pages, no session required. */
const PUBLIC_ROUTES = [
  '/',
  '/login',
  '/signup',
  '/forgot-password',
  '/download',
  '/privacy',
  '/terms',
  '/verify-email',
];

type SvgInfo = { viewBox: string; w: number; h: number; cls: string };
type TinyText = { px: number; text: string; cls: string };

async function renderedSvgs(page: Page): Promise<SvgInfo[]> {
  return page.evaluate(() =>
    [...document.querySelectorAll('svg')].map((s) => {
      const r = s.getBoundingClientRect();
      return {
        viewBox: (s.getAttribute('viewBox') || '').trim(),
        w: Math.round(r.width),
        h: Math.round(r.height),
        cls: (s.getAttribute('class') || '').slice(0, 60),
      };
    }),
  );
}

async function tinyText(page: Page): Promise<TinyText[]> {
  return page.evaluate((floor) => {
    const out: TinyText[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const text = (node.textContent || '').trim();
      if (!text) continue;
      const el = node.parentElement;
      if (!el) continue;
      // SVG text is in viewBox units, which scale with their graphic — the
      // gauge's 7px label is not a 7px screen font.
      if (el.closest('svg')) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width < 1 || rect.height < 1) continue;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0)
        continue;
      if (el.closest('[aria-hidden="true"]')) continue;
      const px = parseFloat(cs.fontSize);
      if (px < floor) {
        out.push({
          px,
          text: text.slice(0, 40),
          cls: (el.getAttribute('class') || '').slice(0, 50),
        });
      }
    }
    return out;
  }, TEXT_FLOOR_PX);
}

async function assertDesignSystem(page: Page, route: string) {
  const svgs = await renderedSvgs(page);
  const icons = svgs.filter((s) => s.viewBox === ICON_VIEWBOX && s.w > 0 && s.h > 0);
  const offScale = icons.filter((s) => !SCALE.includes(s.w) || s.w !== s.h);

  expect(
    offScale,
    `${offScale.length} off-scale icon(s) on ${route} — allowed: ${SCALE.join(', ')}px\n` +
      offScale.map((s) => `  ${s.w}x${s.h}  class="${s.cls}"`).join('\n'),
  ).toEqual([]);

  const tiny = await tinyText(page);
  expect(
    tiny,
    `${tiny.length} element(s) below the ${TEXT_FLOOR_PX}px text floor on ${route}\n` +
      tiny.map((t) => `  ${t.px}px "${t.text}" class="${t.cls}"`).join('\n'),
  ).toEqual([]);
}

test.describe('Design system (rendered)', () => {
  for (const route of PUBLIC_ROUTES) {
    test(`${route} renders on-scale icons and readable text`, async ({ page }) => {
      await page.goto(route, { waitUntil: 'domcontentloaded' });
      // Let fonts and any entrance animation settle before measuring.
      await page.waitForTimeout(1200);
      await assertDesignSystem(page, route);
    });
  }

  /**
   * The authenticated dashboard. Skipped — visibly, in the report — unless a
   * session is available, because a guard that silently passes when it cannot
   * run is worse than no guard.
   *
   * Two ways in, so this is runnable against a local stack as well as production:
   *   TEST_DASHBOARD_TOKEN + TEST_API_URL  → inject a session (no account needed)
   *   TEST_USER_EMAIL + TEST_USER_PASSWORD → log in through the form
   */
  test('dashboard renders on-scale icons and readable text', async ({ page }) => {
    const token = process.env.TEST_DASHBOARD_TOKEN;
    const email = process.env.TEST_USER_EMAIL;
    const password = process.env.TEST_USER_PASSWORD;
    test.skip(
      !token && !(email && password),
      'no session configured (set TEST_DASHBOARD_TOKEN, or TEST_USER_EMAIL + TEST_USER_PASSWORD)',
    );

    if (token) {
      const apiUrl = process.env.TEST_API_URL || 'https://api.magneetar.me';
      await page.addInitScript(
        ({ t, url }) => {
          sessionStorage.setItem('mt_api_key', t);
          sessionStorage.setItem('mt_server_url', url);
          localStorage.setItem(
            'magneetar-storage',
            JSON.stringify({
              state: { serverUrl: url, apiKey: t, isAuthenticated: true, sidebarOpen: true },
              version: 0,
            }),
          );
        },
        { t: token, url: apiUrl },
      );
      await page.goto('/dashboard', { waitUntil: 'domcontentloaded' });
      await expect(page).not.toHaveURL(/login/, { timeout: 20000 });
    } else {
      await page.goto('/login', { waitUntil: 'domcontentloaded' });
      await page.fill('input[type="email"], input[name="email"]', email!);
      await page.fill('input[type="password"], input[name="password"]', password!);
      await page.click('button[type="submit"]');
      await expect(page).toHaveURL(/dashboard/, { timeout: 20000 });
    }

    // Dismiss the APK-install / onboarding overlay so it does not hide the shell.
    for (const label of ['Not now', 'Skip', 'Got it', 'Continue', 'Maybe later', 'Dismiss']) {
      const btn = page.getByRole('button', { name: label, exact: false }).first();
      if (await btn.count().catch(() => 0)) {
        await btn.click({ timeout: 1500 }).catch(() => {});
        await page.waitForTimeout(300);
      }
    }
    await page.waitForTimeout(1500);

    await assertDesignSystem(page, '/dashboard');
  });
});
