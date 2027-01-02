import { expect, test } from '@playwright/test';


const screenshotDirectory = 'test-results/ui-review';

function contrastRatio(foreground: string, background: string): number {
  const luminance = (color: string): number => {
    const channels = color.match(/[0-9a-f]{2}/gi);
    if (!channels || channels.length < 3) throw new Error(`Invalid color token: ${color}`);
    const [red, green, blue] = channels.slice(0, 3).map((channel) => {
      const value = Number.parseInt(channel, 16) / 255;
      return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
  };
  const values = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
  return (values[0] + 0.05) / (values[1] + 0.05);
}

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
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
    body: JSON.stringify({ configured: false, model: 'gemini-3.1-flash-lite' }),
  }));
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ jobs: [] }) }));
});

test('shows a prominent recovery action when the backend conversation has expired', async ({ page }) => {
  await page.addInitScript(() => {
    sessionStorage.setItem('ai-agent-pc-automation.conversation-id', '11111111-1111-4111-8111-111111111111');
  });
  await page.route('**/api/chat/**', (route) => route.fulfill({
    status: 404,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic expired conversation' }),
  }));

  await page.goto('/');
  const recoveryBanner = page.getByRole('alert').filter({ hasText: 'เซสชันหมดอายุหรือ Backend รีสตาร์ต' });
  await expect(recoveryBanner).toBeVisible();
  await expect(recoveryBanner.getByRole('button', { name: 'เริ่มแชตใหม่' })).toBeVisible();
});

test('renders the floating text composer on desktop and mobile without voice controls', async ({ page }) => {
  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await page.goto('/');
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    const composer = page.locator('form.composer--floating');
    await expect(composer).toBeVisible();
    await expect(composer.locator('.composer-input-shell')).toBeVisible();
    await expect(composer.locator('.composer-toolbar')).toBeVisible();
    await expect(composer.locator('button[type="submit"]')).toBeVisible();
    await expect(composer.locator('.voice-mode-button, .voice-status, .voice-error')).toHaveCount(0);
    const inputBounds = await composer.locator('#message-input').boundingBox();
    const sendBounds = await composer.locator('button[type="submit"]').boundingBox();
    expect(inputBounds).not.toBeNull();
    expect(sendBounds).not.toBeNull();
    expect(inputBounds!.y + inputBounds!.height).toBeLessThanOrEqual(viewport.height);
    expect(sendBounds!.y + sendBounds!.height).toBeLessThanOrEqual(viewport.height);
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      content: document.documentElement.scrollWidth,
    }));
    expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
    await page.screenshot({
      path: `${screenshotDirectory}/floating-composer-${viewport.width}x${viewport.height}.png`,
      fullPage: true,
      animations: 'disabled',
    });
  }
});

test('captures the Thai dashboard for visual review', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'คุยกับ Agent' })).toBeVisible();
  await expect(page.getByRole('complementary', { name: 'เมนูหลัก' })).toBeVisible();
  await expect(page.locator('.rail-safety')).toHaveCount(0);
  await expect(page.locator('.chat-install-status')).toHaveCount(0);

  await page.screenshot({
    path: `${screenshotDirectory}/dashboard-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('groups safety controls and summarizes recent install outcomes with actionable failure hints', async ({ page }) => {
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
  await page.route('**/api/software/install/bundles/settings', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ enabled: false, available: true }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      checked_at: '2026-12-08T00:00:00Z',
      jobs: [
        {
          reservation_id: 'ui-failed-postman-001',
          plan_id: 'a'.repeat(32),
          package_id: 'Postman.Postman',
          package_name: 'Postman',
          version: '12.40.0',
          state: 'FAILED',
          attempts: 1,
          version_number: 2,
          result_code: 'installer_manifest_hash_mismatch',
          lease_expires_at: null,
          created_at: '2026-12-08T00:00:00Z',
          updated_at: '2026-12-08T00:01:00Z',
          events: [],
        },
        {
          reservation_id: 'ui-success-postman-002',
          plan_id: 'b'.repeat(32),
          package_id: 'Postman.Postman',
          package_name: 'Postman',
          version: '12.39.6',
          state: 'SUCCEEDED',
          attempts: 1,
          version_number: 2,
          result_code: null,
          lease_expires_at: null,
          created_at: '2026-12-08T00:00:00Z',
          updated_at: '2026-12-08T00:01:00Z',
          events: [],
        },
      ],
    }),
  }));

  await page.goto('/');
  await page.locator('.rail-nav a[href="#provider-settings"]').click();
  const securityCard = page.locator('.security-control-card');
  await expect(securityCard).toBeVisible();
  await expect(securityCard).toContainText('ระบบป้องกันทำงานอยู่');
  await expect(securityCard).toContainText('APPROVAL GATED');
  await expect(securityCard).toContainText('อนุญาตให้ Bundle เริ่มติดตั้งจริง');

  await page.locator('a[href="#workspace"]').click();
  const installSummary = page.locator('.chat-install-status');
  await expect(installSummary).toContainText('ล้มเหลว 1', { timeout: 10_000 });
  await expect(installSummary).toContainText('สำเร็จ 1');
  const summaryFollowsConversation = await installSummary.evaluate((summary) => {
    const log = summary.parentElement?.querySelector('.message-log');
    return !!log && !!(log.compareDocumentPosition(summary) & Node.DOCUMENT_POSITION_FOLLOWING);
  });
  expect(summaryFollowsConversation).toBe(true);
  await installSummary.locator('.chat-install-status-summary').click();
  await expect(installSummary).toContainText('Hash ไม่ตรงกับ Manifest');
  await expect(installSummary.getByText('ดูรายละเอียดผลลัพธ์')).toBeVisible();

  await page.screenshot({
    path: `${screenshotDirectory}/install-status-and-safety-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('keeps the chat composer and send action inside desktop and mobile viewports', async ({ page }) => {
  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await page.goto('/');
    const input = page.locator('#message-input');
    const send = page.locator('form.composer button[type="submit"]');
    await expect(input).toBeVisible();
    await expect(send).toBeVisible();
    const compactHeight = (await input.boundingBox())?.height;
    expect(compactHeight).toBeGreaterThanOrEqual(44);
    // Desktop composer typography/padding was increased for readability; mobile remains compact.
    expect(compactHeight).toBeLessThanOrEqual(viewport.width < 600 ? 60 : 68);
    await input.fill('บรรทัดแรก\nบรรทัดที่สอง\nบรรทัดที่สาม\nบรรทัดที่สี่');
    const expandedHeight = (await input.boundingBox())?.height;
    expect(expandedHeight).toBeGreaterThan(compactHeight! + 20);
    expect(expandedHeight).toBeLessThanOrEqual(164);
    await input.fill('');
    const inputBounds = await input.boundingBox();
    const sendBounds = await send.boundingBox();
    expect(inputBounds).not.toBeNull();
    expect(sendBounds).not.toBeNull();
    expect(inputBounds!.y + inputBounds!.height).toBeLessThanOrEqual(viewport.height);
    expect(sendBounds!.y + sendBounds!.height).toBeLessThanOrEqual(viewport.height);
    await expect(page.locator('.diagnostics-status-banner')).toHaveCount(0);
    await expect(page.locator('.eyebrow').filter({ hasText: 'LOCAL ASSISTANT' })).toHaveCount(0);
    await expect(page.locator('.chat-actions .status-pill')).toContainText('ทำงานในเครื่องนี้');
    await expect(page.locator('.chat-actions .new-chat-button--action')).toBeVisible();
  }
});

test('supports bottom-anchored profile, Settings Center, collapsible desktop rail, and mobile drawer', async ({ page }) => {
  await page.route('**/api/auth/session', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ enabled: true, authenticated: true, authenticator_enrolled: true, authenticator_storage_available: true }),
  }));
  await page.route('**/api/diagnostics', (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ enabled: false, storage_available: true }),
  }));
  await page.route('**/api/diagnostics/publish/status', (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ status: 'idle' }),
  }));
  await page.route('**/api/software/install/bundles/settings', (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ enabled: false, available: true }),
  }));

  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await page.goto('/');
    if (viewport.width < 821) await page.locator('.mobile-nav-toggle').click();

    const profile = page.locator('.rail-profile-menu');
    await expect(profile).toBeVisible();
    await profile.locator('summary').click();
    await expect(profile.locator('.topbar-profile-panel')).toBeVisible();
    await expect(profile.locator('.profile-menu-backdrop')).toBeVisible();
    await expect(profile.getByRole('dialog', { name: 'บัญชีผู้ใช้' })).toBeVisible();
    await expect(profile.getByText('บัญชีหลักที่ยืนยันแล้ว')).toBeVisible();
    await expect(profile.getByRole('link', { name: /การตั้งค่า/ })).toBeVisible();
    await expect(profile.getByRole('button', { name: 'ออกจากระบบ' })).toBeVisible();
    await page.screenshot({
      path: `${screenshotDirectory}/profile-menu-${viewport.width}x${viewport.height}.png`,
      fullPage: true,
      animations: 'disabled',
    });
    await profile.locator('summary').click();

    await page.locator('.rail-nav a[href="#provider-settings"]').click();
    await expect(page.locator('#settings-center')).toBeVisible();
    await expect(page.locator('.settings-language-group')).toBeVisible();
    await expect(page.locator('.settings-theme-group')).toBeVisible();
    await expect(page.locator('.security-control-card')).toBeVisible();
    await expect(page.locator('.settings-diagnostics-controls')).toBeVisible();
    await page.screenshot({
      path: `${screenshotDirectory}/settings-center-${viewport.width}x${viewport.height}.png`,
      fullPage: true,
      animations: 'disabled',
    });
    await page.locator('[aria-labelledby="settings-diagnostics-title"]').screenshot({
      path: `${screenshotDirectory}/settings-diagnostics-${viewport.width}x${viewport.height}.png`,
      animations: 'disabled',
    });
    await page.locator('.settings-center-heading').scrollIntoViewIfNeeded();

    if (viewport.width >= 821) {
      const expandedRailWidth = await page.locator('.side-rail').evaluate((rail) => rail.getBoundingClientRect().width);
      expect(expandedRailWidth).toBeGreaterThanOrEqual(240);
      expect(expandedRailWidth).toBeLessThanOrEqual(260);
      const collapse = page.getByRole('button', { name: 'ย่อเมนู' });
      await collapse.click();
      await expect(page.locator('main.app-frame')).toHaveClass(/is-sidebar-collapsed/);
      await expect.poll(() => page.evaluate(() => localStorage.getItem('ai-agent-pc-automation.sidebar-collapsed'))).toBe('true');
      await expect(page.locator('.side-rail')).toHaveAttribute('inert', '');
      await expect(page.locator('.side-rail')).toHaveCSS('opacity', '0');
      await expect(page.locator('.side-rail')).toHaveCSS('pointer-events', 'none');
      await expect(page.locator('.rail-brand')).toHaveCount(1);
      await expect.poll(() => page.locator('.side-rail').evaluate((rail) => rail.getBoundingClientRect().width), { timeout: 2000 }).toBe(0);
      const expand = page.locator('.sidebar-expand-toggle');
      await expect(expand).toBeVisible();
      await page.screenshot({
        path: `${screenshotDirectory}/sidebar-collapsed-1440x900.png`,
        fullPage: true,
        animations: 'disabled',
      });
      await page.reload();
      await expect(page.locator('main.app-frame')).toHaveClass(/is-sidebar-collapsed/);
      await page.locator('.sidebar-expand-toggle').click();
      await expect(page.locator('main.app-frame')).not.toHaveClass(/is-sidebar-collapsed/);
      await expect.poll(() => page.locator('.side-rail').evaluate((rail) => rail.getBoundingClientRect().width), { timeout: 3000 }).toBeGreaterThanOrEqual(240);
      const reopenedRailWidth = await page.locator('.side-rail').evaluate((rail) => rail.getBoundingClientRect().width);
      expect(reopenedRailWidth).toBeGreaterThanOrEqual(240);
      expect(reopenedRailWidth).toBeLessThanOrEqual(260);
    }

    if (viewport.width < 821) await page.locator('.mobile-nav-toggle').click();
    await page.locator('a[href="#workspace"]').click();
    const input = page.locator('#message-input');
    const send = page.locator('form.composer button[type="submit"]');
    await expect(input).toBeVisible();
    await expect(send).toBeVisible();
    const inputBounds = await input.boundingBox();
    const sendBounds = await send.boundingBox();
    expect(inputBounds).not.toBeNull();
    expect(sendBounds).not.toBeNull();
    expect(inputBounds!.y + inputBounds!.height).toBeLessThanOrEqual(viewport.height);
    expect(sendBounds!.y + sendBounds!.height).toBeLessThanOrEqual(viewport.height);
    const dimensions = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth }));
    expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
  }
});

