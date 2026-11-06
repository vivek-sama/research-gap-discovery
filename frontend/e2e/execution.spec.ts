import { test, expect as baseExpect } from '@playwright/test';

const expect = baseExpect.configure({ timeout: 15000 });
test.describe.configure({ timeout: 90000 });

test.beforeEach(async ({ request }) => {
  const session = await request.get('/api/session').then(r => r.json());
  const reset = await request.post('/__fixture_reset', { data: { minimal: true }, headers: { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token } });
  expect(reset.ok()).toBe(true);
});

test('blocked authorization accepts reviewer information without submitting or bypassing the budget', async ({ page, request }, info) => {
  const submissions: string[] = [];
  page.on('request', r => { if (r.method() === 'POST' && r.url().endsWith('/execute')) submissions.push(r.url()); });
  await page.goto('/');
  await page.getByRole('textbox', { name: 'Research request', exact: true }).fill('SYNTHETIC blocked authorization input test.');
  await page.getByRole('button', { name: 'Start Research' }).click();
  const preview = page.getByRole('region', { name: 'Research execution preview' });
  await expect(preview).toContainText('Maximum permitted by the recorded budget: 0');
  const reviewer = preview.getByLabel('Reviewer name');
  await expect(reviewer).toBeEditable(); await reviewer.fill('Synthetic researcher');
  for (const checkbox of await preview.getByRole('checkbox').all()) {
    await expect(checkbox).toBeEnabled(); await checkbox.check(); await expect(checkbox).toBeChecked();
  }
  await expect(reviewer).toHaveValue('Synthetic researcher');
  await expect(preview.getByRole('button', { name: 'Authorize and run analysis' })).toBeDisabled();
  await page.screenshot({ path: info.outputPath('synthetic-blocked-authorization-editable.png'), fullPage: true });
  const detail = await request.get(`/api/research-sessions/${page.url().split('/').pop()}`).then(r => r.json());
  expect(detail.execution.can_execute).toBe(false); expect(detail.execution.authorization).toBe('not_granted');
  expect(detail.execution.actual_provider_attempts).toBe(0); expect(detail.execution.simulated_provider_attempts).toBe(0);
  expect(detail.questions).toEqual([]); expect(submissions).toEqual([]);
});

