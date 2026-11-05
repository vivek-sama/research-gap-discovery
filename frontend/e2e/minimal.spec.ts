import { expect as baseExpect, test } from '@playwright/test';

// Source validation reads local PDF/extraction records; allow Windows file I/O
// to settle without changing which results or statuses must be displayed.
const expect = baseExpect.configure({ timeout: 15000 });
test.describe.configure({ timeout: 60000 });

test.beforeEach(async ({ request }) => {
  const session = await request.get('/api/session').then(r => r.json());
  const reset = await request.post('/__fixture_reset', { data: { minimal: true }, headers: { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token } });
  expect(reset.ok()).toBe(true);
});

test('home, four papers and actual shaped corrected questions with stable evidence and lead associations', async ({ page, context, request }, info) => {
  const external: string[] = [];
  await context.route('**/*', route => { const url = route.request().url(); if (/^https?:/.test(url) && !url.startsWith('http://127.0.0.1:8766/')) { external.push(url); return route.abort(); } return route.continue(); });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Explore the literature.' })).toBeVisible();
  await expect(page.getByText('Find promising research questions from academic papers.', { exact: true })).toBeVisible();
  await expect(page.locator('.assistant-mark')).toHaveCount(0);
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
  await page.locator('.saved-research-editor > summary').click();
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
  await reopened.locator('.saved-research-editor > summary').click();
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

test('editorial theme gives saved questions priority and keeps the collapsed prompt editable', async ({ page }) => {
  await page.goto('/');
  const primary = page.getByRole('button', { name: 'Start Research' });
  await expect(primary).toHaveCSS('background-color', 'rgb(129, 63, 76)');
  await primary.hover(); await expect(primary).toHaveCSS('background-color', 'rgb(105, 49, 60)');
  await primary.focus(); await expect(primary).toHaveCSS('outline-style', 'solid');
  await expect(primary).toHaveCSS('outline-width', '3px');
  await expect(page.getByRole('textbox', { name: 'Research request', exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'AI in Venture Capital', exact: false }).click();
  await expect(page.locator('.question-card')).toHaveCount(3);
  await expect(page.locator('.minimal-sidebar')).toHaveCSS('background-color', 'rgb(28, 35, 41)');
  await expect(page.locator('.session-list .selected')).toHaveCSS('background-color', 'rgb(48, 58, 66)');
  await expect(page.locator('.research-intro h1')).toHaveCSS('font-family', /Georgia/);
  await expect(page.locator('.question-card h3').first()).toHaveCSS('font-family', /Georgia/);
  await expect(page.locator('.question-card h3').first()).toHaveCSS('font-weight', '400');
  const listNumbering = await page.locator('.question-card').first().evaluate(el => ({ increment: getComputedStyle(el).counterIncrement, content: getComputedStyle(el, '::before').content }));
  expect(listNumbering.increment).toContain('research-question');
  expect(listNumbering.content).toContain('counter(research-question');
  await expect(page.locator('.saved-research-editor')).not.toHaveAttribute('open');
  await expect(page.getByRole('textbox', { name: 'Research request', exact: true })).not.toBeVisible();
  const card = await page.locator('.question-card').first().boundingBox();
  expect(card!.y).toBeLessThan(600); expect(card!.y + card!.height).toBeLessThan(1000);
  expect(await page.locator('.research-results').evaluate(el => !!(el.compareDocumentPosition(document.querySelector('.saved-research-editor')!) & Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
  // Check actual rendered text/background pairs rather than just palette literals.
  for (const selector of ['.minimal-brand', '.session-list .selected', '.session-list .selected small', '.question-card h3', '.question-card > p', '.question-card .quiet-label', '.question-card button', '.session-message']) {
    const ratio = await page.locator(selector).first().evaluate(el => {
      const rgb = (value: string) => value.match(/[\d.]+/g)!.slice(0, 3).map(Number);
      const luminance = (color: number[]) => color.map(c => { const n = c / 255; return n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4; }).reduce((sum, n, i) => sum + n * [.2126, .7152, .0722][i], 0);
      let parent: Element | null = el;
      while (parent && getComputedStyle(parent).backgroundColor === 'rgba(0, 0, 0, 0)') parent = parent.parentElement;
      const front = luminance(rgb(getComputedStyle(el).color)), back = luminance(rgb(getComputedStyle(parent!).backgroundColor));
      return (Math.max(front, back) + .05) / (Math.min(front, back) + .05);
    });
    expect(ratio, selector).toBeGreaterThanOrEqual(4.5);
  }
  await page.locator('.saved-research-editor > summary').focus(); await page.keyboard.press('Enter');
  const prompt = page.getByRole('textbox', { name: 'Research request', exact: true });
  await expect(prompt).toBeVisible();
  await prompt.fill('SYNTHETIC editable research request'); await expect(prompt).toHaveValue('SYNTHETIC editable research request');
  await page.locator('.research-settings > summary').click();
  await expect(page.getByLabel('Your research notes')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Save changes' })).toBeEnabled();
});