test('captures the workflow builder with its synthetic prototype canvas', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /ออกแบบ Workflow/ }).click();
  await expect(page.getByRole('heading', { name: 'ออกแบบ Workflow' })).toBeVisible();
  await expect(page.getByText('PROTOTYPE · NO EXECUTION')).toBeVisible();

  await page.screenshot({
    path: `${screenshotDirectory}/workflow-builder-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('defaults to the dark dashboard theme regardless of the operating-system color scheme', async ({ page }) => {
  for (const colorScheme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme });
    await page.goto('/');
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await expect(page.locator('main.app-frame')).toHaveCSS('background-color', 'rgb(19, 19, 20)');
    await page.evaluate(() => localStorage.removeItem('ai-agent-pc-automation.theme'));
  }
});

test('persists an explicit light theme choice and keeps a visible focus ring in dark mode', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await page.goto('/');
  await page.locator('.rail-nav a[href="#provider-settings"]').click();
  const lightTheme = page.locator('.theme-preference-switch [data-theme-preference="light"]');
  await expect(lightTheme).toBeVisible();
  await lightTheme.click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect.poll(() => page.evaluate(() => localStorage.getItem('ai-agent-pc-automation.theme'))).toBe('light');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.locator('.rail-nav a[href="#provider-settings"]').click();
  const darkTheme = page.locator('.theme-preference-switch [data-theme-preference="dark"]');
  await darkTheme.click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(darkTheme).toHaveAttribute('aria-pressed', 'true');
  await darkTheme.focus();
  await page.keyboard.press('Tab');
  const focusColor = await page.evaluate(() => {
    const element = document.activeElement;
    return element ? getComputedStyle(element).outlineColor : '';
  });
  const expectedFocusColor = await page.locator('html').evaluate((element) => {
    const probe = document.createElement('span');
    probe.style.color = 'var(--focus-ring)';
    element.appendChild(probe);
    const normalized = getComputedStyle(probe).color;
    probe.remove();
    return normalized;
  });
  expect(focusColor).toBe(expectedFocusColor);
});

test('captures dashboard and workflow builder in dark mode', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto('/');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.screenshot({
    path: `${screenshotDirectory}/dashboard-dark-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
  await page.getByRole('button', { name: /ออกแบบ Workflow/ }).click();
  await expect(page.getByRole('heading', { name: 'ออกแบบ Workflow' })).toBeVisible();
  await page.screenshot({
    path: `${screenshotDirectory}/workflow-builder-dark-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('meets WCAG 2.2 AA contrast for shared text, semantic status, action, and focus tokens in both themes', async ({ page }) => {
  await page.goto('/');
  for (const theme of ['dark', 'light'] as const) {
    await page.evaluate((value) => localStorage.setItem('ai-agent-pc-automation.theme', value), theme);
    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);

    const tokens = await page.evaluate(() => {
      const style = getComputedStyle(document.documentElement);
      const read = (name: string) => style.getPropertyValue(name).trim();
      return {
        text: [read('--text-primary'), read('--text-secondary'), read('--text-muted'), read('--text-disabled')],
        surfaces: [read('--bg-app'), read('--bg-surface'), read('--bg-surface-elevated')],
        action: read('--action-primary'),
        focus: read('--focus-ring'),
        statuses: [
          [read('--status-info'), read('--bg-status-info')],
          [read('--status-success'), read('--bg-status-success')],
          [read('--status-warning'), read('--bg-status-warning')],
          [read('--status-error'), read('--bg-status-error')],
        ],
      };
    });

    for (const foreground of tokens.text) {
      for (const background of tokens.surfaces) {
        expect(
          contrastRatio(foreground, background),
          `${theme} text ${foreground} on ${background} must meet 4.5:1`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }
    for (const [foreground, background] of tokens.statuses) {
      expect(
        contrastRatio(foreground, background),
        `${theme} semantic status ${foreground} on ${background} must meet 4.5:1`,
      ).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrastRatio('#FFFFFF', tokens.action)).toBeGreaterThanOrEqual(4.5);
    for (const background of tokens.surfaces) {
      expect(
        contrastRatio(tokens.focus, background),
        `${theme} focus indicator against ${background} must meet 3:1`,
      ).toBeGreaterThanOrEqual(3);
    }
  }

  await page.evaluate(() => localStorage.setItem('ai-agent-pc-automation.theme', 'dark'));
  await page.reload();
  const composer = page.locator('form.composer--floating');
  const composerBounds = await composer.boundingBox();
  expect(composerBounds).not.toBeNull();
  expect(composerBounds!.width).toBeGreaterThanOrEqual(950);
  await expect(composer.locator('textarea')).toHaveCSS('font-size', '15px');
  await expect(page.locator('.empty-state h3')).toHaveCSS('font-size', '20px');
  await expect(page.locator('.empty-state p')).toHaveCSS('font-size', '14px');
});

test('captures the dark dashboard at a mobile viewport without horizontal overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto('/');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  const widths = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(widths.content).toBeLessThanOrEqual(widths.viewport);
  await page.screenshot({
    path: `${screenshotDirectory}/dashboard-dark-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('captures the job monitor empty and unavailable states without real job data', async ({ page }) => {
  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }),
  }));
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }) }));

  await page.goto('/');
  await page.getByRole('button', { name: /ติดตามงาน/ }).click();
  await expect(page.getByRole('heading', { name: 'ติดตามการทำงาน' })).toBeVisible();
  await expect(page.getByText('ยังเชื่อมต่อ Backend ไม่ได้')).toBeVisible();
  await page.locator('app-job-monitor details.jm-install-history > summary').click();
  await expect(page.getByText('อ่านประวัติงานติดตั้งจาก Backend ไม่สำเร็จ')).toBeVisible();
  await expect(page.getByText('อ่านประวัติงานถอนการติดตั้งจาก Backend ไม่สำเร็จ')).toBeVisible();

  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('shows and captures the Power BI uninstall job history', async ({ page }) => {
  await page.route('**/api/jobs**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ checked_at: '2026-12-10T10:00:00Z', jobs: [] }) }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ checked_at: '2026-12-10T10:00:00Z', jobs: [] }) }));
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ jobs: [{
    reservation_id: 'e'.repeat(32), plan_id: 'f'.repeat(32), package_id: 'Microsoft.PowerBI', version: '2.153.1204.0',
    state: 'SUCCEEDED', attempts: 1, result_code: null, created_at: '2026-12-10T09:50:00Z', updated_at: '2026-12-10T09:55:00Z',
  }] }) }));
  await page.goto('/');
  await page.getByRole('button', { name: /ติดตามงาน/ }).click();
  const uninstallHistory = page.locator('.jm-uninstall-item');
  await expect(uninstallHistory).toContainText('Microsoft.PowerBI');
  await expect(uninstallHistory).toContainText('ถอนการติดตั้งสำเร็จ');
  await page.screenshot({ path: `${screenshotDirectory}/job-monitor-powerbi-uninstall-1440x900.png`, fullPage: true, animations: 'disabled' });
});

