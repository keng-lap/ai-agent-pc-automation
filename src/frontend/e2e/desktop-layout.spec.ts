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


const desktopViewports = [
  { name: 'desktop-1920x1080', width: 1920, height: 1080 },
  { name: 'desktop-1366x768', width: 1366, height: 768 },
  { name: 'desktop-1280x720', width: 1280, height: 720 },
] as const;

for (const viewport of desktopViewports) {
  test(`loads the local app without horizontal overflow at ${viewport.width}x${viewport.height}`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/');

    await expect(page.locator('h1')).toContainText('AI Agent PC Automation');
    await expect(page.getByRole('heading', { name: /คุยกับ Agent|Chat with your Agent/ })).toBeVisible();

    const dimensions = await page.evaluate(() => ({
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: document.documentElement.clientWidth,
      bodyWidth: document.body.scrollWidth,
    }));

    expect(dimensions.documentWidth, 'document must not overflow horizontally').toBeLessThanOrEqual(dimensions.viewportWidth);
    expect(dimensions.bodyWidth, 'body must not overflow horizontally').toBeLessThanOrEqual(dimensions.viewportWidth);

    await page.screenshot({
      path: `test-results/${viewport.name}.png`,
      fullPage: true,
    });
  });
}

test('language switch in Settings Center is usable without invoking computer actions', async ({ page }) => {
  await page.goto('/');
  await page.locator('.rail-nav a[href="#provider-settings"]').click();

  const englishButton = page.getByRole('button', { name: 'EN', exact: true });
  await englishButton.click();

  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
  await expect(englishButton).toHaveAttribute('aria-pressed', 'true');
  await page.locator('a[href="#workspace"]').click();
  await expect(page.getByRole('heading', { name: 'Chat with your Agent' })).toBeVisible();
});

test('dashboard navigation opens Workspace and Gemini Settings as separate views', async ({ page }) => {
  await page.goto('/');

  await expect(page.getByRole('complementary', { name: 'เมนูหลัก' })).toBeVisible();
  const workspaceLink = page.getByRole('link', { name: /สนทนากับ Agent/ });
  const settingsLink = page.getByRole('link', { name: /ตั้งค่า Gemini/ });
  await expect(settingsLink).toHaveAttribute('title', 'การตั้งค่า');
  await expect(workspaceLink).toHaveAttribute('href', '#workspace');
  await expect(settingsLink).toHaveAttribute('href', '#provider-settings');
  await expect(page.locator('#workspace')).toBeVisible();
  await expect(page.locator('#provider-settings')).toHaveCount(0);

  await settingsLink.click();
  await expect(page.locator('#provider-settings')).toBeVisible();
  await expect(page.locator('#workspace')).toHaveCount(0);

  await workspaceLink.click();
  await expect(page.locator('#workspace')).toBeVisible();
  await expect(page.locator('#provider-settings')).toHaveCount(0);
});


const visualThemes = ['light', 'dark'] as const;
const visualDesktopViewports = [
  { name: '1280x720', width: 1280, height: 720 },
  { name: '1440x900', width: 1440, height: 900 },
  { name: '1920x1080', width: 1920, height: 1080 },
] as const;

function contrastRatio(foreground: string, background: string): number {
  const luminance = (color: string) => {
    const channels = color.match(/[0-9a-f]{2}/gi);
    if (!channels || channels.length < 3) throw new Error(`Unable to parse color: ${color}`);
    const values = channels.slice(0, 3).map((channel) => Number.parseInt(channel, 16) / 255);
    const linear = values.map((value) => value <= 0.04045
      ? value / 12.92
      : ((value + 0.055) / 1.055) ** 2.4);
    return linear.reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
  };
  const [light, dark] = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
  return (light + 0.05) / (dark + 0.05);
}

for (const theme of visualThemes) {
  test(`desktop ${theme} theme uses balanced semantic surfaces and AA text contrast`, async ({ page }) => {
    await page.addInitScript((preference) => {
      localStorage.setItem('ai-agent-pc-automation.theme', preference);
    }, theme);

    for (const viewport of visualDesktopViewports) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await page.goto('/');
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
      await expect(page.getByRole('heading', { name: /คุยกับ Agent|Chat with your Agent/ })).toBeVisible();

      const palette = await page.evaluate(() => {
        const styles = getComputedStyle(document.documentElement);
        return {
          app: styles.getPropertyValue('--bg-app').trim(),
          surface: styles.getPropertyValue('--bg-surface').trim(),
          elevated: styles.getPropertyValue('--bg-surface-elevated').trim(),
          primary: styles.getPropertyValue('--text-primary').trim(),
          secondary: styles.getPropertyValue('--text-secondary').trim(),
        };
      });

      expect(palette.app).not.toBe('');
      expect(palette.surface).not.toBe('');
      expect(palette.elevated).not.toBe('');
      expect(palette.primary).not.toBe('');
      expect(palette.secondary).not.toBe('');
      expect(contrastRatio(palette.primary, palette.app)).toBeGreaterThanOrEqual(7);
      expect(contrastRatio(palette.primary, palette.surface)).toBeGreaterThanOrEqual(7);
      expect(contrastRatio(palette.secondary, palette.app)).toBeGreaterThanOrEqual(4.5);
      expect(contrastRatio(palette.secondary, palette.surface)).toBeGreaterThanOrEqual(4.5);

      const dimensions = await page.evaluate(() => ({
        viewport: document.documentElement.clientWidth,
        content: document.documentElement.scrollWidth,
      }));
      expect(dimensions.content, `horizontal overflow at ${viewport.width}px in ${theme} theme`)
        .toBeLessThanOrEqual(dimensions.viewport);

      await page.screenshot({
        path: `test-results/ui-review/desktop-${theme}-${viewport.name}.png`,
        fullPage: true,
        animations: 'disabled',
      });
    }
  });
}


