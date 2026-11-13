import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import ResearchReport from './ResearchReport';
import type { ReportDocument } from '../types';

function document(): ReportDocument {
  return { title: 'Synthetic research report', topic: 'Synthetic software fixture', created_at: '2026-11-03T08:00:00Z', date_label: 'Nov 03, 2026 · 08:00 UTC',
    kind: 'synthetic', state: 'Research review in progress', notice: 'Quotation matching checks location, not meaning.',
    counts: { papers: 1, acquired_pdfs: 1, completed_ai_papers: 0, segment_papers: 1, saved_segments: 1,
      original_question_formulations: 1, approved_questions: 0, approved_findings: 0, reviewed_papers: 0 },
    summary: ['No final researcher-approved conclusions are available.'], papers: [], findings: [], context: [], opportunities: [],
    questions: [{ entry_id: 'synthetic-entry', role: 'gaps', role_label: 'Research question', text: 'Synthetic unresolved question?', attribution: 'Inferred interpretation',
      reason: 'Synthetic evaluation is incomplete.', paper_id: 'synthetic-paper', paper_title: 'Synthetic source paper', paper_year: 2025, doi: null,
      approved: false, decision: 'pending', review_label: 'Provisional interpretation', needs_review: true, notes: '',
      evidence: [{ quote: 'Synthetic supporting passage.', page_number: 7, location_status: 'Quotation located on the recorded page' }] }],
    methodology: ['Saved snapshot only.'], limitations: ['Synthetic fixture, not academic findings.'],
    technical_appendix: { fields: [{ label: 'PDF hash', value: 'synthetic-private-hash' }], warnings: ['Synthetic detailed diagnostic'], papers: [] },
  };
}
it('shows provisional status, source quotation and physical page without inventing conclusions', () => {
  const html = renderToStaticMarkup(<ResearchReport document={document()}/>);
  expect(html).toContain('Research review in progress'); expect(html).toContain('Provisional interpretation');
  expect(html).toContain('Synthetic supporting passage.'); expect(html).toContain('Physical PDF page 7');
  expect(html).toContain('No final researcher-approved conclusions are available.');
  expect(html).toContain('No approved research opportunities are available');
  expect(html).toContain('Open paper workspace');
});
it('keeps audit details and detailed warnings collapsed by default', () => {
  const html = renderToStaticMarkup(<ResearchReport document={document()}/>);
  const [primary, audit] = html.split('<details class="report-technical-appendix">');
  expect(primary).not.toContain('synthetic-private-hash'); expect(primary).not.toContain('Synthetic detailed diagnostic');
  expect(audit).toContain('synthetic-private-hash');
  expect(html).not.toContain('class="report-technical-appendix" open');
  expect(html).not.toContain('<pre>');
});
it('renders explicitly approved interpretations distinctly and escapes untrusted source text', () => {
  const doc = document();
  doc.questions[0].approved = true; doc.questions[0].review_label = 'Researcher approved';
  doc.questions[0].text = '<script>alert("synthetic")</script>';
  const html = renderToStaticMarkup(<ResearchReport document={doc}/>);
  expect(html).toContain('data-approval="approved"'); expect(html).toContain('Researcher approved');
  expect(html).toContain('&lt;script&gt;'); expect(html).not.toContain('<script>');
});
