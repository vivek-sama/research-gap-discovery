import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  const session = await request.get('/api/session').then(r => r.json());
  const reset = await request.post('/__fixture_reset', { data: { minimal: true }, headers: { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token } });
  expect(reset.ok()).toBe(true);
});

test('home, four papers and actual shaped corrected questions with stable evidence and lead associations', async ({ page, context, request }, info) => {
  const external: string[] = [];
  await context.route('**/*', route => { const url = route.request().url(); if (/^https?:/.test(url) && !url.startsWith('http://127.0.0.1:8766/')) { external.push(url); return route.abort(); } return route.continue(); });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'What are you researching?' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'AI in Venture Capital', exact: false })).toHaveCount(1);
  await page.screenshot({ path: info.outputPath('minimal-home.png'), fullPage: true });
  await page.getByRole('link', { name: 'Paper Library', exact: true }).click();
  await expect(page.locator('.simple-paper-list .simple-paper')).toHaveCount(4);
  await page.locator('.simple-paper h2 a').first().click();
  await expect(page.getByRole('heading', { name: 'Key findings' })).toBeVisible();
  const pdf = await page.getByRole('link', { name: 'Open original PDF', exact: false }).getAttribute('href');
  expect((await request.get(pdf!)).headers()['content-type']).toContain('application/pdf');
  await page.getByRole('link', { name: 'AI in Venture Capital', exact: false }).click();
  await expect(page.getByRole('heading', { name: 'Research Questions', exact: true })).toBeVisible();
  await expect(page.locator('.question-card')).toHaveCount(3);
  await expect(page.locator('.results-heading')).toContainText('4 papers reviewed');
  const api = await request.get('/api/research-sessions').then(r => r.json());
  const detail = await request.get(`/api/research-sessions/${api.sessions[0].session_id}`).then(r => r.json());
  for (const q of detail.questions) {
    await page.locator('.question-card').filter({ hasText: q.question }).getByRole('button', { name: 'View Details' }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('tab', { name: 'Overview', exact: true })).toHaveAttribute('aria-selected', 'true');
    await dialog.getByRole('tab', { name: 'Supporting Papers' }).click();
    await expect(dialog.locator('.simple-paper')).toHaveCount(q.papers.length);
    await dialog.getByRole('tab', { name: 'Evidence', exact: true }).click();
    await expect(dialog.locator('.source-quote')).toHaveCount(q.evidence.length);
    for (const lead of q.verification_leads) await expect(dialog.getByRole('link', { name: lead.title, exact: false })).toBeVisible();
    if (q.verification_leads.length === 0) await expect(dialog.getByRole('heading', { name: 'Externally identified leads' })).toHaveCount(0);
    if (q === detail.questions[0]) await page.screenshot({ path: info.outputPath('minimal-question-evidence.png'), fullPage: true });
    await dialog.getByRole('button', { name: 'Close dialog' }).click();
  }
  expect(external).toEqual([]);
});

test('Start Research loads saved compatible results and sessions survive backend reopening', async ({ page, request, browser }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Start Research' }).click();
  await expect(page.locator('.question-card')).toHaveCount(3);
  await expect(page.locator('.session-message')).toContainText('not newly generated');
  await page.locator('.research-settings > summary').click();
  await page.getByLabel('Session title', { exact: true }).fill('SYNTHETIC persistent session');
  await page.getByLabel('Your research notes').fill('SYNTHETIC persistent notes');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByRole('heading', { name: 'SYNTHETIC persistent session' })).toBeVisible();
  const url = page.url();
  const session = await request.get('/api/session').then(r => r.json());
  expect((await request.post('/__fixture_restart', { data: {}, headers: { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token } })).ok()).toBe(true);
  const fresh = await browser.newContext(); const reopened = await fresh.newPage(); await reopened.goto(url);
  await expect(reopened.locator('.question-card')).toHaveCount(3);
  await reopened.locator('.research-settings > summary').click();
  await expect(reopened.getByLabel('Your research notes')).toHaveValue('SYNTHETIC persistent notes');
  await reopened.getByRole('link', { name: 'AI in Venture Capital', exact: false }).click();
  await expect(reopened.locator('.question-card')).toHaveCount(3);
  await reopened.getByRole('link', { name: 'SYNTHETIC persistent session', exact: false }).click();
  await expect(reopened.getByRole('heading', { name: 'SYNTHETIC persistent session' })).toBeVisible();
  const entries = await request.get('/api/research-sessions').then(r => r.json());
  expect(entries.sessions.filter((s: { title: string }) => s.title === 'AI in Venture Capital')).toHaveLength(1);
  await fresh.close();
});

test('incompatible topic persists honestly without invented results or provider calls', async ({ page }) => {
  await page.goto('/'); await page.locator('.research-settings > summary').click();
  await page.getByLabel('Research topic', { exact: true }).fill('SYNTHETIC unrelated energy research');
  await page.getByRole('button', { name: 'Start Research' }).click();
  await expect(page.getByRole('heading', { name: 'New research needs authorization' })).toBeVisible();
  await expect(page.locator('.question-card')).toHaveCount(0);
  await page.reload(); await expect(page.getByRole('heading', { name: 'New research needs authorization' })).toBeVisible();
});

test('exports reuse validated saved research and new API error can be retried', async ({ page, request }) => {
  await page.route('**/api/research-sessions', route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'SYNTHETIC sessions temporarily unavailable' }) }));
  await page.goto('/'); await expect(page.getByRole('alert')).toContainText('temporarily unavailable');
  await page.unroute('**/api/research-sessions'); await page.getByRole('button', { name: 'Try again' }).click();
  await page.getByRole('link', { name: 'AI in Venture Capital', exact: false }).click();
  await page.getByRole('button', { name: 'Export', exact: true }).click();
  const html = await page.getByRole('link', { name: 'Open HTML' }).getAttribute('href');
  const excel = await page.getByRole('link', { name: 'Download Excel' }).getAttribute('href');
  const result = await request.get(html!); expect(result.ok()).toBe(true); expect(await result.text()).toContain('Original Gemini wording');
  expect((await request.get(excel!)).headers()['content-type']).toContain('spreadsheetml');
});

test('mobile navigation and keyboard-accessible detail tabs work', async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 }); await page.goto('/');
  await page.getByRole('button', { name: 'Toggle navigation' }).click();
  await page.getByRole('link', { name: 'AI in Venture Capital', exact: false }).click();
  await expect(page.locator('.question-card')).toHaveCount(3);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.locator('.question-card').first().getByRole('button', { name: 'View Details' }).click();
  await page.getByRole('tab', { name: 'Overview', exact: true }).focus(); await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('tab', { name: 'Supporting Papers' })).toHaveAttribute('aria-selected', 'true');
  await page.screenshot({ path: info.outputPath('minimal-mobile.png'), fullPage: true });
});
