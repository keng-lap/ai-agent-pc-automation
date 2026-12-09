import { expect, test, type Page } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

const outputDirectory = 'test-results/ui-review';
const diagnostics: {
  startedAt: string;
  viewports: Array<{ name: string; width: number; height: number }>;
  screens: Array<{ view: string; viewport: string; screenshot: string; url: string; heading: string | null; buttons: string[]; links: string[] }>;
  interactions: Array<{ view: string; viewport: string; control: string; result: 'PASS' | 'FAIL' | 'NOT TESTED'; before: string; after?: string; note?: string }>;
  browserErrors: Array<{ type: string; message: string; url?: string; status?: number }>;
  excluded: string[];
} = {
  startedAt: new Date().toISOString(),
  viewports: [
    { name: 'desktop-1920x1080', width: 1920, height: 1080 },
    { name: 'desktop-1440x900', width: 1440, height: 900 },
    { name: 'mobile-390x844', width: 390, height: 844 },
  ],
  screens: [],
  interactions: [],
  browserErrors: [],
  excluded: ['workflow-builder (Product Owner exclusion)', 'real install/uninstall/approval actions', 'logout and credential changes', 'external provider test/save actions'],
};

async function persistDiagnostics(): Promise<void> {
  await mkdir(outputDirectory, { recursive: true });
  await writeFile(`${outputDirectory}/visual-interaction-diagnostics.json`, JSON.stringify(diagnostics, null, 2), 'utf8');
}

async function checkpoint(label: string): Promise<void> {
  console.log(`[visual-diagnostics] ${label}`);
  await persistDiagnostics();
}

async function captureScreen(page: Page, view: string, viewport: string, state: string): Promise<string> {
  const filename = `${view}__${viewport}__${state}.png`;
  const path = `${outputDirectory}/${filename}`;
  await page.screenshot({ path, fullPage: true, animations: 'disabled' });
  const inventory = await page.evaluate(() => ({
    heading: document.querySelector('main h1, main h2, main h3')?.textContent?.trim() ?? null,
    buttons: Array.from(document.querySelectorAll('button')).filter((element) => {
      const button = element as HTMLButtonElement;
      return !!(button.offsetWidth || button.offsetHeight || button.getClientRects().length);
    }).map((element) => {
      const button = element as HTMLButtonElement;
      return (button.getAttribute('aria-label') || button.innerText || button.title || '').trim() || '[unnamed button]';
    }),
    links: Array.from(document.querySelectorAll('a')).filter((element) => {
      const link = element as HTMLAnchorElement;
      return !!(link.offsetWidth || link.offsetHeight || link.getClientRects().length);
    }).map((element) => (element.textContent || element.getAttribute('aria-label') || '').trim()).filter(Boolean),
  }));
  diagnostics.screens.push({
    view,
    viewport,
    screenshot: filename,
    url: page.url(),
    heading: inventory.heading,
    buttons: inventory.buttons,
    links: inventory.links,
  });
  await persistDiagnostics();
  console.log(`[visual-diagnostics] captured ${filename}`);
  return path;
}