test('captures the uninstall inventory using a synthetic read-only fixture', async ({ page }) => {
  await page.route('**/api/software/uninstall/inventory', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      candidates: [{
        candidate_id: 'ui-review-candidate-001',
        display_name: 'Sample Development Tool',
        package_id: 'Example.SampleTool',
        installed_version: '1.2.3',
        publisher: null,
        source: 'winget',
        scope: 'user',
        uninstall_capable: true,
        evidence_status: 'CONDITIONAL',
        limitations: ['Synthetic UI review fixture'],
      }],
      read_only: true,
      completeness: 'WINGET_EXPORT_SOURCE_MATCHED_ONLY',
      limitations: ['Synthetic UI review fixture; no machine inventory is queried.'],
      notice: 'INVENTORY_ONLY_NO_UNINSTALL_EXECUTED',
    }),
  }));

  await page.goto('/');
  await page.getByRole('button', { name: /ถอนโปรแกรม/ }).click();
  await expect(page.getByRole('heading', { name: 'ถอนการติดตั้งโปรแกรม' })).toBeVisible();
  await expect(page.getByRole('option', { name: /Sample Development Tool/ })).toBeAttached();
  await expect(page.getByRole('button', { name: /ตรวจสอบและสร้างแผนถอน/ })).toBeVisible();

  await page.screenshot({
    path: `${screenshotDirectory}/software-uninstall-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('captures the Setup List drive capacity panel with synthetic desktop and mobile data', async ({ page }) => {
  await page.route('**/api/system/storage', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      available: true,
      reason: null,
      checked_at: '2026-12-06T12:00:00Z',
      drives: [
        { drive: 'C:', total_bytes: 256 * 1024 ** 3, free_bytes: 85 * 1024 ** 3, is_staging_volume: true },
        { drive: 'D:', total_bytes: 500 * 1024 ** 3, free_bytes: 4.2 * 1024 ** 3, is_staging_volume: false },
      ],
    }),
  }));
  await page.route('**/api/chat', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      request_id: '123e4567-e89b-42d3-a456-426614174000',
      gemini_response: {
        schema_version: '1.0',
        message: 'เตรียมเครื่องสำหรับพัฒนา',
        intent: 'software.install_multiple',
        status: 'ready',
        data: {
          packages: [
            { name: 'Postman', version: '12.39.6', purpose: 'API testing', suggested_source: 'WinGet', suggested_method: 'Install' },
            { name: 'Burp Suite Community', version: '2026.3.3', purpose: 'Web security testing', suggested_source: 'WinGet', suggested_method: 'Install' },
          ],
          environment: { name: 'Development workstation', purpose: 'Synthetic UI review', development_type: 'API development', framework_version: 'N/A' },
          checks: [],
          notes: [],
        },
        needs_clarification: false,
        clarification: null,
      },
      gemini_raw_json: JSON.stringify({ schema_version: '1.0', message: 'เตรียมเครื่องสำหรับพัฒนา', intent: 'software.install_multiple' }),
      provider: 'gemini',
      model: 'synthetic-ui-review',
      provider_connected: true,
    }),
  }));

  await page.goto('/');
  const message = page.getByLabel('ข้อความของคุณ');
  await message.fill('เตรียมเครื่องสำหรับพัฒนา');
  const chatResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === '/api/chat'
  ));
  await message.press('Enter');
  const chatResponse = await chatResponsePromise;
  expect(chatResponse.status()).toBe(200);
  expect((await chatResponse.json()).gemini_response.intent).toBe('software.install_multiple');

  await expect(page.locator('app-setup-list')).toBeVisible();
  const storagePanel = page.locator('app-setup-list .storage-panel');
  await expect(storagePanel).toBeVisible();
  await expect(storagePanel.locator('.drive-row').filter({ hasText: 'C:' })).toContainText('85.0 GB');
  await expect(storagePanel.locator('.drive-row').filter({ hasText: 'C:' })).toContainText('256.0 GB');
  await expect(storagePanel.locator('.staging-label')).toContainText('ไดรฟ์เก็บไฟล์ติดตั้ง');
  await expect(storagePanel).toContainText('ขนาดดาวน์โหลด');
  await storagePanel.scrollIntoViewIfNeeded();

  await page.screenshot({
    path: `${screenshotDirectory}/setup-list-disk-space-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });

  await page.setViewportSize({ width: 390, height: 844 });
  const widths = await page.evaluate(() => ({
    content: document.documentElement.scrollWidth,
    viewport: document.documentElement.clientWidth,
  }));
  expect(widths.content).toBeLessThanOrEqual(widths.viewport);
  await expect(storagePanel).toBeVisible();
  await storagePanel.scrollIntoViewIfNeeded();
  const refreshHeight = await storagePanel.getByRole('button', { name: 'รีเฟรช' })
    .evaluate((element) => element.getBoundingClientRect().height);
  const driveFontSize = await storagePanel.locator('.drive-row').first()
    .evaluate((element) => Number.parseFloat(getComputedStyle(element).fontSize));
  expect(refreshHeight).toBeGreaterThanOrEqual(44);
  expect(driveFontSize).toBeGreaterThanOrEqual(11);
  await page.screenshot({
    path: `${screenshotDirectory}/setup-list-disk-space-th-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('marks exactly one navigation destination active, including Gemini settings', async ({ page }) => {
  await page.goto('/');
  const navigation = page.getByRole('navigation', { name: 'นำทาง' });
  const chatLink = navigation.getByRole('link', { name: 'สนทนากับ Agent' });
  const settingsLink = navigation.getByRole('link', { name: 'ตั้งค่า Gemini' });

  await expect(chatLink).toHaveAttribute('aria-current', 'page');
  await expect(settingsLink).not.toHaveAttribute('aria-current', 'page');
  await expect(navigation.locator('.rail-link.active')).toHaveCount(1);

  await settingsLink.click();
  await expect(settingsLink).toHaveAttribute('aria-current', 'page');
  await expect(chatLink).not.toHaveAttribute('aria-current', 'page');
  await expect(navigation.locator('.rail-link.active')).toHaveCount(1);
  await expect(page.locator('#provider-settings')).toBeVisible();

  await chatLink.click();
  await expect(chatLink).toHaveAttribute('aria-current', 'page');
  await expect(settingsLink).not.toHaveAttribute('aria-current', 'page');
  await expect(navigation.locator('.rail-link.active')).toHaveCount(1);
});

test('keeps every navigation destination visible at a narrow mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'คุยกับ Agent' })).toBeVisible();

  const navigation = page.getByRole('navigation', { name: 'นำทาง' });
  const items = navigation.locator('.rail-link');
  await expect(items).toHaveCount(6);
  for (const item of await items.all()) {
    await expect(item).toBeVisible();
  }
  await expect(navigation.locator('svg.rail-icon')).toHaveCount(6);
  const hasHorizontalOverflow = await navigation.evaluate((element) => element.scrollWidth > element.clientWidth);
  expect(hasHorizontalOverflow).toBe(false);

  await page.screenshot({
    path: `${screenshotDirectory}/dashboard-th-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
});


test('keeps essential Workflow Builder and Job Monitor text comfortably readable', async ({ page }) => {
  const expectMinimumFontSize = async (selector: string, minimumPixels: number) => {
    const element = page.locator(selector).first();
    await expect(element).toBeVisible();
    const fontSize = await element.evaluate((node) => Number.parseFloat(getComputedStyle(node).fontSize));
    expect(fontSize).toBeGreaterThanOrEqual(minimumPixels);
  };

  await page.goto('/');
  await page.getByRole('button', { name: /ออกแบบ Workflow/ }).click();
  await expect(page.getByRole('heading', { name: 'ออกแบบ Workflow' })).toBeVisible();
  await expectMinimumFontSize('app-workflow-builder .panel-hint', 11);
  await expectMinimumFontSize('app-workflow-builder .library-copy small', 10);
  await expectMinimumFontSize('app-workflow-builder .canvas-heading strong', 12);

  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ checked_at: '2026-12-11T00:00:00Z', jobs: [] }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }),
  }));
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }),
  }));
  await page.getByRole('button', { name: /ติดตามงาน/ }).click();
  await expect(page.getByRole('heading', { name: 'ติดตามการทำงาน' })).toBeVisible();
  await expectMinimumFontSize('app-job-monitor .jm-head span', 12);
  await expectMinimumFontSize('app-job-monitor .jm-stats small', 11);
  await expectMinimumFontSize('app-job-monitor section.jm-install-history > p.jm-connection', 11);
});


test('keeps operational status readable and primary actions usable on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const expectNoHorizontalOverflow = async () => {
    const widths = await page.evaluate(() => ({
      content: document.documentElement.scrollWidth,
      viewport: document.documentElement.clientWidth,
    }));
    expect(widths.content).toBeLessThanOrEqual(widths.viewport);
  };
  const expectMinimumFont = async (selector: string, minimum: number) => {
    const element = page.locator(selector).first();
    await expect(element).toBeVisible();
    const size = await element.evaluate((node) => Number.parseFloat(getComputedStyle(node).fontSize));
    expect(size).toBeGreaterThanOrEqual(minimum);
  };
  const expectMinimumHeight = async (locator: ReturnType<typeof page.locator>, minimum: number) => {
    const height = await locator.evaluate((node) => node.getBoundingClientRect().height);
    expect(height).toBeGreaterThanOrEqual(minimum);
  };

  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }),
  }));
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }) }));
  await page.route('**/api/software/uninstall/inventory', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      candidates: [{
        candidate_id: 'ui-review-mobile-205',
        display_name: 'Sample Development Tool',
        package_id: 'Example.SampleTool',
        installed_version: '1.2.3',
        publisher: null,
        source: 'winget',
        scope: 'user',
        uninstall_capable: true,
        evidence_status: 'CONDITIONAL',
        limitations: ['Synthetic UI review fixture'],
      }],
      read_only: true,
      completeness: 'WINGET_EXPORT_SOURCE_MATCHED_ONLY',
      limitations: ['Synthetic UI review fixture; no machine inventory is queried.'],
      notice: 'INVENTORY_ONLY_NO_UNINSTALL_EXECUTED',
    }),
  }));

  await page.goto('/');
  await page.locator('.mobile-nav-toggle').click();
  await page.getByRole('button', { name: /ติดตามงาน/ }).click();
  await expect(page.getByRole('heading', { name: 'ติดตามการทำงาน' })).toBeVisible();
  await expectMinimumFont('app-job-monitor .jm-connection p', 12);
  await expectMinimumHeight(page.locator('app-job-monitor .jm-tabs .jm-refresh'), 44);
  const historyRefreshButtons = page.locator('app-job-monitor .jm-install-actions .jm-refresh');
  await expect(historyRefreshButtons).toHaveCount(2);
  for (const button of await historyRefreshButtons.all()) await expectMinimumHeight(button, 44);
  await expectNoHorizontalOverflow();
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-th-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });

  await page.locator('.mobile-nav-toggle').click();
  await page.getByRole('button', { name: /ถอนโปรแกรม/ }).click();
  await expect(page.getByRole('heading', { name: 'ถอนการติดตั้งโปรแกรม' })).toBeVisible();
  await expectMinimumFont('app-software-uninstall .uninstall-footnote', 11);
  await expectMinimumFont('app-software-uninstall .uninstall-next p', 12);
  await expectMinimumHeight(page.getByRole('button', { name: /ตรวจสอบและสร้างแผนถอน/ }), 44);
  await expectNoHorizontalOverflow();
  await page.screenshot({
    path: `${screenshotDirectory}/software-uninstall-th-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
});


test('keeps keyboard focus visible on primary navigation and form controls', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');

  await page.keyboard.press('Tab');
  const firstFocusable = page.locator(':focus');
  await expect(firstFocusable).toBeVisible();
  const firstFocusStyle = await firstFocusable.evaluate((node) => {
    const style = getComputedStyle(node);
    return { outlineStyle: style.outlineStyle, outlineWidth: Number.parseFloat(style.outlineWidth) };
  });
  expect(firstFocusStyle.outlineStyle).not.toBe('none');
  expect(firstFocusStyle.outlineWidth).toBeGreaterThanOrEqual(2);

  await page.locator('.mobile-nav-toggle').click();
  await page.keyboard.press('Tab');
  await page.getByRole('button', { name: /ติดตามงาน/ }).focus();
  const navigationFocus = await page.getByRole('button', { name: /ติดตามงาน/ }).evaluate((node) => ({
    outlineStyle: getComputedStyle(node).outlineStyle,
    outlineWidth: Number.parseFloat(getComputedStyle(node).outlineWidth),
  }));
  expect(navigationFocus.outlineStyle).not.toBe('none');
  expect(navigationFocus.outlineWidth).toBeGreaterThanOrEqual(2);
  await page.screenshot({
    path: `${screenshotDirectory}/keyboard-focus-navigation-th-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
});