test('new request executes offline, validates new questions, persists and exports without a second request', async ({ page, context, request, browser }, info) => {
  const external: string[] = [];
  await context.route('**/*', route => {
    const url = route.request().url();
    if (/^https?:/.test(url) && !url.startsWith('http://127.0.0.1:8766/')) { external.push(url); return route.abort(); }
    return route.continue();
  });
  await page.goto('/');
  await page.getByRole('textbox', { name: 'Research request', exact: true }).fill('SYNTHETIC fresh request: compare independent screening evidence.');
  await page.getByRole('button', { name: 'Start Research' }).click();
  const preview = page.getByRole('region', { name: 'Research execution preview' });
  await expect(preview).toContainText('4 saved paper interpretations available');
  await expect(preview).toContainText('Maximum permitted by the recorded budget: 0');
  await expect(page.getByRole('button', { name: 'Authorize and run analysis' })).toBeDisabled();
  await expect(page.locator('.question-card')).toHaveCount(0);
  const id = page.url().split('/').pop()!;
  let session = await request.get('/api/session').then(r => r.json());
  const headers = { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token };
  expect((await request.post(`/api/research-sessions/${id}/execute`, { data: {} })).status()).toBe(403);
  // This route exists only in the disposable synthetic fixture server. It is
  // never exposed by the application and never grants a real provider budget.
  expect((await request.post('/__fixture_grant_mock_execution', { data: { session_id: id }, headers })).ok()).toBe(true);
  await page.reload();
  await expect(preview).toContainText('SIMULATED provider configuration');
  await expect(preview).toContainText('Maximum permitted by the recorded budget: 1');
  await page.getByLabel('Reviewer name').fill('Synthetic browser researcher');
  for (const checkbox of await preview.getByRole('checkbox').all()) await checkbox.check();
  await page.screenshot({ path: info.outputPath('synthetic-execution-authorization.png'), fullPage: true });
  await page.getByRole('button', { name: 'Authorize and run analysis' }).click();
  await expect(page.locator('.question-card')).toHaveCount(3);
  await expect(page.locator('.question-card').first()).toContainText('SYNTHETIC EXECUTED question A');
  const detail = await request.get(`/api/research-sessions/${id}`).then(r => r.json());
  expect(detail.execution.actual_provider_attempts).toBe(0);
  expect(detail.execution.simulated_provider_attempts).toBe(1);
  expect(detail.execution.validation).toBe('passed_local_citation_checks_only');
  expect(detail.execution.stages.map((s: { stage: string }) => s.stage)).toEqual(['preparing_research', 'reviewing_selected_papers', 'analyzing_research_gaps', 'checking_source_evidence', 'research_ready']);
  expect(detail.provenance.researcher_approved).toBe(false);
  expect(detail.provenance.literature_verification).toBe('not_performed');
  await page.screenshot({ path: info.outputPath('synthetic-execution-questions.png'), fullPage: true });
  await page.locator('.question-card').first().getByRole('button', { name: 'View Details' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('tab', { name: 'Overview', exact: true })).toHaveAttribute('aria-selected', 'true');
  await dialog.getByRole('tab', { name: 'Supporting Papers' }).click();
  await expect(dialog.locator('.simple-paper')).toHaveCount(detail.questions[0].papers.length);
  await dialog.getByRole('tab', { name: 'Evidence', exact: true }).click();
  await expect(dialog.locator('.source-quote')).toHaveCount(detail.questions[0].evidence.length);
  await page.screenshot({ path: info.outputPath('synthetic-execution-evidence.png'), fullPage: true });
  await dialog.getByRole('button', { name: 'Close dialog' }).click();
  await page.locator('.saved-research-editor > summary').click();
  await page.locator('.research-settings > summary').click();
  await page.getByLabel('Your research notes').fill('SYNTHETIC newly executed persistent notes');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled();
  await page.getByRole('button', { name: 'Export', exact: true }).click();
  const html = await page.getByRole('link', { name: 'Open HTML' }).getAttribute('href');
  const excel = await page.getByRole('link', { name: 'Download Excel' }).getAttribute('href');
  const report = await request.get(html!); expect(report.ok()).toBe(true); expect(await report.text()).toContain('SYNTHETIC EXECUTED question A');
  expect((await request.get(excel!)).headers()['content-type']).toContain('spreadsheetml');
  session = await request.get('/api/session').then(r => r.json());
  expect((await request.post('/__fixture_restart', { data: {}, headers: { ...headers, 'X-Research-CSRF': session.csrf_token } })).ok()).toBe(true);
  const fresh = await browser.newContext(); const reopened = await fresh.newPage(); await reopened.goto(page.url());
  await expect(reopened.locator('.question-card')).toHaveCount(3);
  await reopened.locator('.saved-research-editor > summary').click();
  await reopened.locator('.research-settings > summary').click();
  await expect(reopened.getByLabel('Your research notes')).toHaveValue('SYNTHETIC newly executed persistent notes');
  await reopened.getByRole('button', { name: 'Start Research' }).click();
  await expect(reopened.locator('.question-card')).toHaveCount(3);
  const after = await request.get(`/api/research-sessions/${id}`).then(r => r.json());
  expect(after.execution.simulated_provider_attempts).toBe(1); expect(after.execution.actual_provider_attempts).toBe(0);
  await fresh.close(); expect(external).toEqual([]);
});

test('invalid provider citations stay quarantined and never become question cards', async ({ page, request }) => {
  await page.goto('/');
  await page.getByRole('textbox', { name: 'Research request', exact: true }).fill('SYNTHETIC invalid citation software test.');
  await page.getByRole('button', { name: 'Start Research' }).click();
  await expect(page.getByRole('heading', { name: 'New research needs authorization' })).toBeVisible();
  const id = page.url().split('/').pop()!;
  const session = await request.get('/api/session').then(r => r.json());
  expect((await request.post('/__fixture_grant_mock_execution', { data: { session_id: id, invalid: true }, headers: { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token } })).ok()).toBe(true);
  await page.reload();
  await page.getByLabel('Reviewer name').fill('Synthetic researcher');
  for (const checkbox of await page.getByRole('region', { name: 'Research execution preview' }).getByRole('checkbox').all()) await checkbox.check();
  await page.getByRole('button', { name: 'Authorize and run analysis' }).click();
  await expect(page.getByRole('alert')).toContainText('quarantine');
  await expect(page.locator('.question-card')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Authorize and run analysis' })).toHaveCount(0);
  await page.reload(); await expect(page.getByRole('alert')).toContainText('No automatic retry');
  const detail = await request.get(`/api/research-sessions/${id}`).then(r => r.json());
  expect(detail.execution.state).toBe('validation_failed'); expect(detail.execution.simulated_provider_attempts).toBe(1);
});
