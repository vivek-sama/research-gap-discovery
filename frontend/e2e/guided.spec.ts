import { expect, test, type Page } from '@playwright/test';
import { resetFixture } from './fixture';

test.beforeEach(async ({ request }) => { await resetFixture(request); });
async function openPaper(page: Page, analyzed = true) {
  await page.goto('/#/dashboard');
  await page.getByRole('link', { name: 'Start Reviewing Research' }).click();
  const paper = page.locator('.guided-picker').filter({ hasText: analyzed ? '5 suggested questions' : 'No saved analysis' });
  await paper.getByRole('link', { name: 'Open Paper', exact: true }).click();
}
const question = (page: Page) => page.getByTestId('guided-question');
async function saved(page: Page) {
  await expect(page.locator('.guided-save')).toContainText('Progress saved automatically');
  await expect(page.getByRole('button', { name: 'Keep for Further Research', exact: true })).toBeEnabled();
}
async function startQuestions(page: Page) {
  await openPaper(page);
  await page.getByRole('button', { name: 'Review Questions', exact: true }).click();
  await expect(question(page)).toHaveCount(1);
}

test('guided Chrome flow autosaves Keep, rejection, edits and reloads the same question without approval', async ({ page, context, request }, testInfo) => {
  const external: string[] = [];
  await context.route('**/*', route => {
    const url = route.request().url();
    // Chrome's native PDF viewer uses its own packaged extension resources.
    if (/^https?:/.test(url) && !url.startsWith('http://127.0.0.1:8766/')) { external.push(url); return route.abort(); }
    return route.continue();
  });
  await openPaper(page);
  await expect(page.getByText('Saved findings are provisional', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'What this paper investigates' })).toBeVisible();
  await page.getByRole('checkbox', { name: 'Use this research objective in my review' }).first().check();
  await expect(page.locator('.guided-save')).toContainText('Progress saved automatically');
  await page.getByRole('button', { name: 'Review Questions', exact: true }).click();
  await expect(question(page)).toHaveCount(1);
  await expect(page.getByText('Question 1 of 5', { exact: true })).toBeVisible();
  await expect(question(page).getByText('Source quotation checked', { exact: true })).toBeVisible();
  const source = question(page).getByRole('link', { name: 'View in original paper', exact: true });
  await expect(source).toHaveAttribute('href', /\/api\/papers\/paper-[a-f0-9]+\/pdf#page=1$/);
  const popupPromise = context.waitForEvent('page');
  await source.click();
  const popup = await popupPromise;
  await expect(popup).toHaveURL(/\/pdf#page=1$/);
  await popup.close();
  await page.getByRole('button', { name: 'Keep for Further Research', exact: true }).click(); await saved(page);
  await page.getByRole('button', { name: 'Next Question', exact: true }).click();
  await expect(page.getByText('Question 2 of 5', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Not Useful', exact: true }).click();
  await page.getByRole('dialog').getByLabel('Why are you rejecting this interpretation?').fill('Synthetic guided rejection: not useful for this study.');
  await page.getByRole('button', { name: 'Reject in draft', exact: true }).click(); await saved(page);
  await page.reload();
  await expect(page.getByText('Question 2 of 5', { exact: true })).toBeVisible();
  await expect(question(page)).toContainText('Synthetic guided rejection');
  await page.getByRole('button', { name: 'Previous Question', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Keep for Further Research', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Research question', { exact: true }).fill('Synthetic guided edited question?');
  await dialog.getByLabel('Attribution', { exact: true }).selectOption('inferred');
  await dialog.getByLabel('Explanation for your edits').fill('Synthetic wording correction, preserving original evidence.');
  await dialog.getByRole('button', { name: 'Apply edits to draft' }).click(); await saved(page);
  await page.reload();
  await expect(question(page).getByRole('heading', { level: 1 })).toHaveText('Synthetic guided edited question?');
  await page.getByRole('button', { name: /Review Summary/ }).click();
  await expect(page.getByText('1 kept · 1 rejected · 3 still pending', { exact: true })).toBeVisible();
  const papers = await request.get('/api/papers').then(r => r.json());
  const review = await request.get(`/api/papers/${papers.find((p: { question_count: number }) => p.question_count === 5).paper_id}/review`).then(r => r.json());
  expect(review.finalized).toBe(false);
  expect(review.document.items.every((i: { approved: boolean }) => !i.approved)).toBe(true);
  expect(review.approved_analysis).toBeNull();
  expect(external).toEqual([]);
  await page.screenshot({ path: testInfo.outputPath('guided-summary.png'), fullPage: true });
});

test('failed autosave is visible, survives reload and retries without dropping edits', async ({ page }) => {
  await startQuestions(page);
  await page.route('**/review/draft', route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'Synthetic database is temporarily unavailable.' }) }));
  await page.getByRole('button', { name: 'Keep for Further Research', exact: true }).click();
  await expect(page.locator('.guided-save[role="alert"]')).toContainText('Synthetic database is temporarily unavailable');
  page.once('dialog', dialog => dialog.accept()); // beforeunload only; failed draft has a browser recovery copy.
  await page.reload();
  await expect(page.locator('.guided-save')).toContainText('Recovered unsaved changes');
  await expect(page.getByRole('button', { name: 'Keep for Further Research', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.unroute('**/review/draft');
  await page.getByRole('button', { name: 'Retry saving', exact: true }).click(); await saved(page);
  await page.reload();
  await expect(page.locator('.guided-save')).toContainText('Progress saved automatically');
});

test('a lost save response is reconciled against the database without duplicate revisions', async ({ page, request }) => {
  await startQuestions(page);
  await page.route('**/review/draft', async route => { await route.fetch(); await route.abort('failed'); });
  await page.getByRole('button', { name: 'Keep for Further Research', exact: true }).click(); await saved(page);
  const id = page.url().split('/').at(-1);
  const history = await request.get(`/api/papers/${id}/history`).then(r => r.json());
  expect(history).toHaveLength(1);
});

test('overlap comparison supports keep both, undecided, keep one with reason and deliberate merge', async ({ page, request }) => {
  await startQuestions(page);
  await expect(page.getByText('This question may overlap with Question 2.', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Compare Questions', exact: true }).click();
  await expect(page.getByRole('dialog').locator('.comparison-grid > article')).toHaveCount(2);
  await page.getByRole('button', { name: 'Keep both', exact: true }).click(); await saved(page);
  await page.getByRole('button', { name: 'Compare Questions', exact: true }).click();
  await page.getByRole('button', { name: 'Leave undecided', exact: true }).click(); await saved(page);
  await expect(page.getByRole('button', { name: 'Keep for Further Research', exact: true })).toHaveAttribute('aria-pressed', 'false');
  await page.getByRole('button', { name: 'Compare Questions', exact: true }).click();
  await page.getByRole('button', { name: 'Keep only Question 1', exact: true }).click();
  await page.getByRole('dialog').getByLabel('Why are you rejecting this interpretation?').fill('Synthetic source comparison: question 1 covers my intended scope.');
  await page.getByRole('button', { name: 'Reject in draft', exact: true }).click(); await saved(page);
  await page.getByRole('button', { name: 'Compare Questions', exact: true }).click();
  await page.getByRole('button', { name: 'Merge them', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.locator('.merge-choices input:checked')).toHaveCount(2);
  await dialog.getByLabel('Research question', { exact: true }).fill('Synthetic consolidated guided question?');
  await dialog.getByLabel('Why this paper left it unanswered', { exact: true }).fill('Synthetic independent dataset evaluation remains unresolved.');
  await dialog.getByLabel('Why these formulations can be consolidated').fill('Synthetic researcher compared the scope and retained all distinct supporting passages.');
  await dialog.getByRole('button', { name: 'Consolidate into draft' }).click(); await saved(page);
  await page.reload();
  await expect(question(page)).toContainText('Synthetic consolidated guided question?');
  await expect(page.getByText('Question 1 of 4', { exact: true })).toBeVisible();
  const id = page.url().split('/').at(-1);
  const review = await request.get(`/api/papers/${id}/review`).then(r => r.json());
  const merged = review.document.items.find((i: ReviewItemShape) => i.source_claim_ids.length === 2);
  expect(merged.source_claim_ids).toHaveLength(2);
  expect(merged.proposed.evidence).toHaveLength(1); // exact same quotation/page in this fixture, deduplicated explicitly
  expect(review.bundle.claims.filter((c: { role: string }) => c.role === 'gaps')).toHaveLength(5);
  expect(review.finalized).toBe(false);
});
type ReviewItemShape = { source_claim_ids: string[] };

test('invalid page references remain visibly unchecked and cannot receive final approval', async ({ page }) => {
  await startQuestions(page);
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Physical PDF page').fill('999');
  await dialog.getByLabel('Explanation for your edits').fill('Synthetic invalid page to test evidence validation.');
  await dialog.getByRole('button', { name: 'Check quote locations' }).click();
  await expect(dialog.getByText('Page not available', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Apply edits to draft' }).click(); await saved(page);
  await expect(question(page).getByText('Source quotation not confirmed', { exact: true })).toBeVisible();
  await expect(question(page).getByText('Source quotation checked', { exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Keep for Further Research', exact: true }).click(); await saved(page);
  await page.getByRole('button', { name: /Understand the Paper/ }).click();
  await page.getByRole('checkbox', { name: 'Use this research objective in my review' }).first().check();
  await expect(page.locator('.guided-save')).toContainText('Progress saved automatically');
  await page.getByRole('button', { name: /Review Summary/ }).click();
  await page.getByRole('button', { name: 'Finalize Research Review', exact: true }).click();
  const approval = page.getByRole('dialog');
  await approval.getByLabel('Reviewer name').fill('Synthetic invalid-page reviewer');
  for (const checkbox of await approval.getByRole('checkbox').all()) await checkbox.check();
  await approval.getByRole('button', { name: 'Approve selected interpretations', exact: true }).click();
  await expect(approval.getByRole('alert')).toContainText('passages located on the original PDF pages');
});

test('missing analysis displays no invented findings or questions', async ({ page }) => {
  await openPaper(page, false);
  await expect(page.getByRole('heading', { name: 'The PDF is ready. AI analysis is not available yet.' })).toBeVisible();
  await expect(question(page)).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Read the original paper', exact: true })).toBeVisible();
});

test('final approval remains separate and enforces identity, attestations and explicit claim approvals', async ({ page, request }) => {
  await openPaper(page);
  await page.getByRole('checkbox', { name: 'Use this research objective in my review' }).first().check();
  await expect(page.locator('.guided-save')).toContainText('Progress saved automatically');
  await page.getByRole('button', { name: 'Review Questions', exact: true }).click();
  await page.getByRole('button', { name: 'Keep for Further Research', exact: true }).click(); await saved(page);
  await page.getByRole('button', { name: /Review Summary/ }).click();
  await page.getByRole('button', { name: 'Finalize Research Review', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Reviewer name').fill('Synthetic guided browser reviewer');
  await dialog.getByRole('button', { name: 'Approve selected interpretations', exact: true }).click();
  await expect(dialog.getByRole('alert')).toContainText('explicitly confirm PDF identity');
  for (const checkbox of await dialog.locator('.attestations input').all()) await checkbox.check();
  await dialog.getByRole('button', { name: 'Approve selected interpretations', exact: true }).click();
  await expect(dialog.getByRole('alert')).toContainText('Every selected claim requires explicit approval');
  for (const checkbox of await dialog.locator('.approval-items input').all()) await checkbox.check();
  await dialog.getByRole('button', { name: 'Approve selected interpretations', exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator('.guided-save')).toContainText('Review finalized');
  const id = page.url().split('/').at(-1);
  const review = await request.get(`/api/papers/${id}/review`).then(r => r.json());
  expect(review.finalized).toBe(true);
  expect(review.approved_analysis.status).toBe('researcher_reviewed_from_segment_results');
  expect(review.document.reviewer).toBe('Synthetic guided browser reviewer');
});

test('guided final approval enforces the existing three-question maximum', async ({ page }) => {
  await openPaper(page);
  await page.getByRole('checkbox', { name: 'Use this research objective in my review' }).first().check();
  await expect(page.locator('.guided-save')).toContainText('Progress saved automatically');
  await page.getByRole('button', { name: 'Review Questions', exact: true }).click();
  for (let n = 0; n < 4; n++) {
    await page.getByRole('button', { name: 'Keep for Further Research', exact: true }).click(); await saved(page);
    if (n < 3) await page.getByRole('button', { name: 'Next Question', exact: true }).click();
  }
  await page.getByRole('button', { name: /Review Summary/ }).click();
  await expect(page.getByText('4 kept · 0 rejected · 1 still pending', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Finalize Research Review', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Reviewer name').fill('Synthetic maximum-question reviewer');
  for (const checkbox of await dialog.getByRole('checkbox').all()) await checkbox.check();
  await dialog.getByRole('button', { name: 'Approve selected interpretations', exact: true }).click();
  await expect(dialog.getByRole('alert')).toContainText('at most three gaps');
});

test('guided question controls and comparison remain usable on a narrow screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await startQuestions(page);
  await expect(page.getByRole('button', { name: 'Keep for Further Research', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole('button', { name: 'Compare Questions', exact: true }).click();
  await expect(page.getByRole('dialog').getByRole('button', { name: 'Keep both', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