test('keeps operational helper text at WCAG AA normal-text contrast', async ({ page }) => {
  const contrastRatio = async (selector: string) => page.locator(selector).first().evaluate((node) => {
    const channel = (value: number) => {
      const normalized = value / 255;
      return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
    };
    const luminance = (color: string) => {
      const values = color.match(/[0-9.]+/g)?.slice(0, 3).map(Number);
      if (!values || values.length !== 3) throw new Error(`Unable to parse color: ${color}`);
      return values.map(channel).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    };
    const foreground = getComputedStyle(node).color;
    let ancestor: HTMLElement | null = node as HTMLElement;
    let background = 'rgba(0, 0, 0, 0)';
    while (ancestor && (background === 'rgba(0, 0, 0, 0)' || background === 'transparent')) {
      background = getComputedStyle(ancestor).backgroundColor;
      if (background === 'rgba(0, 0, 0, 0)' || background === 'transparent') ancestor = ancestor.parentElement;
    }
    const [light, dark] = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
    return (light + 0.05) / (dark + 0.05);
  });

  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }),
  }));
  await page.route('**/api/software/uninstall/inventory', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      candidates: [{
        candidate_id: 'ui-review-contrast',
        display_name: 'Sample Development Tool',
        package_id: 'Example.SampleTool',
        installed_version: '1.2.3',
        publisher: null,
        source: 'winget',
        scope: 'user',
        uninstall_capable: true,
        evidence_status: 'CONDITIONAL',
        limitations: ['Synthetic UI review fixture'],
      }],
      read_only: true,
      completeness: 'WINGET_EXPORT_SOURCE_MATCHED_ONLY',
      limitations: ['Synthetic UI review fixture; no machine inventory is queried.'],
      notice: 'INVENTORY_ONLY_NO_UNINSTALL_EXECUTED',
    }),
  }));

  await page.goto('/');
  await page.getByRole('button', { name: /ติดตามงาน/ }).click();
  await expect(page.locator('app-job-monitor .jm-connection p:not(.jm-next-step)')).toBeVisible();
  expect(await contrastRatio('app-job-monitor .jm-connection p:not(.jm-next-step)')).toBeGreaterThanOrEqual(4.5);

  await page.getByRole('button', { name: /ถอนโปรแกรม/ }).click();
  await expect(page.locator('app-software-uninstall .uninstall-page__intro')).toBeVisible();
  for (const selector of [
    'app-software-uninstall .uninstall-page__intro',
    'app-software-uninstall .uninstall-footnote',
    'app-software-uninstall .uninstall-next p',
  ]) {
    expect(await contrastRatio(selector)).toBeGreaterThanOrEqual(4.5);
  }
});


