import { describe, expect, it } from 'vitest';
import { changeItem, combinedEvidence, matchesPaper, mergeItems } from './review';
import type { PaperSummary, ReviewDocument } from '../types';

function document(): ReviewDocument {
  return { paper_id: 'synthetic-paper', review_source_id: 'synthetic-source', reviewer: '', finalize: false,
    attestations: { checked_pdf_identity: false, checked_evidence_and_attribution: true, understood_literature_verification_pending: false },
    items: [1, 2, 3].map(i => ({ source_claim_ids: [`synthetic-claim-${i}`], role: 'gaps', decision: 'pending', approved: false,
      proposed: { question: `Synthetic question ${i}?`, kind: 'explicit', reason_unanswered: 'Synthetic unresolved condition.', evidence: [{ quote: `Synthetic quote ${i}.`, page_number: i }] }, comment: '' })) };
}

describe('review interactions keep research approval explicit', () => {
  it('Keep selects for the draft without approving or changing original state', () => {
    const original = document();
    const kept = changeItem(original, 0, { decision: 'select' });
    expect(kept.items[0].decision).toBe('select');
    expect(kept.items[0].approved).toBe(false);
    expect(kept.finalize).toBe(false);
    expect(original.items[0].decision).toBe('pending');
  });
  it('edits clear prior per-item approval and evidence attestation', () => {
    const value = document(); value.items[0].approved = true;
    const changed = changeItem(value, 0, { proposed: { ...value.items[0].proposed, kind: 'inferred' }, comment: 'Corrected synthetic attribution.' });
    expect(changed.items[0].approved).toBe(false);
    expect(changed.attestations.checked_evidence_and_attribution).toBe(false);
  });
  it('explicit item approval changes only that checkbox', () => {
    const changed = changeItem(document(), 0, { approved: true });
    expect(changed.items[0].approved).toBe(true);
    expect(changed.finalize).toBe(false);
    expect(changed.items[1].approved).toBe(false);
  });
  it('merging retains all source IDs, evidence and original input', () => {
    const value = document();
    const before = structuredClone(value);
    const evidence = combinedEvidence(value.items);
    const merged = mergeItems(value, [0, 1, 2], { question: 'Synthetic combined question?', kind: 'inferred', reason_unanswered: 'Synthetic comparison.', evidence }, 'Researcher compared all synthetic formulations.');
    expect(merged.items).toHaveLength(1);
    expect(merged.items[0].source_claim_ids).toHaveLength(3);
    expect(merged.items[0].proposed.evidence).toHaveLength(3);
    expect(merged.items[0].approved).toBe(false);
    expect(value).toEqual(before);
  });
  it('does not silently discard more than three passages during comparison', () => {
    const items = document().items;
    items[0].proposed.evidence.push({ quote: 'Additional synthetic passage.', page_number: 4 });
    expect(combinedEvidence(items)).toHaveLength(4);
  });
  it('requires a meaningful consolidation explanation and multiple sources', () => {
    const d = document();
    expect(() => mergeItems(d, [0], d.items[0].proposed, 'Reason')).toThrow();
    expect(() => mergeItems(d, [0, 1], d.items[0].proposed, '  ')).toThrow();
  });
  it('choosing an objective deselects other objectives without approving it', () => {
    const d = document(); d.items[0].role = 'research_objective'; d.items[1].role = 'research_objective';
    d.items[1].decision = 'select'; d.items[1].approved = true;
    const next = changeItem(d, 0, { decision: 'select' });
    expect(next.items[1].decision).toBe('pending'); expect(next.items[1].approved).toBe(false);
    expect(next.items[0].approved).toBe(false);
  });
});

it('library filters distinguish saved segments from completed analysis', () => {
  const p = { paper: { title: 'Synthetic AI decisions', authors: ['Fixture'], year: 2025, relevance_category: 'core' }, pdf_available: true,
    analysis_status: 'segments_saved', awaiting_questions: 5, review_status: 'awaiting_review' } as PaperSummary;
  expect(matchesPaper(p, 'fixture', 'core')).toBe(true);
  expect(matchesPaper(p, '', 'analyzed')).toBe(false);
  expect(matchesPaper(p, '', 'not_analyzed')).toBe(true);
  expect(matchesPaper(p, '', 'awaiting')).toBe(true);
  expect(matchesPaper(p, '', 'reviewed')).toBe(false);
});
