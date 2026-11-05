import { expect, test } from '@playwright/test';

test('external drafts open, show quarantine, save and reload decisions, and export honest reports', async ({ page, request, context }) => {
  const session = await request.get('/api/session').then(r => r.json());
  expect(session.source.kind).toBe('synthetic');
  const reset = await request.post('/__fixture_reset', { data: { external: true }, headers: { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token } });
  expect(reset.ok()).toBe(true);
  const external: string[] = [];
  await context.route('**/*', route => {
    const url = route.request().url();
    if (/^https?:/.test(url) && !url.startsWith('http://127.0.0.1:8766/')) { external.push(url); return route.abort(); }
    return route.continue();
  });
  await page.goto('/#/dashboard');
  await expect(page.locator('.stat-card').filter({ hasText: 'Papers Analyzed' })).toContainText('4 external drafts');
  const data = await request.get('/api/dashboard').then(r => r.json());
  expect(data.counts.acquired_pdfs).toBe(4);
  expect(data.counts.papers_analyzed).toBe(0);
  await page.getByRole('link', { name: 'Start Reviewing Research' }).click();
  await expect(page.locator('.guided-picker')).toHaveCount(4);
  await page.locator('.guided-picker').filter({ hasText: 'SYNTHETIC external benchmark 4' }).getByRole('link', { name: 'Open Paper', exact: true }).click();
  const provenance = page.getByRole('complementary', { name: 'External analysis provenance' });
  await expect(provenance).toContainText('External ChatGPT-assisted draft');
  await provenance.getByText('1 interpretation excluded: quotation validation failed').click();
  await expect(provenance).toContainText('Synthetic mismatched quotation');
  await page.getByRole('button', { name: 'Review Questions', exact: true }).click();
  await expect(page.getByTestId('guided-question')).toContainText('Source quotation checked');
  await page.getByRole('button', { name: 'Keep for Further Research', exact: true }).click();
  await expect(page.locator('.guided-save')).toContainText('Progress saved automatically');
  await page.reload();
  await expect(page.getByRole('button', { name: 'Keep for Further Research', exact: true })).toHaveAttribute('aria-pressed', 'true');
  const id = page.url().split('/').at(-1);
  const review = await request.get(`/api/papers/${id}/review`).then(r => r.json());
  expect(review.finalized).toBe(false);
  expect(review.approved_analysis).toBeNull();
  expect(review.bundle.original_segments).toEqual([]);
  const pdf = await request.get(`/api/papers/${id}/pdf`);
  expect(pdf.headers()['content-type']).toContain('application/pdf');
  await page.getByRole('link', { name: 'Workspace', exact: true }).click();
  await page.getByRole('link', { name: 'Reports', exact: true }).click();
  await page.getByRole('button', { name: 'Generate Report', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Your new report is ready' })).toBeVisible();
  const reports = await request.get('/api/reports').then(r => r.json());
  const html = await request.get(reports[0].html_url).then(r => r.text());
  expect(html).toContain('External ChatGPT-assisted draft');
  expect(html).toContain('human review pending');
  expect((await request.get(reports[0].excel_url)).ok()).toBe(true);
  expect(external).toEqual([]);
});
