import { test, expect as baseExpect } from '@playwright/test';

const expect = baseExpect.configure({ timeout: 15000 });
test.describe.configure({ timeout: 90000 });

test('recovered questions preserve the failed execution, evidence, notes, audit and exports after restart', async ({ page, request, browser }, info) => {
  let session = await request.get('/api/session').then(r => r.json());
  const headers = { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token };
  expect((await request.post('/__fixture_reset', { data: { minimal: true, recovery: true }, headers })).ok()).toBe(true);
  const index = await request.get('/api/research-sessions').then(r => r.json());
  const record = index.sessions.find((s: { title: string }) => s.title === 'SYNTHETIC Test 1 recovery');
  expect(record).toBeTruthy();
  const before = await request.get(`/api/research-sessions/${record.session_id}`).then(r => r.json());
  const submitted: string[] = [];
  page.on('request', r => { if (r.method() === 'POST' && r.url().endsWith('/execute')) submitted.push(r.url()); });
  await page.goto(`/#/sessions/${record.session_id}`);
  await expect(page.locator('.question-card')).toHaveCount(3);
  await expect(page.getByText('1 field corrections applied offline.', { exact: false })).toBeVisible();
  await expect(page.getByText('3 cross-paper research directions recovered from the live pilot.', { exact: false })).toBeVisible();
  await page.screenshot({ path: info.outputPath('synthetic-recovered-session.png'), fullPage: true });
  for (const q of before.questions) {
    await page.locator('.question-card').filter({ hasText: q.question }).getByRole('button', { name: 'View Details' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('tab', { name: 'Overview', exact: true })).toHaveAttribute('aria-selected', 'true');
    await dialog.getByRole('tab', { name: 'Supporting Papers' }).click();
    await expect(dialog.locator('.simple-paper')).toHaveCount(q.papers.length);
    await dialog.getByRole('tab', { name: 'Evidence', exact: true }).click();
    await expect(dialog.locator('.source-quote')).toHaveCount(q.evidence.length);
    const pdf = await dialog.getByRole('link', { name: 'Open PDF page', exact: false }).first().getAttribute('href');
    expect(pdf).toMatch(/#page=\d+$/); expect((await request.get(pdf!.split('#')[0])).headers()['content-type']).toContain('application/pdf');
    await dialog.getByRole('button', { name: 'Close dialog' }).click();
  }
  await page.getByText('Original live execution — failed citation validation', { exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Original analysis failed citation validation' })).toBeVisible();
  await expect(page.getByText('Requests remaining in the recorded allowance: 0.', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Authorize and run analysis' })).toHaveCount(0);
  await page.getByText('Advanced provenance and review', { exact: true }).click();
  await expect(page.locator('.advanced-details pre')).toContainText('SYNTHETIC: discard the unsupported reference');
  await page.getByRole('button', { name: 'Export', exact: true }).click();
  const html = await page.getByRole('link', { name: 'Open HTML' }).getAttribute('href');
  const excel = await page.getByRole('link', { name: 'Download Excel' }).getAttribute('href');
  const response = await request.get(html!); expect(response.ok()).toBe(true); expect(await response.text()).toContain('Original Gemini wording');
  expect((await request.get(excel!)).headers()['content-type']).toContain('spreadsheetml');
  session = await request.get('/api/session').then(r => r.json());
  expect((await request.post('/__fixture_restart', { data: {}, headers: { ...headers, 'X-Research-CSRF': session.csrf_token } })).ok()).toBe(true);
  const context = await browser.newContext(); const reopened = await context.newPage(); await reopened.goto(page.url());
  await expect(reopened.locator('.question-card')).toHaveCount(3);
  await reopened.locator('.saved-research-editor > summary').click(); await reopened.locator('.research-settings > summary').click();
  await expect(reopened.getByLabel('Your research notes')).toHaveValue(before.notes);
  const after = await request.get(`/api/research-sessions/${record.session_id}`).then(r => r.json());
  expect(after.execution).toMatchObject({ state: 'validation_failed', simulated_provider_attempts: 1, actual_provider_attempts: 0, remaining_permitted_requests: 0 });
  expect(after.revision).toBe(before.revision); expect(after.provenance.researcher_approved).toBe(false);
  expect(after.recovery.changes).toEqual(before.recovery.changes); expect(submitted).toEqual([]); await context.close();
});