test('captures a connected job lifecycle with queued, running, failed, and unknown states', async ({ page }) => {
  const timestamp = '2026-12-05T10:00:00Z';
  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      checked_at: timestamp,
      jobs: [
        { job_id: 'ui-queued-001', tool_id: 'software.install', state: 'QUEUED', created_at: timestamp, started_at: null, finished_at: null, progress_message: 'รอ Worker รับงาน', result_code: null, reboot_required: false, recent_events: [{ sequence: 1, occurred_at: timestamp, state: 'QUEUED', level: 'INFO', message: 'Approved and queued' }] },
        { job_id: 'ui-running-002', tool_id: 'software.install', state: 'RUNNING', created_at: timestamp, started_at: timestamp, finished_at: null, progress_message: 'กำลังติดตั้ง', result_code: null, reboot_required: false, recent_events: [{ sequence: 1, occurred_at: timestamp, state: 'RUNNING', level: 'INFO', message: 'Worker started' }] },
        { job_id: 'ui-failed-003', tool_id: 'software.remove', state: 'FAILED', created_at: timestamp, started_at: timestamp, finished_at: timestamp, progress_message: 'ไม่สามารถดำเนินการได้', result_code: 'SYNTHETIC_FAILURE', reboot_required: false, recent_events: [{ sequence: 1, occurred_at: timestamp, state: 'FAILED', level: 'ERROR', message: 'Synthetic failure fixture' }] },
        { job_id: 'ui-unknown-004', tool_id: 'software.install', state: 'UNKNOWN', created_at: timestamp, started_at: timestamp, finished_at: timestamp, progress_message: 'ต้องตรวจสอบผลก่อนดำเนินการต่อ', result_code: 'SYNTHETIC_UNKNOWN', reboot_required: false, recent_events: [{ sequence: 1, occurred_at: timestamp, state: 'UNKNOWN', level: 'WARN', message: 'Synthetic unknown fixture' }] },
      ],
    }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ checked_at: timestamp, jobs: [] }),
  }));

  await page.goto('/');
  await page.getByRole('button', { name: /ติดตามงาน/ }).click();
  await expect(page.locator('app-job-monitor .jm-head > b')).toHaveText('เชื่อมต่อแล้ว');
  await expect(page.locator('app-job-monitor .jm-run .status').filter({ hasText: 'รอคิว' })).toBeVisible();
  await expect(page.locator('app-job-monitor .jm-run .status').filter({ hasText: 'กำลังทำงาน' })).toBeVisible();
  await expect(page.locator('app-job-monitor .jm-stats article').filter({ hasText: 'ล้มเหลว / ไม่ทราบผล' })).toBeVisible();
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-lifecycle-states-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });

  await page.getByRole('button', { name: /ประวัติการทำงาน/ }).click();
  await expect(page.locator('app-job-monitor .jm-run .status').filter({ hasText: 'ล้มเหลว' })).toBeVisible();
  await expect(page.locator('app-job-monitor .jm-run .status').filter({ hasText: 'ไม่ทราบผล' })).toBeVisible();
  await page.locator('app-job-monitor .jm-run').filter({ hasText: 'ui-unknown-004' }).click();
  await expect(page.getByText('SYNTHETIC_UNKNOWN')).toBeVisible();
  await expect(page.getByText('ขั้นตอนถัดไป')).toBeVisible();
  await expect(page.getByText('ตรวจสอบสถานะจริงแบบอ่านอย่างเดียวก่อน ห้ามส่งคำสั่งเดิมซ้ำจนกว่าจะยืนยันผลได้')).toBeVisible();
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-unknown-next-action-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });

  await page.locator('app-job-monitor .jm-run').filter({ hasText: 'ui-failed-003' }).click();
  await expect(page.getByText('SYNTHETIC_FAILURE')).toBeVisible();
  await expect(page.getByText('ตรวจสอบรหัสผลลัพธ์และเหตุการณ์ล่าสุด แล้วตรวจสอบสถานะโปรแกรมในเครื่องก่อนสร้างคำขอใหม่ ระบบจะไม่ลองซ้ำอัตโนมัติ')).toBeVisible();
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-failed-next-action-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileDimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(mobileDimensions.content).toBeLessThanOrEqual(mobileDimensions.viewport);
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-failed-next-action-th-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('shows safe next actions and manual refresh for WinGet terminal states', async ({ page }) => {
  const timestamp = '2026-12-05T10:00:00Z';
  let refreshRequests = 0;
  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ checked_at: timestamp, jobs: [] }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => {
    refreshRequests += 1;
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        checked_at: timestamp,
        jobs: [
          { reservation_id: 'ui-install-failed-001', plan_id: 'ui-plan-failed', package_id: 'Example.Failed', package_name: 'Example Failed', version: '1.0.0', state: 'FAILED', attempts: 1, version_number: 1, result_code: 'SYNTHETIC_FAILURE', lease_expires_at: null, created_at: timestamp, updated_at: timestamp, events: [{ sequence: 1, state: 'FAILED', occurred_at: timestamp, outcome: 'denied', result_code: 'SYNTHETIC_FAILURE' }] },
          { reservation_id: 'ui-install-unknown-002', plan_id: 'ui-plan-unknown', package_id: 'Example.Unknown', package_name: 'Example Unknown', version: '2.0.0', state: 'UNKNOWN', attempts: 1, version_number: 1, result_code: 'SYNTHETIC_UNKNOWN', lease_expires_at: null, created_at: timestamp, updated_at: timestamp, events: [{ sequence: 1, state: 'UNKNOWN', occurred_at: timestamp, outcome: 'denied', result_code: 'SYNTHETIC_UNKNOWN' }] },
          { reservation_id: 'ui-install-ambiguous-003', plan_id: 'ui-plan-ambiguous', package_id: 'Example.Duplicate', package_name: 'Example Duplicate', version: '3.0.0', state: 'SUCCEEDED', attempts: 1, version_number: 1, result_code: null, lease_expires_at: null, created_at: timestamp, updated_at: timestamp, events: [{ sequence: 1, state: 'SUCCEEDED', occurred_at: timestamp, outcome: 'completed', result_code: null }] },
          { reservation_id: 'ui-install-unavailable-004', plan_id: 'ui-plan-unavailable', package_id: 'Example.Unavailable', package_name: 'Example Unavailable', version: '4.0.0', state: 'UNKNOWN', attempts: 1, version_number: 1, result_code: 'SYNTHETIC_UNAVAILABLE', lease_expires_at: null, created_at: timestamp, updated_at: timestamp, events: [{ sequence: 1, state: 'UNKNOWN', occurred_at: timestamp, outcome: 'denied', result_code: 'SYNTHETIC_UNAVAILABLE' }] },
        ],
      }),
    });
  });

  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Synthetic UI review: backend unavailable' }) }));

  let inventoryReadRequests = 0;
  let inventoryWriteRequests = 0;
  await page.route('**/api/software/uninstall/inventory', (route) => {
    if (route.request().method() !== 'GET') {
      inventoryWriteRequests += 1;
      return route.fulfill({ status: 405, contentType: 'application/json', body: JSON.stringify({ detail: 'Read-only endpoint' }) });
    }
    inventoryReadRequests += 1;
    if (inventoryReadRequests === 4) {
      return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Synthetic inventory unavailable' }) });
    }
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        candidates: [
          { candidate_id: 'ui-candidate-unknown', display_name: 'Example Unknown', package_id: 'example.unknown', installed_version: '2.0.0', publisher: 'SYNTHETIC_PRIVATE_PUBLISHER', source: 'winget', scope: null, uninstall_capable: true, evidence_status: 'CONDITIONAL', limitations: [] },
          { candidate_id: 'ui-candidate-duplicate-a', display_name: 'Example Duplicate A', package_id: 'Example.Duplicate', installed_version: '3.0.0', publisher: 'SYNTHETIC_PRIVATE_PUBLISHER', source: 'winget', scope: null, uninstall_capable: true, evidence_status: 'CONDITIONAL', limitations: [] },
          { candidate_id: 'ui-candidate-duplicate-b', display_name: 'Example Duplicate B', package_id: 'Example.Duplicate', installed_version: '3.0.1', publisher: 'SYNTHETIC_PRIVATE_PUBLISHER', source: 'winget', scope: null, uninstall_capable: true, evidence_status: 'CONDITIONAL', limitations: [] },
        ],
        read_only: true,
        completeness: 'WINGET_EXPORT_SOURCE_MATCHED_ONLY',
        limitations: [
          'WinGet export may omit installed applications that cannot be matched to a configured source.',
          'An absent candidate does not prove that an application is not installed.',
        ],
        notice: 'INVENTORY_ONLY_NO_UNINSTALL_EXECUTED',
      }),
    });
  });

  await page.goto('/');
  await page.getByRole('button', { name: /ติดตามงาน/ }).click();
  await page.locator('app-job-monitor details.jm-install-history > summary').click();
  await expect(page.getByText('Example Failed')).toBeVisible();
  await expect(page.getByText('ตรวจสอบรหัสผลลัพธ์และเหตุการณ์ล่าสุด แล้วตรวจสอบสถานะโปรแกรมในเครื่องก่อนสร้างแผนใหม่ ระบบจะไม่ลองซ้ำอัตโนมัติ')).toBeVisible();
  await expect(page.getByText('Example Unknown')).toBeVisible();
  await expect(page.locator('app-job-monitor .jm-install-item').filter({ hasText: 'Example Unknown' }).getByText('กดรีเฟรชเพื่ออ่านสถานะล่าสุด แล้วตรวจสอบรายการโปรแกรมแบบอ่านอย่างเดียว ห้ามส่งคำสั่งติดตั้งซ้ำจนกว่าจะยืนยันผลได้')).toBeVisible();
  await expect(page.locator('app-job-monitor .jm-install-item button')).toHaveCount(4);
  const unknownCard = page.locator('app-job-monitor .jm-install-item').filter({ hasText: 'Example Unknown' });
  await unknownCard.getByRole('button', { name: 'ตรวจสอบรายการ WinGet' }).click();
  await expect(unknownCard.getByText('พบ Package ID ในรายการ WinGet')).toBeVisible();
  await expect(unknownCard.getByText('เวอร์ชัน: 2.0.0')).toBeVisible();

  const failedCard = page.locator('app-job-monitor .jm-install-item').filter({ hasText: 'Example Failed' });
  await failedCard.getByRole('button', { name: 'ตรวจสอบรายการ WinGet' }).click();
  await expect(failedCard.getByText('ไม่พบรายการที่ตรงกันใน WinGet export')).toBeVisible();
  await expect(failedCard.getByText('รายการ WinGet อาจไม่ครอบคลุมทุกแอป จึงยังสรุปไม่ได้ว่าโปรแกรมไม่ได้ติดตั้ง')).toBeVisible();
  await expect(page.getByText('SYNTHETIC_PRIVATE_PUBLISHER')).toHaveCount(0);
  const ambiguousCard = page.locator('app-job-monitor .jm-install-item').filter({ hasText: 'Example Duplicate' });
  await ambiguousCard.getByRole('button', { name: 'ตรวจสอบรายการ WinGet' }).click();
  await expect(ambiguousCard.getByText('พบหลายรายการที่ตรงกัน')).toBeVisible();

  const unavailableCard = page.locator('app-job-monitor .jm-install-item').filter({ hasText: 'Example Unavailable' });
  await unavailableCard.getByRole('button', { name: 'ตรวจสอบรายการ WinGet' }).click();
  await expect(unavailableCard.getByText('อ่านรายการ WinGet ไม่สำเร็จ')).toBeVisible();

  expect(inventoryReadRequests).toBe(4);
  expect(inventoryWriteRequests).toBe(0);
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-winget-terminal-states-th-1440x900.png`,
    fullPage: true,
    animations: 'disabled',
  });
  await page.locator('app-job-monitor details.jm-install-history .jm-refresh').click();
  await expect.poll(() => refreshRequests).toBeGreaterThanOrEqual(2);
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileDimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(mobileDimensions.content).toBeLessThanOrEqual(mobileDimensions.viewport);
  const connectionBadgeHeight = await page.locator('app-job-monitor details.jm-install-history .jm-install-actions b').evaluate((node) => node.getBoundingClientRect().height);
  expect(connectionBadgeHeight).toBeLessThanOrEqual(28);
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-winget-terminal-states-th-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
  await page.setViewportSize({ width: 320, height: 800 });
  const narrowDimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(narrowDimensions.content).toBeLessThanOrEqual(narrowDimensions.viewport);
  const refreshTargetHeights = await page.locator('app-job-monitor .jm-refresh').evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().height));
  expect(refreshTargetHeights.length).toBeGreaterThanOrEqual(2);
  expect(refreshTargetHeights.every((height) => height >= 44)).toBe(true);
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-winget-terminal-states-th-320x800.png`,
    fullPage: true,
    animations: 'disabled',
  });

  const reconcileTargetHeights = await page.locator('app-job-monitor .jm-reconcile-button').evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().height));
  expect(reconcileTargetHeights.length).toBe(4);
  expect(reconcileTargetHeights.every((height) => height >= 44)).toBe(true);
  const warningContrast = await page.locator('app-job-monitor .jm-next-action--warning p').first().evaluate((node) => {
    const luminance = (color: string) => {
      const values = color.match(/[0-9.]+/g)?.slice(0, 3).map(Number);
      if (!values || values.length !== 3) throw new Error(`Unable to parse color: ${color}`);
      const channel = (value: number) => {
        const normalized = value / 255;
        return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
      };
      return values.map(channel).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    };
    const foreground = getComputedStyle(node).color;
    const background = getComputedStyle(node.parentElement as HTMLElement).backgroundColor;
    const [light, dark] = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
    return (light + 0.05) / (dark + 0.05);
  });
  expect(warningContrast).toBeGreaterThanOrEqual(4.5);
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-reconciliation-th-320x800.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('keeps navigation and page layouts usable at 320px, tablet, and desktop widths', async ({ page }) => {
  await page.goto('/');
  for (const width of [320, 375, 390, 768, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      content: document.documentElement.scrollWidth,
    }));
    expect(dimensions.content, `horizontal overflow at ${width}px`).toBeLessThanOrEqual(dimensions.viewport);
    await expect(page.getByRole('navigation', { name: 'นำทาง' })).toBeVisible();
    await expect(page.getByRole('button', { name: /ติดตามงาน/ })).toBeVisible();
    if (width === 768) {
      await page.screenshot({
        path: `${screenshotDirectory}/dashboard-th-768x900.png`,
        fullPage: true,
        animations: 'disabled',
      });
    }
  }
});

