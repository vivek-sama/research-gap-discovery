import { test, expect, type Page } from '@playwright/test';

test.describe.configure({ mode: 'serial' });
const questions = (page: Page) => page.locator('[data-testid="interpretation-card"][data-role="gaps"]');
async function save(page: Page) {
  await page.getByRole('button', { name: 'Save Draft', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Draft saved locally.' })).toBeVisible();
}

test('API error state gives a working retry without fabricated counts', async ({ page }) => {
  await page.route('**/api/dashboard', route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'Synthetic local database temporarily unavailable.' }) }));
  await page.goto('/');
  await expect(page.getByRole('alert')).toContainText('Synthetic local database temporarily unavailable.');
  await page.unroute('**/api/dashboard');
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByRole('heading', { name: 'A clearer path to your next question.' })).toBeVisible();
});

test('review flow saves, reloads, edits, rejects, merges and explicitly approves synthetic data only', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByText('Synthetic demonstration — invented fixture papers', { exact: false })).toBeVisible();
  await expect(page.locator('.stat-card').filter({ hasText: 'Papers Discovered' }).locator('strong')).toHaveText('2');
  await expect(page.locator('.stat-card').filter({ hasText: 'Candidate Research Gaps' }).locator('strong')).toHaveText('5');
  await page.getByRole('link', { name: 'Paper Library', exact: true }).first().click();
  await page.getByRole('textbox', { name: 'Search papers' }).fill('no saved analysis');
  await expect(page.locator('.library-card')).toHaveCount(1);
  await page.locator('.library-card h2 a').click();
  await expect(page.getByRole('heading', { name: 'The PDF is ready. AI analysis is not available yet.' })).toBeVisible();
  await expect(questions(page)).toHaveCount(0);
  await page.getByRole('button', { name: 'Original PDF', exact: true }).first().click();
  await expect(page.locator('iframe')).toHaveAttribute('src', /\/api\/papers\/paper-[a-f0-9]+\/pdf#page=1/);
  await page.getByRole('link', { name: 'Dashboard', exact: true }).click();
  await page.getByRole('link', { name: 'Review 5 questions' }).click();
  await expect(questions(page)).toHaveCount(5);
  await questions(page).first().getByRole('button', { name: 'Keep', exact: true }).click();
  await expect(questions(page).first().getByRole('checkbox')).not.toBeChecked();
  await save(page);
  await page.reload();
  await expect(questions(page).first()).toContainText('Kept in draft');
  await expect(page.getByRole('button', { name: 'Save Draft', exact: true })).toBeDisabled();
  await questions(page).first().locator('.passage-button').first().click();
  await expect(page.locator('.extracted-page mark')).toContainText('Future research should test AI investment decision accuracy');

  await questions(page).first().getByRole('button', { name: 'Edit', exact: true }).click();
  let dialog = page.getByRole('dialog');
  await dialog.getByLabel('Research question', { exact: true }).fill('Synthetic edited question for persistence?');
  await dialog.getByLabel('Attribution', { exact: true }).selectOption('inferred');
  await dialog.getByLabel('Explanation for your edits').fill('Synthetic browser wording and attribution correction.');
  await dialog.getByRole('button', { name: 'Check quote locations' }).click();
  await expect(dialog.getByText('Located on this page', { exact: true })).toBeVisible();
  await dialog.getByRole('button', { name: 'Apply edits to draft' }).click();
  await save(page);
  await page.reload();
  await expect(questions(page).first()).toContainText('Synthetic edited question for persistence?');
  await questions(page).nth(1).getByRole('button', { name: 'Reject', exact: true }).click();
  dialog = page.getByRole('dialog');
  await dialog.getByLabel('Why are you rejecting this interpretation?').fill('Synthetic browser rejection: insufficient interpretation support.');
  await dialog.getByRole('button', { name: 'Reject in draft' }).click();
  await save(page);

  await questions(page).first().getByRole('button', { name: 'Merge', exact: true }).click();
  dialog = page.getByRole('dialog');
  await dialog.locator('.merge-choices input').nth(2).check();
  await dialog.getByLabel('Research question', { exact: true }).fill('Synthetic combined question for browser review?');
  await dialog.getByLabel('Why this paper left it unanswered').fill('Synthetic independent-data evaluation remains incomplete.');
  await dialog.getByLabel('Why these formulations can be consolidated').fill('Synthetic browser comparison preserved both original source IDs and passages.');
  await dialog.getByRole('button', { name: 'Consolidate into draft' }).click();
  await expect(questions(page)).toHaveCount(4);
  await expect(questions(page).first().locator('.passage-button')).toHaveCount(2);
  await save(page);
  await page.reload();
  await expect(questions(page)).toHaveCount(4);
  await expect(questions(page).first()).toContainText('Synthetic combined question for browser review?');

  await page.getByRole('button', { name: 'Finalize Review', exact: true }).click();
  dialog = page.getByRole('dialog');
  await dialog.getByLabel('Reviewer name').fill('Synthetic browser reviewer');
  for (const checkbox of await dialog.getByRole('checkbox').all()) await checkbox.check();
  await dialog.getByRole('button', { name: 'Approve selected interpretations' }).click();
  await expect(dialog.getByRole('alert')).toContainText('one objective');
  await dialog.getByRole('button', { name: 'Continue reviewing' }).click();
  await page.getByRole('button', { name: 'Overview', exact: true }).first().click();
  await page.locator('[data-role="research_objective"]').first().getByRole('button', { name: 'Keep', exact: true }).click();
  await page.getByRole('button', { name: 'Finalize Review', exact: true }).click();
  dialog = page.getByRole('dialog');
  await dialog.getByLabel('Reviewer name').fill('Synthetic browser reviewer');
  for (const checkbox of await dialog.getByRole('checkbox').all()) await checkbox.check();
  await dialog.getByRole('button', { name: 'Approve selected interpretations' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Review finalized.' })).toBeVisible();
  await page.reload();
  await expect(page.getByText('Researcher review finalized', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Review History', exact: true }).click();
  await expect(page.locator('.history-card')).toHaveCount(5);
  await page.getByRole('link', { name: 'Research Opportunities', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'No saved research opportunities yet' })).toBeVisible();
  await page.getByRole('link', { name: 'Reports', exact: true }).click();
  await page.getByRole('button', { name: 'Generate Report', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Your new report is ready.' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open HTML' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Download Excel' })).toBeVisible();
  const popup = page.waitForEvent('popup');
  await page.getByRole('link', { name: 'Open HTML' }).click();
  const report = await popup;
  await expect(report.getByText('SYNTHETIC DEMONSTRATION', { exact: false }).first()).toBeVisible();
});

test('mobile navigation remains usable and has no horizontal page overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Toggle navigation' }).click();
  await page.getByRole('link', { name: 'Paper Library', exact: true }).click();
  await expect(page.getByRole('textbox', { name: 'Search papers' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
