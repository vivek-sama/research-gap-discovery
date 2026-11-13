import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import ExecutionPreview from './ExecutionPreview';
import type { ExecutionPreview as Preview } from '../lib/sessions';

const preview: Preview = { execution_id: 'execution-synthetic', request_key: 'synthetic-key', state: 'prepared',
  stage: 'reviewing_selected_papers', stages: [{ stage: 'preparing_research', at: 'synthetic' }],
  inventory: [{ paper_id: 'synthetic-paper', title: 'SYNTHETIC source', status: 'interpretation_available', external_draft: true }],
  provider: 'Google Gemini', model: 'gemini-3.5-flash-lite', expected_requests: 1, maximum_permitted_requests: 0,
  independent_free_tier_confirmed: false, can_execute: false, blockers: ['No separately approved allowance.'], simulated: false,
  actual_provider_attempts: 0, simulated_provider_attempts: 0, validation: 'not_run', completed_at: null };

it('blocked preview explains source reuse and billing confirmation without creating client budget controls', () => {
  const html = renderToStaticMarkup(<ExecutionPreview sessionId="synthetic" preview={preview} onComplete={() => {}}/>);
  expect(html).toContain('provisional external draft'); expect(html).toContain('New cross-paper analysis required');
  expect(html).toContain('A browser checkbox cannot verify provider billing'); expect(html).toContain('No separately approved allowance');
  expect(html).toContain('<fieldset class="paper-selection">'); expect(html).not.toContain('type="number"');
  expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Authorize and run analysis<\/button>/);
  expect(html).not.toContain('progressbar'); expect(html).not.toContain('100%');
});

it('an in-flight execution still locks its authorization inputs against resubmission', () => {
  const html = renderToStaticMarkup(<ExecutionPreview sessionId="synthetic" preview={{ ...preview, state: 'running' }} onComplete={() => {}}/>);
  expect(html).toContain('<fieldset class="paper-selection" disabled=""');
  expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Authorize and run analysis<\/button>/);
});

it('synthetic completed output remains explicitly simulated and unverified', () => {
  const html = renderToStaticMarkup(<ExecutionPreview sessionId="synthetic" preview={{ ...preview, state: 'ready', stage: 'research_ready', simulated: true, simulated_provider_attempts: 1 }} onComplete={() => {}}/>);
  expect(html).toContain('SIMULATED offline provider output'); expect(html).toContain('0 external provider attempts');
  expect(html).toContain('Literature verification has not been performed'); expect(html).not.toContain('Authorize and run');
});

it('invalid evidence has a visible failure and no retry or success control', () => {
  const html = renderToStaticMarkup(<ExecutionPreview sessionId="synthetic" preview={{ ...preview, state: 'validation_failed', error_category: 'unknown_claim', quarantine_id: 'synthetic-quarantine' }} onComplete={() => {}}/>);
  expect(html).toContain('role="alert"'); expect(html).toContain('unknown_claim'); expect(html).toContain('quarantine');
  expect(html).not.toContain('Authorize and run'); expect(html).not.toContain('Research ready');
});

it('a consumed authorization is shown as zero remaining rather than another available request', () => {
  const html = renderToStaticMarkup(<ExecutionPreview sessionId="synthetic" preview={{ ...preview, state: 'validation_failed', actual_provider_attempts: 1, maximum_permitted_requests: 1, remaining_permitted_requests: 0 }} onComplete={() => {}}/>);
  expect(html).toContain('Original analysis failed citation validation');
  expect(html).toContain('Requests remaining in the recorded allowance: 0.');
  expect(html).not.toContain('Authorize and run analysis');
});
