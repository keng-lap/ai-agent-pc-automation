import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/session', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ enabled: false, authenticated: false, authenticator_enrolled: false }),
  }));
  await page.route('**/api/settings/gemini', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ configured: false, model: 'test-model' }),
  }));
  await page.route('**/api/software/uninstall/**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic responsive UI test: unavailable' }),
  }));
});

async function openMobileNavigation(page: import('@playwright/test').Page, width: number) {
  if (width <= 820) await page.locator('.mobile-nav-toggle').click();
}

async function expectOperationalScrollPane(page: import('@playwright/test').Page, width: number) {
  const metrics = await page.locator('.content-stage').evaluate((element) => {
    const style = getComputedStyle(element);
    const column = element.closest('.main-column') as HTMLElement | null;
    return {
      overflowY: style.overflowY,
      clientHeight: element.clientHeight,
      scrollHeight: element.scrollHeight,
      columnHeight: column?.getBoundingClientRect().height ?? 0,
      viewportHeight: document.documentElement.clientHeight,
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: document.documentElement.clientWidth,
    };
  });
  expect(metrics.overflowY).toBe('auto');
  expect(metrics.columnHeight).toBeLessThanOrEqual(metrics.viewportHeight + 1);
  expect(metrics.documentWidth).toBeLessThanOrEqual(width);
  expect(metrics.viewportWidth).toBe(width);
}

for (const viewport of [
  { width: 1920, height: 1080 },
  { width: 1440, height: 900 },
  { width: 1024, height: 768 },
  { width: 820, height: 900 },
  { width: 390, height: 844 },
]) {
  test(`Job Monitor and Settings use a bounded vertical content pane at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.goto('/');
    await openMobileNavigation(page, viewport.width);
    await page.getByRole('button', { name: 'ติดตามงาน' }).click();
    await expect(page.getByRole('heading', { name: 'ติดตามการทำงาน' })).toBeVisible();
    await expectOperationalScrollPane(page, viewport.width);

    await openMobileNavigation(page, viewport.width);
    await page.getByRole('link', { name: 'ตั้งค่า Gemini' }).click();
    await expect(page.locator('#settings-center')).toBeVisible();
    await expectOperationalScrollPane(page, viewport.width);
    if (viewport.width === 1920) {
      const settingsBounds = await page.locator('#settings-center').boundingBox();
      expect(settingsBounds).not.toBeNull();
      expect(settingsBounds!.width).toBeGreaterThanOrEqual(1280);
      expect(settingsBounds!.width).toBeLessThanOrEqual(1360);
      const contentCenter = await page.locator('.content-stage').evaluate((element) => {
        const bounds = element.getBoundingClientRect();
        // clientWidth excludes the reserved stable scrollbar gutter, which is
        // not part of the visible content area used to center the Settings panel.
        return bounds.left + element.clientLeft + element.clientWidth / 2;
      });
      expect(Math.abs((settingsBounds!.x + settingsBounds!.width / 2) - contentCenter)).toBeLessThanOrEqual(2);
      const columns = await page.locator('.settings-center-grid').evaluate((element) =>
        getComputedStyle(element).gridTemplateColumns.split(' ').filter(Boolean).length,
      );
      expect(columns).toBe(2);
    }

    await page.screenshot({
      path: `test-results/ui-review/issue-244-settings-${viewport.width}.png`,
      fullPage: true,
      animations: 'disabled',
    });
  });
}

for (const viewport of [
  { width: 1440, height: 900, expectedColumns: 2 },
  { width: 1024, height: 768, expectedColumns: 2 },
  { width: 820, height: 900, expectedColumns: 1 },
  { width: 390, height: 844, expectedColumns: 1 },
]) {
  test(`Uninstall workspace uses available width without horizontal overflow at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto('/');
    await openMobileNavigation(page, viewport.width);
    await page.getByRole('button', { name: 'ถอนโปรแกรม' }).click();
    await expect(page.getByRole('heading', { name: 'ถอนการติดตั้งโปรแกรม' })).toBeVisible();

    const metrics = await page.locator('app-software-uninstall .uninstall-layout').evaluate((element) => ({
      columns: getComputedStyle(element).gridTemplateColumns.split(' ').filter(Boolean).length,
      width: element.getBoundingClientRect().width,
      scrollWidth: element.scrollWidth,
      pageWidth: document.documentElement.scrollWidth,
      viewportWidth: document.documentElement.clientWidth,
    }));
    expect(metrics.columns).toBe(viewport.expectedColumns);
    expect(metrics.width).toBeGreaterThan(0);
    expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.width + 1);
    expect(metrics.pageWidth).toBeLessThanOrEqual(metrics.viewportWidth);
    await page.screenshot({
      path: `test-results/ui-review/issue-244-uninstall-${viewport.width}.png`,
      fullPage: true,
      animations: 'disabled',
    });
  });
}

test('collapsed desktop navigation places the hamburger control at the top-left corner', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/');
  await page.locator('.rail-collapse-toggle').click();
  const toggle = page.locator('.sidebar-expand-toggle');
  await expect(toggle).toBeVisible();
  const bounds = await toggle.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeLessThanOrEqual(12);
  expect(bounds!.y).toBeLessThanOrEqual(12);
});

test('Profile popover stays anchored beside its trigger on desktop and inside the mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  const profile = page.locator('.rail-profile-menu');
  const trigger = profile.locator('summary');
  await trigger.click();
  const panel = profile.locator('.topbar-profile-panel');
  await expect(panel).toBeVisible();
  const desktop = await Promise.all([trigger.boundingBox(), panel.boundingBox()]);
  expect(desktop[0]).not.toBeNull();
  expect(desktop[1]).not.toBeNull();
  expect(Math.abs(desktop[1]!.x - desktop[0]!.x)).toBeLessThanOrEqual(2);
  expect(desktop[1]!.y + desktop[1]!.height).toBeLessThanOrEqual(desktop[0]!.y + 1);
  expect(desktop[1]!.x + desktop[1]!.width).toBeLessThanOrEqual(1440);
  expect(Math.abs(desktop[1]!.width - desktop[0]!.width)).toBeLessThanOrEqual(2);
  const desktopContent = await panel.evaluate((element) => ({
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
  }));
  expect(desktopContent.scrollWidth).toBeLessThanOrEqual(desktopContent.clientWidth + 1);

  await page.keyboard.press('Escape');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload();
  await page.locator('.mobile-nav-toggle').click();
  await page.locator('.rail-profile-menu summary').click();
  await expect(page.locator('.rail-profile-menu .topbar-profile-panel')).toBeVisible();
  const mobileBounds = await page.locator('.rail-profile-menu .topbar-profile-panel').boundingBox();
  expect(mobileBounds).not.toBeNull();
  expect(mobileBounds!.x).toBeGreaterThanOrEqual(0);
  expect(mobileBounds!.y).toBeGreaterThanOrEqual(0);
  expect(mobileBounds!.x + mobileBounds!.width).toBeLessThanOrEqual(390);
  expect(mobileBounds!.y + mobileBounds!.height).toBeLessThanOrEqual(844);
  const mobileTriggerBounds = await page.locator('.rail-profile-menu summary').boundingBox();
  expect(mobileTriggerBounds).not.toBeNull();
  expect(Math.abs(mobileBounds!.width - mobileTriggerBounds!.width)).toBeLessThanOrEqual(2);
  const mobileContent = await page.locator('.rail-profile-menu .topbar-profile-panel').evaluate((element) => ({
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
  }));
  expect(mobileContent.scrollWidth).toBeLessThanOrEqual(mobileContent.clientWidth + 1);
});
