import { expect, test, type Page } from '@playwright/test';

const runId = 'a'.repeat(32);
const definitionId = 'b'.repeat(32);


interface MonitorListRun {
  workflow_run_id: string;
  definition_id: string;
  definition_version: number;
  definition_name: string;
  state: string;
  version: number;
  created_at: string;
  updated_at: string;
  node_count: number;
}

async function openWorkflowMonitor(page: Page, runs: MonitorListRun[], width = 1440): Promise<void> {
  await page.setViewportSize({ width, height: 900 });
  await page.route(/\/api\/workflow-runs\?limit=25$/, (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ runs }),
  }));
  await page.goto('/');
  if (width <= 650) await page.locator('.mobile-nav-toggle').click();
  await page.getByRole('button', { name: 'ติดตามงาน' }).click();
  await page.getByRole('tab', { name: 'Workflow Runs' }).click();
  await expect(page.getByRole('heading', { name: 'ติดตาม Workflow Runs' })).toBeVisible();
}

test.beforeEach(async ({ page }) => {
  const savedGroups: Array<{
    group_id: string;
    name: string;
    kind: 'manual' | 'state';
    run_ids: string[];
    state: string | null;
    version: number;
    created_at: string;
    updated_at: string;
  }> = [];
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

  await page.route('**/api/workflow-monitor-groups', async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ groups: savedGroups }),
      });
      return;
    }
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      const group = {
        group_id: 'f'.repeat(32),
        name: body.name,
        kind: body.kind,
        run_ids: body.run_ids,
        state: body.state,
        version: 1,
        created_at: '2026-12-20T10:00:00Z',
        updated_at: '2026-12-20T10:00:00Z',
      };
      savedGroups.push(group);
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify(group),
      });
      return;
    }
    await route.fulfill({ status: 405 });
  });
  await page.route('**/api/workflow-monitor-groups/*', async (route) => {
    if (route.request().method() === 'DELETE') {
      const groupId = route.request().url().split('/').at(-1);
      const index = savedGroups.findIndex((group) => group.group_id === groupId);
      if (index >= 0) savedGroups.splice(index, 1);
      await route.fulfill({ status: 204 });
      return;
    }
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON();
      const groupId = route.request().url().split('/').at(-1);
      const updated = {
        group_id: groupId ?? 'f'.repeat(32),
        name: body.name,
        kind: body.kind,
        run_ids: body.run_ids,
        state: body.state,
        version: body.expected_version + 1,
        created_at: '2026-12-20T10:00:00Z',
        updated_at: '2026-12-20T10:01:00Z',
      };
      const index = savedGroups.findIndex((group) => group.group_id === updated.group_id);
      if (index >= 0) savedGroups[index] = updated;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(updated),
      });
      return;
    }
    await route.fulfill({ status: 405 });
  });
});

test('Workflow Run monitor navigation and keyboard interaction display backend state and persisted smart groups', async ({ page }) => {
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
  await expect(page.getByText('บันทึกใน Workflow SQLite')).toBeVisible();

  // Reload the application and confirm the API restores the saved group definition.
  await page.reload();
  await page.getByRole('button', { name: 'ติดตามงาน' }).click();
  await page.getByRole('tab', { name: 'Workflow Runs' }).click();
  await expect(page.getByRole('heading', { name: 'ติดตาม Workflow Runs' })).toBeVisible();
  await expect(page.locator('select').last()).toContainText('กำลังทำงาน');
  await page.locator('select').last().selectOption({ label: 'กำลังทำงาน' });
  await expect(page.getByRole('button', { name: new RegExp(runId) })).toBeVisible();

  await page.screenshot({
    path: 'test-results/ui-review/awf-c12-e-workflow-monitor-desktop.png',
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
    path: 'test-results/ui-review/awf-c12-e-workflow-monitor-mobile.png',
    fullPage: true,
    animations: 'disabled',
  });

  const dimensions = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: document.documentElement.clientWidth,
  }));
  expect(dimensions.documentWidth).toBeLessThanOrEqual(dimensions.viewportWidth);
});


