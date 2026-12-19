import { expect, test } from '@playwright/test';

const runId = 'a'.repeat(32);
const definitionId = 'b'.repeat(32);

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
  await page.route('**/api/software/install/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic test: unavailable' }),
  }));
  await page.route('**/api/software/uninstall/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic test: unavailable' }),
  }));
  await page.route('**/api/jobs**', (route) => route.fulfill({
    status: 503,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'Synthetic test: unavailable' }),
  }));
});

test('Workflow Run monitor navigation and keyboard interaction display backend state and session-only smart groups', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route(/\/api\/workflow-runs\?limit=25$/, (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      runs: [{
        workflow_run_id: runId,
        definition_id: definitionId,
        definition_version: 1,
        definition_name: 'Approval-free control flow',
        state: 'RUNNING',
        version: 2,
        created_at: '2026-12-20T10:00:00Z',
        updated_at: '2026-12-20T10:01:00Z',
        node_count: 2,
      }],
    }),
  }));
  await page.route(`**/api/workflow-runs/${runId}/monitor`, (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      workflow_run: {
        workflow_run_id: runId,
        definition_id: definitionId,
        definition_version: 1,
        state: 'RUNNING',
        version: 2,
        created_at: '2026-12-20T10:00:00Z',
        updated_at: '2026-12-20T10:01:00Z',
      },
      definition: {
        definition_id: definitionId,
        version: 1,
        name: 'Approval-free control flow',
        nodes: [
          { node_id: 'start', type_id: 'core.start', label: 'Start node' },
          { node_id: 'finish', type_id: 'core.end', label: 'Finish node' },
        ],
      },
      node_runs: [
        { node_run_id: 'c'.repeat(32), workflow_run_id: runId, node_id: 'start', state: 'SUCCEEDED', version: 2 },
        { node_run_id: 'd'.repeat(32), workflow_run_id: runId, node_id: 'finish', state: 'READY', version: 1 },
      ],
      events: [{
        sequence: 1,
        event_id: 'e'.repeat(32),
        workflow_run_id: runId,
        node_run_id: null,
        occurred_at: '2026-12-20T10:00:00Z',
        event_type: 'workflow.running',
        message: 'Workflow run started',
      }],
      events_truncated: false,
    }),
  }));

  await page.goto('/');
  await page.getByRole('button', { name: 'ติดตามงาน' }).click();
  await page.getByRole('tab', { name: 'Workflow Runs' }).click();
  await expect(page.getByRole('heading', { name: 'ติดตาม Workflow Runs' })).toBeVisible();
  await expect(page.getByText('Approval-free control flow · v1')).toBeVisible();

  const runButton = page.getByRole('button', { name: new RegExp(runId) });
  await runButton.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByText('Start node')).toBeVisible();
  await expect(page.getByText('Finish node')).toBeVisible();
  await expect(page.getByText('Workflow run started')).toBeVisible();
  await expect(page.getByText('ยังไม่บันทึก Node Inputs/Outputs หรือ Raw Logs')).toBeVisible();

  const groupName = page.getByPlaceholder('เช่น งานที่ต้องตรวจสอบ');
  await groupName.fill('กำลังทำงาน');
  await page.getByRole('combobox').nth(0).selectOption('state');
  await page.getByRole('combobox').nth(1).selectOption('RUNNING');
  await page.getByRole('button', { name: 'สร้างกลุ่ม' }).click();
  await expect(page.getByRole('combobox').nth(2)).toContainText('กำลังทำงาน');
  await expect(page.getByText('กลุ่มเหล่านี้อยู่ใน Session ของ Workflow Monitor')).toBeVisible();
  await page.screenshot({
    path: 'test-results/ui-review/awf-c12-c-workflow-monitor-desktop.png',
    fullPage: true,
    animations: 'disabled',
  });

  const dimensions = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: document.documentElement.clientWidth,
  }));
  expect(dimensions.documentWidth).toBeLessThanOrEqual(dimensions.viewportWidth);
});

test('Workflow Run monitor remains usable at a mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route(/\/api\/workflow-runs\?limit=25$/, (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ runs: [] }),
  }));

  await page.goto('/');
  await page.locator('.mobile-nav-toggle').click();
  await page.getByRole('button', { name: 'ติดตามงาน' }).click();
  await page.getByRole('tab', { name: 'Workflow Runs' }).click();
  await expect(page.getByRole('heading', { name: 'ติดตาม Workflow Runs' })).toBeVisible();
  await expect(page.getByText('ยังไม่มี Workflow Run ในกลุ่มนี้')).toBeVisible();
  await page.screenshot({
    path: 'test-results/ui-review/awf-c12-c-workflow-monitor-mobile.png',
    fullPage: true,
    animations: 'disabled',
  });

  const dimensions = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: document.documentElement.clientWidth,
  }));
  expect(dimensions.documentWidth).toBeLessThanOrEqual(dimensions.viewportWidth);
});