test('captures and safely exercises every non-workflow application view', async ({ page }) => {
  // This is a multi-viewport evidence run with repeated full-page screenshots.
  // Keep it isolated from the default 30s E2E timeout to avoid false failures.
  test.setTimeout(180_000);
  const viewportResults = diagnostics.viewports;

  page.on('pageerror', (error) => diagnostics.browserErrors.push({ type: 'pageerror', message: error.message }));
  page.on('console', (message) => {
    if (message.type() === 'error') diagnostics.browserErrors.push({ type: 'console', message: message.text() });
  });
  page.on('requestfailed', (request) => diagnostics.browserErrors.push({
    type: 'requestfailed',
    message: request.failure()?.errorText ?? 'Request failed',
    url: request.url(),
  }));
  page.on('response', (response) => {
    if (response.status() >= 400) diagnostics.browserErrors.push({
      type: 'http',
      message: `HTTP ${response.status()}`,
      url: response.url(),
      status: response.status(),
    });
  });

  await page.route('**/api/auth/session', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ enabled: false, authenticated: false, authenticator_enrolled: false }),
  }));
  await page.route('**/api/settings/gemini', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ configured: false, model: 'gemini-3.1-flash-lite' }),
  }));
  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ checked_at: new Date().toISOString(), jobs: [] }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ checked_at: new Date().toISOString(), jobs: [] }),
  }));
  // Inventory is intentionally empty: the test must never select or remove a real application.
  await page.route('**/api/software/uninstall/inventory', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ candidates: [], checked_at: new Date().toISOString() }),
  }));

  await mkdir(outputDirectory, { recursive: true });

  try {
  for (const viewport of viewportResults) {
    const isMobile = viewport.width < 600;
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await checkpoint(`viewport-start ${viewport.name}`);
    await page.goto('/');
    await expect(page.getByRole('complementary', { name: 'เมนูหลัก' })).toBeVisible();

    // Exercise the complete primary navigation menu, excluding Workflow Builder by request.
    if (isMobile) {
      const mobileNavToggle = page.locator('.mobile-nav-toggle');
      await expect(mobileNavToggle).toHaveAttribute('aria-expanded', 'false');
      await mobileNavToggle.click();
      await expect(mobileNavToggle).toHaveAttribute('aria-expanded', 'true');
    }
    await captureScreen(page, 'navigation-menu', viewport.name, 'expanded');
    const navigationItems = page.locator('.rail-nav .rail-link');
    const navigationCount = await navigationItems.count();
    for (let index = 0; index < navigationCount; index += 1) {
      const item = navigationItems.nth(index);
      const label = (await item.getAttribute('aria-label')) ?? (await item.innerText()).trim();
      if (/workflow|ออกแบบ/i.test(label)) {
        diagnostics.interactions.push({ view: 'navigation-menu', viewport: viewport.name, control: label, result: 'NOT TESTED', before: 'visible', note: 'Workflow Builder is explicitly excluded.' });
        continue;
      }
      if (isMobile) {
        const mobileNavToggle = page.locator('.mobile-nav-toggle');
        if ((await mobileNavToggle.getAttribute('aria-expanded')) !== 'true') {
          await mobileNavToggle.click();
          await expect(mobileNavToggle).toHaveAttribute('aria-expanded', 'true');
        }
        await expect(item).toBeVisible();
      }
      await item.click({ timeout: 5_000 });
      await expect(item).toHaveAttribute('aria-current', 'page');
      await captureScreen(page, 'navigation-menu', viewport.name, `selected-${index + 1}`);
      diagnostics.interactions.push({ view: 'navigation-menu', viewport: viewport.name, control: label, result: 'PASS', before: 'not selected', after: 'selected destination rendered' });
      if (isMobile) {
        await expect(page.locator('.mobile-nav-toggle')).toHaveAttribute('aria-expanded', 'false');
      }
    }
    if (!isMobile) {
      const collapse = page.locator('.rail-collapse-toggle');
      await collapse.click();
      await expect(page.locator('.side-rail')).toHaveCSS('width', '0px');
      await captureScreen(page, 'navigation-menu', viewport.name, 'collapsed');
      await page.locator('.sidebar-expand-toggle').click();
      await expect(page.locator('.side-rail')).not.toHaveCSS('width', '0px');
      await captureScreen(page, 'navigation-menu', viewport.name, 'expanded-again');
      diagnostics.interactions.push({ view: 'navigation-menu', viewport: viewport.name, control: 'collapse/expand sidebar', result: 'PASS', before: 'expanded', after: 'expanded' });
    }

    // Return to Chat explicitly after traversing every safe navigation destination.
    if (isMobile) {
      const menuToggle = page.locator('.mobile-nav-toggle');
      if ((await menuToggle.getAttribute('aria-expanded')) !== 'true') await menuToggle.click();
    }
    const chatNav = page.locator('.rail-nav .rail-link[aria-label="สนทนากับ Agent"]');
    await chatNav.click();
    await expect(chatNav).toHaveAttribute('aria-current', 'page');

    // Chat / dashboard view. The app's visible h1 is the workspace brand, not the Chat navigation label.
    await captureScreen(page, 'chat', viewport.name, 'before');
    // On mobile the profile menu lives inside the off-canvas rail. Reopen the rail
    // before interacting; Playwright visibility alone does not mean it is on-screen.
    if (isMobile) {
      const mobileNavToggle = page.locator('.mobile-nav-toggle');
      if ((await mobileNavToggle.getAttribute('aria-expanded')) !== 'true') {
        await mobileNavToggle.click();
        await expect(mobileNavToggle).toHaveAttribute('aria-expanded', 'true');
      }
    }
    const profile = page.locator('.rail-profile-menu summary');
    if (await profile.isVisible()) {
      await checkpoint(`profile-open-start ${viewport.name}`);
      await profile.click();
      await checkpoint(`profile-opened ${viewport.name}`);
      await expect(page.getByRole('dialog', { name: /บัญชีผู้ใช้|User account/ })).toBeVisible();
      await captureScreen(page, 'chat', viewport.name, 'profile-open');
      await checkpoint(`profile-close-start ${viewport.name}`);
      const closeButton = page.locator('.profile-popover-close');
      await expect(closeButton).toBeVisible();
      const closeHitTest = await closeButton.evaluate((element) => {
        const rect = element.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = rect.top + rect.height / 2;
        const hit = document.elementFromPoint(x, y);
        return {
          receivesPointer: hit === element || (hit instanceof Element && element.contains(hit)),
          buttonRect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
          hitTarget: hit instanceof Element ? {
            tag: hit.tagName,
            id: hit.id,
            className: typeof hit.className === 'string' ? hit.className : '',
            ariaLabel: hit.getAttribute('aria-label'),
            text: (hit.textContent ?? '').trim().slice(0, 80),
          } : null,
          panelRect: (() => {
            const panel = document.querySelector('.topbar-profile-panel');
            const panelRect = panel?.getBoundingClientRect();
            return panelRect ? { x: panelRect.x, y: panelRect.y, width: panelRect.width, height: panelRect.height } : null;
          })(),
          computed: {
            buttonZIndex: getComputedStyle(element).zIndex,
            panelZIndex: getComputedStyle(document.querySelector('.topbar-profile-panel')!).zIndex,
            backdropZIndex: getComputedStyle(document.querySelector('.profile-menu-backdrop')!).zIndex,
            sideRailZIndex: getComputedStyle(document.querySelector('.side-rail')!).zIndex,
          },
        };
      });
      expect(
        closeHitTest.receivesPointer,
        `Profile close button must be the real pointer hit target; diagnostics=${JSON.stringify(closeHitTest)}`,
      ).toBe(true);
      await closeButton.click({ timeout: 5_000 });
      await expect(page.getByRole('dialog', { name: /บัญชีผู้ใช้|User account/ })).toBeHidden({ timeout: 5_000 });
      diagnostics.interactions.push({ view: 'chat', viewport: viewport.name, control: 'profile menu open/close', result: 'PASS', before: 'closed', after: 'closed' });
    }

    // Settings view: only local presentation controls and expansion are clicked.
    if (isMobile) await page.locator('.mobile-nav-toggle').click();
    await checkpoint(`settings-navigation-start ${viewport.name}`);
    const settingsNav = page.locator('.rail-nav .rail-link').filter({ hasText: /การตั้งค่า|Settings/ });
    await expect(settingsNav).toBeVisible();
    await settingsNav.click();
    await expect(page.locator('#settings-center')).toBeVisible();
    await captureScreen(page, 'settings', viewport.name, 'before');
    const languageButton = page.getByRole('button', { name: 'EN', exact: true });
    if (await languageButton.isVisible()) {
      await languageButton.click();
      await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();
      await captureScreen(page, 'settings', viewport.name, 'language-en');
      diagnostics.interactions.push({ view: 'settings', viewport: viewport.name, control: 'language EN', result: 'PASS', before: 'Thai', after: 'English' });
      await page.getByRole('button', { name: 'ไทย', exact: true }).click();
    }
    const themeToggle = page.locator('.settings-theme-group button[role="switch"]');
    if (await themeToggle.isVisible()) {
      const before = await themeToggle.getAttribute('aria-checked');
      await themeToggle.click();
      const after = await themeToggle.getAttribute('aria-checked');
      await captureScreen(page, 'settings', viewport.name, 'theme-toggled');
      diagnostics.interactions.push({ view: 'settings', viewport: viewport.name, control: 'theme toggle', result: before !== after ? 'PASS' : 'FAIL', before: before ?? 'unknown', after: after ?? 'unknown' });
      await themeToggle.click();
    }
    const geminiExpand = page.getByRole('button', { name: 'ตั้งค่า Gemini' });
    if (await geminiExpand.isVisible()) {
      await geminiExpand.click();
      await expect(page.locator('#gemini-key')).toBeVisible();
      await captureScreen(page, 'settings', viewport.name, 'gemini-form-expanded');
      diagnostics.interactions.push({ view: 'settings', viewport: viewport.name, control: 'expand Gemini settings form', result: 'PASS', before: 'summary', after: 'form expanded' });
      await page.locator('#settings-center').getByRole('button', { name: 'ย่อ', exact: true }).click();
    }
    // Save/test, credentials, authenticator, diagnostics publishing and execution switches are inventoried but not clicked.
    const unsafeSettings = await page.locator('#settings-center button').evaluateAll((elements) => elements.map((element) => {
      const button = element as HTMLButtonElement;
      return (button.getAttribute('aria-label') || button.innerText || button.title || '').trim();
    }).filter(Boolean));
    for (const control of unsafeSettings.filter((name) => /บันทึก|ทดสอบ|Authenticator|ส่ง Diagnostics|Runtime|ON|OFF|อนุญาต|Google|เข้าสู่ระบบ/i.test(name))) {
      diagnostics.interactions.push({ view: 'settings', viewport: viewport.name, control, result: 'NOT TESTED', before: 'visible', note: 'Side-effecting, credential, provider, or machine-control action is excluded from automated clicking.' });
    }

    // Job monitor view: navigation and read-only tab/search controls only.
    if (isMobile) await page.locator('.mobile-nav-toggle').click();
    await page.getByRole('button', { name: 'ติดตามงาน' }).click();
    await expect(page.locator('app-job-monitor')).toBeVisible();
    await captureScreen(page, 'jobs', viewport.name, 'before');
    const historyTab = page.getByRole('button', { name: /ประวัติ|History/ });
    if (await historyTab.isVisible()) {
      await historyTab.click();
      await captureScreen(page, 'jobs', viewport.name, 'history-tab');
      diagnostics.interactions.push({ view: 'jobs', viewport: viewport.name, control: 'history tab', result: 'PASS', before: 'active jobs', after: 'history' });
    }

    // Uninstall page is captured with an empty synthetic inventory. No uninstall proposal or approval action is clicked.
    if (isMobile) await page.locator('.mobile-nav-toggle').click();
    await page.getByRole('button', { name: 'ถอนโปรแกรม' }).click();
    await expect(page.locator('app-software-uninstall')).toBeVisible();
    await captureScreen(page, 'uninstall', viewport.name, 'before');
    const uninstallButtons = await page.locator('app-software-uninstall button').evaluateAll((elements) => elements.map((element) => {
      const button = element as HTMLButtonElement;
      return (button.getAttribute('aria-label') || button.innerText || button.title || '').trim();
    }).filter(Boolean));
    for (const control of uninstallButtons) {
      diagnostics.interactions.push({ view: 'uninstall', viewport: viewport.name, control, result: 'NOT TESTED', before: 'visible', note: 'Uninstall inventory is synthetic and empty; destructive/proposal/approval actions are never clicked.' });
    }

    expect(await page.locator('app-workflow-builder').count()).toBe(0);
    const dimensions = await page.evaluate(() => ({
      viewportWidth: document.documentElement.clientWidth,
      documentWidth: document.documentElement.scrollWidth,
    }));
    expect(dimensions.documentWidth).toBeLessThanOrEqual(dimensions.viewportWidth);
  }

  expect(diagnostics.screens.length).toBeGreaterThanOrEqual(8);
  } finally {
    await persistDiagnostics();
    console.log('[visual-diagnostics] final report persisted');
  }
});