test('captures the dark appearance without clipping the primary navigation', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'คุยกับ Agent' })).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'นำทาง' })).toBeVisible();
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
  await page.screenshot({
    path: `${screenshotDirectory}/dashboard-dark-th-390x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
});


test('meets AA contrast for shared muted text and keeps a high-contrast focus indicator', async ({ page }) => {
  const contrastRatio = async (selector: string) => page.locator(selector).first().evaluate((node) => {
    const channel = (value: number) => {
      const normalized = value / 255;
      return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
    };
    const luminance = (color: string) => {
      const values = color.match(/[0-9.]+/g)?.slice(0, 3).map(Number);
      if (!values || values.length !== 3) throw new Error(`Unable to parse color: ${color}`);
      return values.map(channel).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    };
    const foreground = getComputedStyle(node).color;
    let ancestor: HTMLElement | null = node as HTMLElement;
    let background = 'rgba(0, 0, 0, 0)';
    while (ancestor && (background === 'rgba(0, 0, 0, 0)' || background === 'transparent')) {
      background = getComputedStyle(ancestor).backgroundColor;
      if (background === 'rgba(0, 0, 0, 0)' || background === 'transparent') ancestor = ancestor.parentElement;
    }
    const [light, dark] = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
    return (light + 0.05) / (dark + 0.05);
  });

  await page.goto('/');
  const helper = page.locator('main.app-frame .page-footer').first();
  await expect(helper).toBeVisible();
  expect(await contrastRatio('main.app-frame .page-footer')).toBeGreaterThanOrEqual(4.5);

  const navigation = page.getByRole('button', { name: /ติดตามงาน/ });
  await navigation.focus();
  const ring = await navigation.evaluate((node) => {
    const style = getComputedStyle(node);
    const tokenProbe = document.createElement('span');
    tokenProbe.style.color = 'var(--focus-ring)';
    document.body.append(tokenProbe);
    const expectedColor = getComputedStyle(tokenProbe).color;
    tokenProbe.remove();
    return {
      color: style.outlineColor,
      expectedColor,
      width: Number.parseFloat(style.outlineWidth),
      style: style.outlineStyle,
    };
  });
  expect(ring.style).not.toBe('none');
  expect(ring.width).toBeGreaterThanOrEqual(3);
  expect(ring.color).toBe(ring.expectedColor);
});


test('uses an accessible mobile navigation drawer at narrow widths', async ({ page }) => {
  await page.goto('/');
  for (const width of [320, 360, 390]) {
    await page.evaluate(() => localStorage.setItem('ai-agent-pc-automation.sidebar-collapsed', 'true'));
    await page.setViewportSize({ width, height: 844 });
    await page.reload();
    const toggle = page.locator('.mobile-nav-toggle');
    await expect(toggle).toBeVisible();
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await toggle.click();

    const navigation = page.getByRole('navigation', { name: 'นำทาง' });
    await expect(navigation).toBeVisible();
    const items = navigation.locator('.rail-link');
    await expect(items).toHaveCount(6);
    await expect(navigation.locator('.rail-label-full').first()).toBeVisible();
    await expect(page.locator('.rail-profile-copy')).toBeVisible();
    await page.screenshot({
      path: `${screenshotDirectory}/sidebar-mobile-drawer-${width}x844.png`,
      fullPage: true,
      animations: 'disabled',
    });
    const metrics = await navigation.evaluate((element) => ({
      width: element.getBoundingClientRect().width,
      scrollWidth: element.scrollWidth,
      heights: Array.from(element.querySelectorAll<HTMLElement>('.rail-link')).map((link) => link.getBoundingClientRect().height),
      flexDirection: getComputedStyle(element.querySelector<HTMLElement>('.rail-link')!).flexDirection,
    }));
    expect(metrics.scrollWidth).toBeLessThanOrEqual(Math.ceil(metrics.width));
    const documentWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(documentWidth).toBeLessThanOrEqual(width);
    expect(metrics.heights.every((height) => height >= 44)).toBe(true);
    expect(metrics.flexDirection).toBe('row');
    await expect(page.locator('.rail-profile-menu')).toBeVisible();
    const railBounds = await page.locator('.side-rail').boundingBox();
    const profileBounds = await page.locator('.rail-bottom').boundingBox();
    expect(railBounds).not.toBeNull();
    expect(profileBounds).not.toBeNull();
    expect(railBounds!.y + railBounds!.height - (profileBounds!.y + profileBounds!.height)).toBeLessThanOrEqual(24);
    await expect(page.locator('main.app-frame')).toHaveClass(/mobile-nav-open/);
    await page.locator('.rail-backdrop').click({ position: { x: width - 8, y: 40 } });
    await expect(page.locator('main.app-frame')).not.toHaveClass(/mobile-nav-open/);
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  }
});

test('restores keyboard focus to the mobile navigation toggle when the drawer closes', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  const toggle = page.locator('.mobile-nav-toggle');
  await expect(toggle).toBeVisible();

  await toggle.click();
  await expect(page.getByRole('navigation', { name: 'นำทาง' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('main.app-frame')).not.toHaveClass(/mobile-nav-open/);
  await expect(toggle).toBeFocused();

  await toggle.click();
  await page.getByRole('button', { name: 'ติดตามงาน' }).click();
  await expect(page.locator('main.app-frame')).not.toHaveClass(/mobile-nav-open/);
  await expect(toggle).toBeFocused();
});

test('keeps Job Monitor controls readable and usable at 320px and 390px', async ({ page }) => {
  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ checked_at: '2026-12-11T00:00:00Z', jobs: [] }),
  }));
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Synthetic UI review: unavailable' }),
  }));
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Synthetic UI review: unavailable' }) }));
  await page.goto('/');
  await page.getByRole('button', { name: 'ติดตามงาน' }).click();
  await expect(page.getByRole('heading', { name: 'ติดตามการทำงาน' })).toBeVisible();

  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 844 });
    const viewport = await page.evaluate(() => ({
      width: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth,
    }));
    expect(viewport.scrollWidth).toBeLessThanOrEqual(viewport.width);
    const refreshButtons = page.locator('app-job-monitor .jm-refresh');
    await expect(refreshButtons).toHaveCount(3);
    for (const button of await refreshButtons.all()) {
      expect(await button.evaluate((element) => element.getBoundingClientRect().height)).toBeGreaterThanOrEqual(44);
    }
    await expect(page.locator('app-job-monitor .jm-stats article')).toHaveCount(5);
    await expect(page.locator('app-job-monitor .jm-stat-card--total strong')).toHaveText('0');
    await page.screenshot({
      path: `${screenshotDirectory}/job-monitor-mobile-${width}x844.png`,
      fullPage: true,
      animations: 'disabled',
    });
  }
});


test('keeps Job Monitor secondary content readable on narrow screens', async ({ page }) => {
  await page.route('**/api/chat/**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ messages: [] }),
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

  await page.setViewportSize({ width: 320, height: 844 });
  await page.goto('/');
  const mobileNavToggle = page.locator('.mobile-nav-toggle');
  await expect(mobileNavToggle).toBeVisible();
  await mobileNavToggle.click();
  await expect(page.getByRole('navigation', { name: 'นำทาง' })).toBeVisible();
  await page.getByRole('button', { name: 'ติดตามงาน' }).click();
  const installHistory = page.locator('details.jm-install-history');
  const installSummary = page.locator('.jm-install-summary');
  await expect(installHistory).toBeVisible();
  await expect(installHistory).not.toHaveAttribute('open', '');
  await expect(installSummary).toContainText('งานติดตั้ง WinGet');
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-compact-320x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
  await installSummary.click();
  await expect(installHistory).toHaveAttribute('open', '');
  const readableText = [
    page.locator('.jm-stats .jm-stat-card small').first(),
    page.locator('.jm-stats .jm-stat-card span').first(),
    page.locator('.jm-install-summary span'),
    page.locator('.jm-install-content > header span'),
  ];
  for (const element of readableText) {
    await expect(element).toBeVisible();
    const fontSize = await element.evaluate((node) => Number.parseFloat(getComputedStyle(node).fontSize));
    expect(fontSize, 'essential Job Monitor text should not fall below 12 CSS pixels').toBeGreaterThanOrEqual(12);
  }
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
  await page.screenshot({
    path: `${screenshotDirectory}/job-monitor-readable-320x844.png`,
    fullPage: true,
    animations: 'disabled',
  });
});

test('captures System theme resolution across all in-scope primary screens', async ({ page }) => {
  await page.route('**/api/chat/**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ messages: [] }),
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
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ jobs: [] }) }));
  await page.route('**/api/software/uninstall/inventory', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      candidates: [{
        candidate_id: 'ui-review-system-theme',
        display_name: 'Sample Development Tool',
        package_id: 'Example.SampleTool',
        installed_version: '1.2.3',
        publisher: null,
        source: 'winget',
        scope: 'user',
        uninstall_capable: true,
        evidence_status: 'CONDITIONAL',
        limitations: ['Synthetic UI review fixture'],
      }],
      read_only: true,
      completeness: 'WINGET_EXPORT_SOURCE_MATCHED_ONLY',
      limitations: ['Synthetic UI review fixture; no machine inventory is queried.'],
      notice: 'INVENTORY_ONLY_NO_UNINSTALL_EXECUTED',
    }),
  }));

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.addInitScript(() => {
    localStorage.setItem('ai-agent-pc-automation.theme', 'system');
  });
  for (const theme of ['dark', 'light'] as const) {
    await page.emulateMedia({ colorScheme: theme });
    await page.goto('/');
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await page.screenshot({
      path: `${screenshotDirectory}/system-${theme}-chat-1440x900.png`,
      fullPage: true,
      animations: 'disabled',
    });

    await page.getByRole('button', { name: /ติดตามงาน/ }).click();
    await expect(page.getByRole('heading', { name: 'ติดตามการทำงาน' })).toBeVisible();
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await page.screenshot({
      path: `${screenshotDirectory}/system-${theme}-job-monitor-1440x900.png`,
      fullPage: true,
      animations: 'disabled',
    });

    await page.getByRole('button', { name: /ถอนโปรแกรม/ }).click();
    await expect(page.getByRole('heading', { name: 'ถอนการติดตั้งโปรแกรม' })).toBeVisible();
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await page.screenshot({
      path: `${screenshotDirectory}/system-${theme}-uninstall-1440x900.png`,
      fullPage: true,
      animations: 'disabled',
    });

    await page.locator('.rail-nav a[href="#provider-settings"]').click();
    await expect(page.getByRole('heading', { name: 'การตั้งค่า' })).toBeVisible();
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await page.screenshot({
      path: `${screenshotDirectory}/system-${theme}-settings-1440x900.png`,
      fullPage: true,
      animations: 'disabled',
    });
  }
});

test('supports keyboard traversal of primary navigation and exposes the active destination accessibly', async ({ page }) => {
  await page.route('**/api/chat/**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ messages: [] }),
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
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ jobs: [] }) }));

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  const navigation = page.getByRole('navigation', { name: 'นำทาง' });
  await expect(navigation).toBeVisible();
  const items = navigation.locator('.rail-link');
  await expect(items).toHaveCount(6);

  for (const item of await items.all()) {
    await expect(item).toHaveAttribute('aria-label', /.+/);
  }

  // Verify sequential keyboard traversal instead of relying on a static focus screenshot.
  await items.nth(0).focus();
  await expect(items.nth(0)).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(items.nth(1)).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(items.nth(2)).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(items.nth(3)).toBeFocused();
  await page.keyboard.press('Enter');

  await expect(page.getByRole('heading', { name: 'ติดตามการทำงาน' })).toBeVisible();
  await expect(items.nth(3)).toHaveAttribute('aria-current', 'page');
  await expect(items.nth(0)).not.toHaveAttribute('aria-current', 'page');
});



test('captures the persistent local Invoice Reader folder settings and scan results', async ({ page }) => {
  await page.route('**/api/tax/invoices/folder-settings', (route) => {
    if (route.request().method() === 'GET') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ configured: false, folder_name: null, recursive: false }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ configured: true, folder_name: 'Invoices', recursive: false }),
    });
  });
  await page.route('**/api/tax/invoices/folder-picker', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      selection_id: 'opaque-one-time-selection-id-1234567890',
      folder_name: 'Invoices',
    }),
  }));
  await page.route('**/api/tax/invoices/folder-scan-jobs', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ job_id: 'synthetic-invoice-scan-job-0000000000000001' }),
  }));
  await page.route('**/api/tax/invoices/folder-scan-jobs/synthetic-invoice-scan-job-0000000000000001', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      job_id: 'synthetic-invoice-scan-job-0000000000000001',
      status: 'completed',
      phase: 'completed',
      processed: 1,
      total: 1,
      percent: 100,
      files_seen: 1,
      limit_reached: false,
      counts: { needs_review: 1 },
      error_code: null,
      entries: [{
        filename: 'invoice-001.pdf',
        state: 'needs_review',
        content_sha256: 'a'.repeat(64),
        document_kind: 'full_tax_invoice',
        extraction_path: 'pdf_text',
        issues: ['missing_issue_date'],
        fields: [
          { field_name: 'issuer_name', raw_value: 'Example Seller Co., Ltd.', normalized_value: 'Example Seller Co., Ltd.', confidence: 0.98, page_number: 1, source_text: 'Seller Example Seller Co., Ltd.', region: null },
          { field_name: 'issuer_tax_id', raw_value: '0105561012345', normalized_value: '0105561012345', confidence: 0.99, page_number: 1, source_text: 'Tax ID 0105561012345', region: null },
          { field_name: 'issuer_branch', raw_value: 'สำนักงานใหญ่', normalized_value: 'สำนักงานใหญ่', confidence: 0.97, page_number: 1, source_text: 'สำนักงานใหญ่', region: null },
          { field_name: 'recipient_name', raw_value: 'My Company Co., Ltd.', normalized_value: 'My Company Co., Ltd.', confidence: 0.98, page_number: 1, source_text: 'Buyer My Company Co., Ltd.', region: null },
          { field_name: 'recipient_tax_id', raw_value: '0105551234567', normalized_value: '0105551234567', confidence: 0.99, page_number: 1, source_text: 'Tax ID 0105551234567', region: null },
          { field_name: 'recipient_branch', raw_value: 'สำนักงานใหญ่', normalized_value: 'สำนักงานใหญ่', confidence: 0.97, page_number: 1, source_text: 'สำนักงานใหญ่', region: null },
        ],
        error_code: null,
      }],
    }),
  }));
  await page.route('**/api/tax/invoices/company-identity', (route) => {
    if (route.request().method() === 'GET') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: 'null' });
    }
    const identity = route.request().postDataJSON();
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(identity) });
  });
  await page.route('**/api/tax/invoices/reviews', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify([]),
  }));

  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await page.goto('/');
    if (viewport.width < 821) await page.locator('.mobile-nav-toggle').click();
    await page.getByRole('button', { name: 'Invoice Reader' }).click();

    await expect(page.getByRole('heading', { name: 'นำเข้าใบกำกับภาษี' })).toBeVisible();
    await expect(page.getByText('LOCAL ONLY')).toBeVisible();
    await expect(page.getByText('Manual Scan เท่านั้น · Auto Watch ปิดอยู่')).toBeVisible();
    await expect(page.getByText('ยังไม่ได้ตั้งค่าโฟลเดอร์')).toBeVisible();

    await page.getByRole('button', { name: 'เลือกโฟลเดอร์' }).click();
    await expect(page.getByText('Invoices', { exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'บันทึกการตั้งค่า' }).click();
    await expect(page.getByText('บันทึกการตั้งค่าโฟลเดอร์ไว้ในเครื่องแล้ว')).toBeVisible();
    await page.getByRole('button', { name: 'สแกนโฟลเดอร์' }).click();
    // A successful scan with unconfirmed company identity intentionally opens the identity step.
    await expect(page.getByRole('heading', { name: 'ยืนยันบริษัทและสาขาของคุณ' })).toBeVisible();

    const layout = await page.locator('app-invoice-folder-settings').evaluate((host) => {
      const main = document.querySelector<HTMLElement>('.main-column');
      const rect = host.getBoundingClientRect();
      return {
        hostWidth: rect.width,
        mainWidth: main?.clientWidth ?? 0,
        hostHeight: rect.height,
        documentWidth: document.documentElement.scrollWidth,
        viewportWidth: document.documentElement.clientWidth,
      };
    });
    expect(layout.hostWidth).toBeGreaterThan(layout.mainWidth * 0.9);
    expect(layout.hostHeight).toBeGreaterThan(0);
    expect(layout.documentWidth).toBeLessThanOrEqual(layout.viewportWidth);

    const tabs = page.getByRole('navigation', { name: 'Invoice workspace sections' });
    await expect(tabs).toBeVisible();
    const tabLayout = await tabs.evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
      height: element.getBoundingClientRect().height,
      buttonCount: element.querySelectorAll('button').length,
    }));
    expect(tabLayout.buttonCount).toBe(5);
    expect(tabLayout.height).toBeLessThan(70);
    expect(tabLayout.scrollWidth).toBeGreaterThanOrEqual(tabLayout.clientWidth);

    await expect(page.locator('.invoice-company-choice').filter({ hasText: 'My Company Co., Ltd.' })).toBeVisible();
    await page.screenshot({
      path: `${screenshotDirectory}/invoice-reader-local-folder-${viewport.width}x${viewport.height}.png`,
      fullPage: true,
      animations: 'disabled',
    });

    // The scan results live in the overview tab; identity confirmation is a separate step.
    await tabs.getByRole('button', { name: /ภาพรวม/ }).click();
    await expect(page.getByText('invoice-001.pdf')).toBeVisible();
    await expect(page.getByText('needs_review')).toBeVisible();
    await page.screenshot({
      path: `${screenshotDirectory}/invoice-reader-scan-results-${viewport.width}x${viewport.height}.png`,
      fullPage: true,
      animations: 'disabled',
    });

    await tabs.getByRole('button', { name: 'ยืนยันกิจการ' }).click();
    await expect(page.getByRole('heading', { name: 'ยืนยันบริษัทและสาขาของคุณ' })).toBeVisible();
    const confirm = page.getByRole('button', { name: /ยืนยันบริษัทและสาขานี้/ });
    await expect(confirm).toBeDisabled();
    const invalidCompany = page.getByRole('button', { name: /Example Seller Co/ });
    await invalidCompany.click();
    await expect(invalidCompany).toContainText('เลขตรวจสอบไม่ถูกต้อง');
    await expect(confirm).toBeDisabled();
    const ownCompany = page.getByRole('button', { name: /My Company Co\., Ltd\./ });
    await expect(ownCompany).toContainText('สำนักงานใหญ่');
    await expect(ownCompany).toContainText('เลขผู้เสียภาษี');
    await ownCompany.click();
    await expect(confirm).toBeEnabled();
    await confirm.click();
    await expect(page.getByText('ยืนยันบริษัทและสาขาแล้ว ระบบจะใช้เลขผู้เสียภาษีนี้จำแนกเอกสาร')).toBeVisible();
    await expect(page.getByText(/ภาษีซื้อ · เป็นของบริษัท/)).toBeVisible();
    await page.screenshot({
      path: `${screenshotDirectory}/invoice-company-confirmed-${viewport.width}x${viewport.height}.png`,
      fullPage: true,
      animations: 'disabled',
    });
  }
});


test('exercises the Invoice Reader review, original preview, exports, and scoped cleanup on desktop and mobile', async ({ page }) => {
  const attemptId = 'ui-tax-attempt-0000000000000001';
  const contentSha = 'b'.repeat(64);
  const review = {
    source_file_id: 'ui-tax-source-0001',
    attempt_id: attemptId,
    filename: 'invoice-review-001.pdf',
    content_sha256: contentSha,
    created_at: '2027-01-02T00:00:00Z',
    payload: {
      document_kind: 'simplified_tax_invoice',
      extraction_path: 'pdf_text',
      issues: ['invalid_issuer_tax_id'],
      fields: [{
        field_name: 'issuer_tax_id',
        raw_value: '0105561012345',
        normalized_value: '0105561012345',
        confidence: 0.99,
        page_number: 1,
        source_text: 'เลขประจำตัวผู้เสียภาษี 0105561012345',
        region: null,
      }],
      reader_version: 'ui-test',
      schema_version: '1',
      normalizer_version: '1',
      processed_at: '2027-01-02T00:00:00Z',
    },
    status: 'NEEDS_REVIEW',
    events: [],
  };
  let currentReview = review;
  let cleanupDeleted = false;
  let reportRequest: unknown;
  let cleanupRequest: unknown;

  await page.route('**/api/tax/invoices/folder-settings', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ configured: true, folder_name: 'Invoices', recursive: false }),
  }));
  await page.route('**/api/tax/invoices/company-identity', (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: 'null',
  }));
  await page.route('**/api/tax/invoices/cleanup/scopes', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify(cleanupDeleted
      ? { imports: [], periods: [], companies: [], unassigned: [] }
      : {
          imports: [{ import_id: 'ui-import-0001', created_at: '2027-01-02T00:00:00Z', documents: 1 }],
          periods: [{ period_id: '2027-01', documents: 1 }],
          companies: [{ company_id: 'ui-company-0001', documents: 1 }],
          unassigned: [],
        }),
  }));
  await page.route('**/api/tax/invoices/reviews', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify(cleanupDeleted ? [] : [currentReview]),
  }));
  await page.route('**/api/tax/invoices/folder-scan-jobs', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ job_id: 'ui-tax-scan-job-0001' }),
  }));
  await page.route('**/api/tax/invoices/folder-scan-jobs/ui-tax-scan-job-0001', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({
      job_id: 'ui-tax-scan-job-0001', status: 'completed', phase: 'completed',
      processed: 1, total: 1, percent: 100, files_seen: 1,
      limit_reached: false, counts: { needs_review: 1 }, error_code: null,
      entries: [{
        filename: 'invoice-review-001.pdf', state: 'needs_review',
        content_sha256: contentSha, document_kind: 'simplified_tax_invoice',
        extraction_path: 'pdf_text', issues: ['invalid_issuer_tax_id'], fields: [],
        error_code: null, attempt_id: attemptId, review_status: 'NEEDS_REVIEW',
      }],
    }),
  }));
  await page.route(new RegExp('/api/tax/invoices/reviews/[^/]+/preview$'), (route) => route.fulfill({
    status: 200, contentType: 'application/pdf', body: '%PDF-1.4 synthetic preview',
  }));
  await page.route('**/api/tax/invoices/reviews/action', async (route) => {
    const action = route.request().postDataJSON() as { action: string; field_name?: string; corrected_value?: string };
    currentReview = {
      ...currentReview,
      status: action.action === 'accept' ? 'ACCEPTED' : currentReview.status,
      events: [...currentReview.events, {
        event_id: `ui-event-${currentReview.events.length + 1}`,
        action: action.action,
        field_name: action.field_name ?? null,
        corrected_value: action.corrected_value ?? null,
        reason_code: action.action === 'accept' ? 'verified_against_source' : 'ocr_transcription_error',
        reviewer_id: 'ui-reviewer',
        created_at: '2027-01-02T00:01:00Z',
      }],
    };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(currentReview) });
  });
  await page.route('**/api/tax/invoices/report.xlsx', async (route) => {
    reportRequest = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      body: 'synthetic-xlsx',
    });
  });
  await page.route('**/api/tax/invoices/cleanup/preview', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({
      scope_type: 'import', scope_id: 'ui-import-0001', documents: 1,
      review: { snapshots: 1, review_events: 1 },
      permanent: true, original_files_retained: true,
    }),
  }));
  await page.route('**/api/tax/invoices/imported-data', async (route) => {
    cleanupRequest = route.request().postDataJSON();
    cleanupDeleted = true;
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ deleted: true }) });
  });

  page.on('dialog', (dialog) => { void dialog.accept(); });

  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    cleanupDeleted = false;
    currentReview = { ...review, events: [] };
    reportRequest = undefined;
    cleanupRequest = undefined;
    await page.setViewportSize(viewport);
    await page.goto('/');
    if (viewport.width < 821) await page.locator('.mobile-nav-toggle').click();
    await page.getByRole('button', { name: 'Invoice Reader' }).click();

    const tabs = page.getByRole('navigation', { name: 'Invoice workspace sections' });
    await page.getByRole('button', { name: 'สแกนโฟลเดอร์' }).click();
    await expect(page.getByRole('heading', { name: 'ผลการสแกน' })).toBeVisible();
    await expect(page.getByText('invoice-review-001.pdf')).toBeVisible();

    await tabs.getByRole('button', { name: /คิวตรวจ/ }).click();
    const reviewCard = page.locator('.invoice-review-list li').filter({ hasText: 'invoice-review-001.pdf' });
    await expect(reviewCard).toBeVisible();
    await expect(reviewCard).toContainText('invalid_issuer_tax_id');
    await expect(reviewCard).toContainText('0105561012345');

    const previewUrl = `/api/tax/invoices/reviews/${attemptId}/preview`;
    const popupPromise = page.waitForEvent('popup');
    const previewResponsePromise = page.waitForResponse(response => response.url().includes(previewUrl));
    await reviewCard.getByRole('button', { name: 'ดูเอกสารต้นฉบับ' }).click();
    const preview = await popupPromise;
    const previewResponse = await previewResponsePromise;
    expect(previewResponse.status()).toBe(200);
    await expect.poll(() => preview.url()).toContain(previewUrl);

    const correction = reviewCard.getByRole('textbox', { name: 'แก้ไขค่า issuer_tax_id' });
    await correction.fill('0105561012346');
    await reviewCard.getByRole('button', { name: 'บันทึกการแก้ไข' }).click();
    await expect(reviewCard).toContainText('0105561012346');
    await expect(page.locator('.invoice-feedback')).toContainText('บันทึกการตรวจพร้อมประวัติผู้ตรวจแล้ว');

    await reviewCard.getByRole('button', { name: 'ยืนยันว่าตรวจแล้ว' }).click();
    await page.getByRole('button', { name: 'ดูเอกสารทั้งหมด' }).click();
    await expect(reviewCard.locator('.invoice-state')).toContainText('ACCEPTED');

    await tabs.getByRole('button', { name: /รายงาน/ }).click();
    const downloadPromise = page.waitForEvent('download');
    await page.getByRole('button', { name: 'ดาวน์โหลดรายงานภาษี (Excel)' }).click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toBe('tax-invoice-report-draft.xlsx');
    expect(reportRequest).toEqual({ entries: [{ attempt_id: attemptId, content_sha256: contentSha }] });

    await tabs.getByRole('button', { name: 'โฟลเดอร์และสแกน' }).click();
    await expect(page.getByRole('heading', { name: 'จัดการข้อมูลที่ Import' })).toBeVisible();
    await page.getByRole('button', { name: 'ตรวจสอบผลกระทบ' }).click();
    await expect(page.getByText(/เอกสาร: 1/)).toBeVisible();
    await page.getByRole('button', { name: 'ยืนยันลบถาวร' }).click();
    await expect(page.getByText('ลบข้อมูลที่เลือกถาวรแล้ว ไฟล์ต้นฉบับยังอยู่ สามารถสแกนโฟลเดอร์เพื่ออ่านใหม่ได้')).toBeVisible();
    expect(cleanupRequest).toMatchObject({
      scope_type: 'import', scope_id: 'ui-import-0001',
      expected_documents: 1, expected_snapshots: 1, expected_review_events: 1,
    });
    await expect(page.locator('.invoice-folder-copy')).toContainText('Invoices');

    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      content: document.documentElement.scrollWidth,
    }));
    expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
    await page.screenshot({
      path: `${screenshotDirectory}/invoice-reader-review-cleanup-${viewport.width}x${viewport.height}.png`,
      fullPage: true, animations: 'disabled',
    });
  }
});
), (route) => route.fulfill({
    status: 200, contentType: 'application/pdf', body: '%PDF-1.4 synthetic preview',
  }));
  await page.route('**/api/tax/invoices/reviews/action', async (route) => {
    const action = route.request().postDataJSON() as { action: string; field_name?: string; corrected_value?: string };
    currentReview = {
      ...currentReview,
      status: action.action === 'accept' ? 'ACCEPTED' : currentReview.status,
      events: [...currentReview.events, {
        event_id: `ui-event-${currentReview.events.length + 1}`,
        action: action.action,
        field_name: action.field_name ?? null,
        corrected_value: action.corrected_value ?? null,
        reason_code: action.action === 'accept' ? 'verified_against_source' : 'ocr_transcription_error',
        reviewer_id: 'ui-reviewer',
        created_at: '2027-01-02T00:01:00Z',
      }],
    };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(currentReview) });
  });
  await page.route('**/api/tax/invoices/report.xlsx', async (route) => {
    reportRequest = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      body: 'synthetic-xlsx',
    });
  });
  await page.route('**/api/tax/invoices/cleanup/preview', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({
      scope_type: 'import', scope_id: 'ui-import-0001', documents: 1,
      review: { snapshots: 1, review_events: 1 },
      permanent: true, original_files_retained: true,
    }),
  }));
  await page.route('**/api/tax/invoices/imported-data', async (route) => {
    cleanupRequest = route.request().postDataJSON();
    cleanupDeleted = true;
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ deleted: true }) });
  });

  page.on('dialog', (dialog) => { void dialog.accept(); });

  for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    cleanupDeleted = false;
    currentReview = { ...review, events: [] };
    reportRequest = undefined;
    cleanupRequest = undefined;
    await page.setViewportSize(viewport);
    await page.goto('/');
    if (viewport.width < 821) await page.locator('.mobile-nav-toggle').click();
    await page.getByRole('button', { name: 'Invoice Reader' }).click();

    const tabs = page.getByRole('navigation', { name: 'Invoice workspace sections' });
    await page.getByRole('button', { name: 'สแกนโฟลเดอร์' }).click();
    await expect(page.getByRole('heading', { name: 'ผลการสแกน' })).toBeVisible();
    await expect(page.getByText('invoice-review-001.pdf')).toBeVisible();

    await tabs.getByRole('button', { name: /คิวตรวจ/ }).click();
    const reviewCard = page.locator('.invoice-review-list li').filter({ hasText: 'invoice-review-001.pdf' });
    await expect(reviewCard).toBeVisible();
    await expect(reviewCard).toContainText('invalid_issuer_tax_id');
    await expect(reviewCard).toContainText('0105561012345');

    const previewUrl = `/api/tax/invoices/reviews/${attemptId}/preview`;
    const popupPromise = page.waitForEvent('popup');
    const previewResponsePromise = page.waitForResponse(response => response.url().includes(previewUrl));
    await reviewCard.getByRole('button', { name: 'ดูเอกสารต้นฉบับ' }).click();
    const preview = await popupPromise;
    const previewResponse = await previewResponsePromise;
    expect(previewResponse.status()).toBe(200);
    await expect.poll(() => preview.url()).toContain(previewUrl);

    const correction = reviewCard.getByRole('textbox', { name: 'แก้ไขค่า issuer_tax_id' });
    await correction.fill('0105561012346');
    await reviewCard.getByRole('button', { name: 'บันทึกการแก้ไข' }).click();
    await expect(reviewCard).toContainText('0105561012346');
    await expect(page.locator('.invoice-feedback')).toContainText('บันทึกการตรวจพร้อมประวัติผู้ตรวจแล้ว');

    await reviewCard.getByRole('button', { name: 'ยืนยันว่าตรวจแล้ว' }).click();
    await page.getByRole('button', { name: 'ดูเอกสารทั้งหมด' }).click();
    await expect(reviewCard.locator('.invoice-state')).toContainText('ACCEPTED');

    await tabs.getByRole('button', { name: /รายงาน/ }).click();
    const downloadPromise = page.waitForEvent('download');
    await page.getByRole('button', { name: 'ดาวน์โหลดรายงานภาษี (Excel)' }).click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toBe('tax-invoice-report-draft.xlsx');
    expect(reportRequest).toEqual({ entries: [{ attempt_id: attemptId, content_sha256: contentSha }] });

    await tabs.getByRole('button', { name: 'โฟลเดอร์และสแกน' }).click();
    await expect(page.getByRole('heading', { name: 'จัดการข้อมูลที่ Import' })).toBeVisible();
    await page.getByRole('button', { name: 'ตรวจสอบผลกระทบ' }).click();
    await expect(page.getByText(/เอกสาร: 1/)).toBeVisible();
    await page.getByRole('button', { name: 'ยืนยันลบถาวร' }).click();
    await expect(page.getByText('ลบข้อมูลที่เลือกถาวรแล้ว ไฟล์ต้นฉบับยังอยู่ สามารถสแกนโฟลเดอร์เพื่ออ่านใหม่ได้')).toBeVisible();
    expect(cleanupRequest).toMatchObject({
      scope_type: 'import', scope_id: 'ui-import-0001',
      expected_documents: 1, expected_snapshots: 1, expected_review_events: 1,
    });
    await expect(page.locator('.invoice-folder-copy')).toContainText('Invoices');

    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      content: document.documentElement.scrollWidth,
    }));
    expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
    await page.screenshot({
      path: `${screenshotDirectory}/invoice-reader-review-cleanup-${viewport.width}x${viewport.height}.png`,
      fullPage: true, animations: 'disabled',
    });
  }
});
