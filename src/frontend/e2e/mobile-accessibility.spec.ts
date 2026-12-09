import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/session', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      enabled: false,
      authenticated: false,
      authenticator_enrolled: false,
    }),
  }));
  await page.route('**/api/settings/gemini', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ configured: false, model: 'test-model' }),
  }));
});


const mobileViewports = [
  { name: 'small-320x568', width: 320, height: 568 },
  { name: 'iphone-se-375x667', width: 375, height: 667 },
  { name: 'iphone-390x844', width: 390, height: 844 },
  { name: 'large-mobile-430x932', width: 430, height: 932 },
] as const;

for (const viewport of mobileViewports) {
  test(`mobile layout is usable without horizontal overflow at ${viewport.width}x${viewport.height}`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/');

    await expect(page.getByRole('heading', { name: /คุยกับ Agent|Chat with your Agent/ })).toBeVisible();
    await expect(page.getByRole('textbox', { name: 'ข้อความของคุณ' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'ส่งข้อความ' })).toBeVisible();

    const dimensions = await page.evaluate(() => ({
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: document.documentElement.clientWidth,
      bodyWidth: document.body.scrollWidth,
    }));

    expect(dimensions.documentWidth, 'document must not overflow horizontally').toBeLessThanOrEqual(dimensions.viewportWidth);
    expect(dimensions.bodyWidth, 'body must not overflow horizontally').toBeLessThanOrEqual(dimensions.viewportWidth);
  });
}

test('mobile controls expose accessible names and keyboard focus', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.locator('.mobile-nav-toggle').click();
  await page.locator('a[href="#provider-settings"]').click();

  await expect(page.getByRole('group', { name: 'เลือกภาษา' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'ไทย', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: 'EN', exact: true })).toHaveAttribute('aria-pressed', 'false');
  await page.locator('.mobile-nav-toggle').click();
  await page.locator('a[href="#workspace"]').click();
  await expect(page.getByRole('log', { name: 'ข้อความสนทนา' })).toBeVisible();

  const messageBox = page.getByRole('textbox', { name: 'ข้อความของคุณ' });
  await messageBox.fill('ทดสอบการเข้าถึงด้วยแป้นพิมพ์');
  await messageBox.focus();
  await expect(messageBox).toBeFocused();

  const sendButton = page.getByRole('button', { name: 'ส่งข้อความ' });
  await expect(sendButton).toBeEnabled();
  await sendButton.focus();
  await expect(sendButton).toBeFocused();
});

test('mobile dashboard keeps the primary navigation available', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto('/');
  await expect(page.locator('.mobile-nav-toggle')).toBeVisible();
  await page.locator('.mobile-nav-toggle').click();

  await expect(page.getByRole('navigation', { name: 'นำทาง' })).toBeVisible();
  await expect(page.getByRole('link', { name: /สนทนากับ Agent/ })).toBeVisible();
  await expect(page.getByRole('link', { name: /ตั้งค่า Gemini/ })).toBeVisible();
});


function parseRgb(color: string): [number, number, number] {
  const match = color.match(/[\\d.]+/g);
  if (!match || match.length < 3) throw new Error(`Unsupported computed color: ${color}`);
  return [Number(match[0]), Number(match[1]), Number(match[2])];
}

function relativeLuminance([red, green, blue]: [number, number, number]): number {
  const linear = [red, green, blue].map((channel) => {
    const value = channel / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function contrastRatio(foreground: string, background: string): number {
  const first = relativeLuminance(parseRgb(foreground));
  const second = relativeLuminance(parseRgb(background));
  const [lighter, darker] = first >= second ? [first, second] : [second, first];
  return (lighter + 0.05) / (darker + 0.05);
}

for (const theme of ['light', 'dark'] as const) {
  test(`${theme} theme semantic text, status, and focus colors meet WCAG AA contrast`, async ({ page }) => {
    await page.addInitScript((preference) => {
      localStorage.setItem('ai-agent-pc-automation.theme', preference);
    }, theme);
    await page.goto('/');
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);

    const colors = await page.evaluate(() => {
      const probe = document.createElement('span');
      document.body.append(probe);
      const resolve = (property: 'color' | 'backgroundColor', token: string) => {
        probe.style.color = 'initial';
        probe.style.backgroundColor = 'transparent';
        probe.style[property] = `var(${token})`;
        return getComputedStyle(probe)[property];
      };
      const pairs = [
        ['primary text', '--text-primary', '--bg-surface'],
        ['secondary text', '--text-secondary', '--bg-surface'],
        ['success status', '--status-success', '--bg-status-success'],
        ['warning status', '--status-warning', '--bg-status-warning'],
        ['info status', '--status-info', '--bg-status-info'],
        ['error status', '--status-error', '--bg-status-error'],
        ['focus indicator', '--focus-ring', '--bg-app'],
      ] as const;
      const result = pairs.map(([name, foreground, background]) => ({
        name,
        foreground: resolve('color', foreground),
        background: resolve('backgroundColor', background),
      }));
      probe.remove();
      return result;
    });

    for (const pair of colors) {
      expect(
        contrastRatio(pair.foreground, pair.background),
        `${theme} ${pair.name} contrast: ${pair.foreground} on ${pair.background}`,
      ).toBeGreaterThanOrEqual(4.5);
    }
  });
}

test('reduced-motion preference disables smooth document scrolling', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/');
  await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).scrollBehavior)).toBe('auto');
});

test('Thai text remains usable at narrow and 200-percent-zoom-equivalent widths', async ({ page }) => {
  for (const width of [640, 320]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto('/');
    const messageBox = page.getByRole('textbox', { name: 'ข้อความของคุณ' });
    await messageBox.fill('ทดสอบการแสดงผลภาษาไทยเมื่อมีข้อความยาวต่อเนื่องโดยไม่มีช่องว่างและต้องไม่ทำให้หน้าจอเลื่อนในแนวนอน'.repeat(4));
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      document: document.documentElement.scrollWidth,
      body: document.body.scrollWidth,
    }));
    expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport);
    expect(dimensions.body).toBeLessThanOrEqual(dimensions.viewport);
    await expect(messageBox).toBeVisible();
    await expect(messageBox).toHaveCSS('font-family', /Noto Sans Thai/);
  }
});
