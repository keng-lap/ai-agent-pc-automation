import { expect, test } from '@playwright/test';

const geminiStatus = {
  configured: false,
  model: 'gemini-3.1-flash-lite',
  models: ['gemini-3.1-flash-lite', 'gemini-3.5-flash-lite'],
};

async function openSettings(page: import('@playwright/test').Page) {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByRole('link', { name: 'ตั้งค่า Gemini' }).click();
  await expect(page.locator('#settings-center')).toBeVisible();
}

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/session', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ enabled: false, authenticated: false, authenticator_enrolled: false }),
  }));
  await page.route('**/api/settings/gemini', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(geminiStatus),
  }));
});

test('Settings: theme preference is keyboard accessible and System follows Windows changes', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await page.goto('/');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');

  await openSettings(page);
  const group = page.getByRole('group', { name: 'เลือกธีม' });
  const dark = group.getByRole('button', { name: 'มืด' });
  const light = group.getByRole('button', { name: 'สว่าง' });
  const system = group.getByRole('button', { name: 'ตามระบบ' });

  await expect(dark).toHaveAttribute('aria-pressed', 'true');
  await system.focus();
  await page.keyboard.press('Enter');
  await expect(system).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.locator('.theme-current-state')).toHaveText('กำลังใช้ธีมตามการตั้งค่า Windows');

  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await openSettings(page);
  await expect(system).toHaveAttribute('aria-pressed', 'true');

  await light.click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
});

test('Settings: tests a changed Gemini model and saves the API key only after success', async ({ page }) => {
  let testedPayload: Record<string, unknown> | undefined;
  let savedPayload: Record<string, unknown> | undefined;

  await page.route('**/api/settings/gemini/test', async (route) => {
    testedPayload = route.request().postDataJSON() as Record<string, unknown>;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ connected: true, model: testedPayload['model'] }),
    });
  });
  await page.route('**/api/settings/gemini', async (route) => {
    if (route.request().method() === 'PUT') {
      savedPayload = route.request().postDataJSON() as Record<string, unknown>;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ configured: true, model: savedPayload['model'], models: geminiStatus.models }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(geminiStatus),
    });
  });

  await openSettings(page);
  await page.getByRole('button', { name: 'ตั้งค่า Gemini' }).click();
  await page.locator('#gemini-model').selectOption('gemini-3.5-flash-lite');
  await page.locator('#gemini-key').fill('test-key-not-a-real-secret');

  const save = page.getByRole('button', { name: 'บันทึก Model และ Key' });
  await expect(save).toBeDisabled();
  await page.getByRole('button', { name: 'ทดสอบ Model ที่เลือก' }).click();
  await expect(page.getByRole('status')).toContainText('ทดสอบ gemini-3.5-flash-lite ผ่านแล้ว');
  await expect(save).toBeEnabled();
  await save.click();

  await expect(page.getByRole('status')).toContainText('บันทึก Model สำเร็จ');
  await expect(page.locator('#gemini-key')).toHaveValue('');
  expect(testedPayload).toEqual({
    model: 'gemini-3.5-flash-lite',
    api_key: 'test-key-not-a-real-secret',
  });
  expect(savedPayload).toEqual({
    model: 'gemini-3.5-flash-lite',
    api_key: 'test-key-not-a-real-secret',
  });
});

test('Settings: changing the Gemini model invalidates the previous successful test', async ({ page }) => {
  await page.route('**/api/settings/gemini/test', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ connected: true, model: 'gemini-3.1-flash-lite' }),
  }));

  await openSettings(page);
  await page.getByRole('button', { name: 'ตั้งค่า Gemini' }).click();
  await page.locator('#gemini-key').fill('test-key-not-a-real-secret');
  await page.getByRole('button', { name: 'ทดสอบ Model ที่เลือก' }).click();
  await expect(page.getByRole('status')).toContainText('ทดสอบ gemini-3.1-flash-lite ผ่านแล้ว');
  await expect(page.getByRole('button', { name: 'บันทึก Model และ Key' })).toBeEnabled();

  await page.locator('#gemini-model').selectOption('gemini-3.5-flash-lite');
  await expect(page.getByRole('status')).toContainText('Model เปลี่ยนแล้ว');
  await expect(page.getByRole('button', { name: 'บันทึก Model และ Key' })).toBeDisabled();
});

test('Settings: displays a clear error when the Gemini connection test is rejected', async ({ page }) => {
  await page.route('**/api/settings/gemini/test', (route) => route.fulfill({
    status: 400,
    contentType: 'application/json',
    body: JSON.stringify({ detail: { code: 'model_unavailable' } }),
  }));

  await openSettings(page);
  await page.getByRole('button', { name: 'ตั้งค่า Gemini' }).click();
  await page.locator('#gemini-key').fill('test-key-not-a-real-secret');
  await page.getByRole('button', { name: 'ทดสอบ Model ที่เลือก' }).click();
  await expect(page.getByRole('status')).toContainText('ไม่พบโมเดล Gemini ที่กำหนด');
  await expect(page.getByRole('button', { name: 'บันทึก Model และ Key' })).toBeDisabled();
});

test('Settings: live installation switch updates only after backend confirmation', async ({ page }) => {
  let enabled = false;
  let putCount = 0;

  await page.unroute('**/api/auth/session');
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
  await page.route('**/api/software/install/bundles/settings', async (route) => {
    if (route.request().method() === 'PUT') {
      putCount += 1;
      const body = route.request().postDataJSON() as { enabled: boolean };
      enabled = body.enabled;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ enabled, available: true }),
    });
  });

  await openSettings(page);
  const toggle = page.getByRole('switch', { name: 'เปิดหรือปิดการติดตั้งจริงของ Bundle' });
  await expect(toggle).toBeVisible();
  await expect(toggle).toHaveAttribute('aria-checked', 'false');
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-checked', 'true');
  await expect(page.locator('p.feedback[role="status"]')).toHaveText('เปิดการติดตั้งจริงแล้ว');
  await expect(toggle).toBeEnabled();
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-checked', 'false');
  await expect(page.locator('p.feedback[role="status"]')).toHaveText('ปิดการติดตั้งจริงแล้ว');
  expect(putCount).toBe(2);
});

test('Settings: keeps live installation disabled when backend cannot provide its status', async ({ page }) => {
  await page.unroute('**/api/auth/session');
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
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic backend unavailable' }),
  }));

  await openSettings(page);
  const toggle = page.getByRole('switch', { name: 'เปิดหรือปิดการติดตั้งจริงของ Bundle' });
  await expect(page.locator('p.feedback.error[role="alert"]')).toContainText('อ่านสถานะการติดตั้งจริงไม่ได้');
  await expect(toggle).toHaveAttribute('aria-checked', 'false');
  await expect(toggle).toBeDisabled();
});