test('workspace shell adapts at medium and compact widths without clipping the conversation', async ({ page }) => {
  for (const viewport of [
    { width: 1121, height: 800, railWidth: 224 },
    { width: 1024, height: 768, railWidth: 204 },
    { width: 820, height: 900, railWidth: null },
    { width: 390, height: 844, railWidth: null },
  ]) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/');
    const layout = await page.evaluate(() => {
      const rail = document.querySelector<HTMLElement>('.side-rail');
      const main = document.querySelector<HTMLElement>('.main-column');
      const workspace = document.querySelector<HTMLElement>('.workspace-grid');
      workspace?.classList.remove('workspace-grid--focused');
      const controlPanel = document.createElement('aside');
      controlPanel.className = 'settings-stack';
      workspace?.prepend(controlPanel);
      return {
        workspaceColumns: workspace ? getComputedStyle(workspace).gridTemplateColumns.split(' ').filter(Boolean).length : 0,
        conversationWidth: workspace?.querySelector<HTMLElement>('.workspace-card')?.getBoundingClientRect().width ?? 0,
        controlWidth: workspace?.querySelector<HTMLElement>('.settings-stack')?.getBoundingClientRect().width ?? 0,
        railWidth: rail?.getBoundingClientRect().width ?? null,
        mainWidth: main?.getBoundingClientRect().width ?? 0,
        workspaceWidth: workspace?.getBoundingClientRect().width ?? 0,
        documentWidth: document.documentElement.scrollWidth,
        viewportWidth: document.documentElement.clientWidth,
      };
    });
    expect(layout.documentWidth).toBeLessThanOrEqual(layout.viewportWidth);
    expect(layout.mainWidth).toBeGreaterThan(0);
    expect(layout.workspaceWidth).toBeGreaterThan(0);
    expect(layout.workspaceColumns).toBe(viewport.width > 820 ? 2 : 1);
    if (viewport.width > 820) expect(layout.conversationWidth).toBeGreaterThan(layout.controlWidth);
    if (viewport.railWidth !== null) {
      expect(layout.railWidth).toBe(viewport.railWidth);
    }
  }
});


test('authenticated workspace controls and Gemini settings render at supported widths', async ({ page }) => {
  await page.route('**/api/auth/session', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      enabled: true,
      authenticated: true,
      authenticator_enrolled: true,
      authenticator_storage_available: true,
    }),
  }));
  await page.route('**/api/diagnostics', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ enabled: false, storage_available: true }),
  }));
  await page.route('**/api/diagnostics/publish/status', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ status: 'idle' }),
  }));
  await page.route('**/api/software/install/bundles/settings', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ enabled: false, available: true }),
  }));
  await page.route('**/api/settings/gemini', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ configured: false, model: 'gemini-3.1-flash-lite', models: ['gemini-3.1-flash-lite'] }),
  }));

  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 1024, height: 768 },
    { width: 820, height: 900 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/');
    if (viewport.width <= 820) await page.locator('.mobile-nav-toggle').click();
    await page.locator('.rail-nav a[href="#provider-settings"]').click();
    await expect(page.locator('#settings-center')).toBeVisible();
    await expect(page.locator('app-bundle-execution-settings .execution-settings')).toBeVisible();
    const columns = await page.locator('.settings-center-grid').evaluate((element) =>
      getComputedStyle(element).gridTemplateColumns.split(' ').filter(Boolean).length);
    expect(columns).toBe(viewport.width > 820 ? 2 : 1);
    await expect(page.getByRole('switch', { name: 'เปิดหรือปิดการติดตั้งจริงของ Bundle' })).toBeVisible();
    await page.screenshot({
      path: `test-results/ui-review/settings-center-controls-${viewport.width}.png`,
      fullPage: true,
      animations: 'disabled',
    });
  }

  await expect(page.locator('#provider-settings .settings-summary')).toBeVisible();
  await expect(page.getByText('ยังไม่ตั้งค่า')).toBeVisible();
  await expect(page.getByRole('button', { name: 'ตั้งค่า Gemini' })).toBeVisible();
  await expect(page.getByLabel('Gemini Model')).toHaveCount(0);
  await page.getByRole('button', { name: 'ตั้งค่า Gemini' }).click();
  await expect(page.getByLabel('Gemini Model')).toBeVisible();
  await expect(page.getByRole('button', { name: 'บันทึก Model และ Key' })).toBeVisible();
  await expect(page.locator('.settings-help')).not.toHaveAttribute('open', '');
  await page.screenshot({
    path: 'test-results/ui-review/gemini-settings-390.png',
    fullPage: true,
    animations: 'disabled',
  });
});