test('semantic text, status, and focus colors meet contrast requirements', async ({ page }) => {
  const run: MonitorListRun = {
    workflow_run_id: '9'.repeat(32),
    definition_id: '8'.repeat(32),
    definition_version: 1,
    definition_name: 'Failed workflow',
    state: 'FAILED',
    version: 3,
    created_at: '2026-12-20T10:00:00Z',
    updated_at: '2026-12-20T10:01:00Z',
    node_count: 2,
  };
  await openWorkflowMonitor(page, [run]);
  const badge = page.locator('button.wrm-run .wrm-state').first();
  await expect(badge).toContainText('ล้มเหลว');

  const contrastForTheme = async (): Promise<number> => badge.evaluate((element) => {
    const foreground = getComputedStyle(element).color.match(/[\d.]+/g)?.map(Number) ?? [];
    const panel = element.closest('.wrm-panel');
    const background = panel ? getComputedStyle(panel).backgroundColor.match(/[\d.]+/g)?.map(Number) ?? [] : [];
    const luminance = (rgb: number[]) => {
      const channels = rgb.slice(0, 3).map((value) => {
        const normalized = value / 255;
        return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
      });
      return (channels[0] ?? 0) * 0.2126 + (channels[1] ?? 0) * 0.7152 + (channels[2] ?? 0) * 0.0722;
    };
    const a = luminance(foreground);
    const b = luminance(background);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  });

  expect(await contrastForTheme()).toBeGreaterThanOrEqual(4.5);
  await page.locator('html').evaluate((element) => element.setAttribute('data-theme', 'dark'));
  expect(await contrastForTheme()).toBeGreaterThanOrEqual(4.5);

  await page.getByRole('tab', { name: 'Workflow Runs' }).focus();
  await page.keyboard.press('Tab');
  const refresh = page.getByRole('button', { name: 'รีเฟรชรายการ' });
  await expect(refresh).toBeFocused();
  const focusStyle = await refresh.evaluate((element) => ({
    outlineStyle: getComputedStyle(element).outlineStyle,
    outlineWidth: getComputedStyle(element).outlineWidth,
  }));
  expect(focusStyle.outlineStyle).toBe('solid');
  expect(Number.parseFloat(focusStyle.outlineWidth)).toBeGreaterThanOrEqual(2);
  const runButton = page.locator('button.wrm-run').first();
  await runButton.focus();
  const runFocusStyle = await runButton.evaluate((element) => ({
    outlineStyle: getComputedStyle(element).outlineStyle,
    outlineWidth: getComputedStyle(element).outlineWidth,
  }));
  expect(runFocusStyle.outlineStyle).toBe('solid');
  expect(Number.parseFloat(runFocusStyle.outlineWidth)).toBeGreaterThanOrEqual(2);
  const focusContrast = await runButton.evaluate((element) => {
    const foreground = getComputedStyle(element).outlineColor.match(/[\d.]+/g)?.map(Number) ?? [];
    const panel = element.closest('.wrm-panel');
    const background = panel ? getComputedStyle(panel).backgroundColor.match(/[\d.]+/g)?.map(Number) ?? [] : [];
    const luminance = (rgb: number[]) => {
      const channels = rgb.slice(0, 3).map((value) => {
        const normalized = value / 255;
        return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
      });
      return (channels[0] ?? 0) * 0.2126 + (channels[1] ?? 0) * 0.7152 + (channels[2] ?? 0) * 0.0722;
    };
    const a = luminance(foreground);
    const b = luminance(background);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  });
  expect(focusContrast).toBeGreaterThanOrEqual(3);
});

test('Thai text remains usable at compact widths', async ({ page }) => {
  const run: MonitorListRun = {
    workflow_run_id: '7'.repeat(32),
    definition_id: '6'.repeat(32),
    definition_version: 2,
    definition_name: 'เวิร์กโฟลว์อนุมัติรายการที่มีชื่อยาวสำหรับทดสอบการจัดข้อความ',
    state: 'QUEUED',
    version: 1,
    created_at: '2026-12-20T10:00:00Z',
    updated_at: '2026-12-20T10:00:00Z',
    node_count: 2,
  };
  await openWorkflowMonitor(page, [run], 320);
  await expect(page.getByText(run.definition_name)).toBeVisible();
  const typography = await page.locator('.wrm-head h3').evaluate((element) => ({
    fontSize: Number.parseFloat(getComputedStyle(element).fontSize),
    fontFamily: getComputedStyle(element).fontFamily,
  }));
  expect(typography.fontSize).toBeGreaterThanOrEqual(14);
  expect(typography.fontFamily.length).toBeGreaterThan(0);
  const dimensions = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: document.documentElement.clientWidth,
  }));
  expect(dimensions.documentWidth).toBeLessThanOrEqual(dimensions.viewportWidth);
});

test('layout spacing and alignment avoid clipping', async ({ page }) => {
  const run: MonitorListRun = {
    workflow_run_id: '5'.repeat(32),
    definition_id: '4'.repeat(32),
    definition_version: 1,
    definition_name: 'Workflow layout check',
    state: 'RUNNING',
    version: 2,
    created_at: '2026-12-20T10:00:00Z',
    updated_at: '2026-12-20T10:01:00Z',
    node_count: 2,
  };
  await openWorkflowMonitor(page, [run]);
  const layout = await page.locator('.wrm-grid').evaluate((element) => {
    const panels = Array.from(element.children).map((child) => child.getBoundingClientRect());
    return {
      gap: Number.parseFloat(getComputedStyle(element).columnGap),
      topDifference: Math.abs(panels[0].top - panels[1].top),
      horizontalGap: panels[1].left - panels[0].right,
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: document.documentElement.clientWidth,
    };
  });
  expect(layout.gap).toBeGreaterThanOrEqual(8);
  expect(layout.topDifference).toBeLessThanOrEqual(2);
  expect(layout.horizontalGap).toBeGreaterThanOrEqual(8);
  expect(layout.documentWidth).toBeLessThanOrEqual(layout.viewportWidth);
});
