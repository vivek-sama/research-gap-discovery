import { describe, expect, it, vi } from 'vitest';
import { GuidedDraft, recoveryKey, sameDocument } from './guidedDraft';
import { checkedItem, overlapPairs } from './guidedReview';
import { changeItem, mergeItems, combinedEvidence } from './review';
import type { ReviewDocument, ReviewResult } from '../types';

function fixture(): ReviewResult & { document: ReviewDocument } {
  const document: ReviewDocument = { paper_id: 'synthetic-paper', review_source_id: 'synthetic-bundle', reviewer: '', finalize: false,
    attestations: { checked_pdf_identity: false, checked_evidence_and_attribution: false, understood_literature_verification_pending: false },
    items: [1, 2].map(n => ({ source_claim_ids: [`claim-${n}`], role: 'gaps', decision: 'pending', approved: false, comment: '',
      proposed: { question: `Synthetic question ${n}?`, kind: 'inferred', reason_unanswered: 'Synthetic unresolved issue.', evidence: [{ quote: 'Synthetic quotation.', page_number: n }] } })) };
  return { document, revision_id: null, saved_at: null, finalized: false, validation: [], approved_analysis: null,
    bundle: { paper_id: document.paper_id, paper: { title: 'Synthetic paper', authors: ['Fixture'], year: 2025 }, status: 'segments_saved', original_segments: [],
      claims: document.items.map(i => ({ claim_id: i.source_claim_ids[0], role: i.role, original: structuredClone(i.proposed), source_segments: [1], checkpoint_keys: [],
        validated: { warnings: [], evidence: i.proposed.evidence.map(e => ({ ...e, validation_status: 'verified_quote' })), validation_status: 'verified_quote' } })),
      duplicate_hints: [{ claim_ids: ['claim-1', 'claim-2'], type: 'possible_overlap', action: 'compare' }] } };
}
const receipt = { revision_id: 'revision-1', saved_at: '2026-11-03T00:00:00Z', finalized: false, validation: [] };
function storage() {
  const values = new Map<string, string>();
  return { getItem: (key: string) => values.get(key) || null, setItem: (key: string, value: string) => { values.set(key, value); }, removeItem: (key: string) => { values.delete(key); } };
}
const sendMock = () => {
  const mock = vi.fn<(path: string, body?: unknown) => Promise<unknown>>();
  return mock as typeof mock & typeof import('./api').request;
};

describe('guided drafts use existing storage without approving research', () => {
  it('automatically saves Keep and only acknowledges a successful write', async () => {
    const store = storage(), send = sendMock().mockResolvedValue(receipt);
    const session = new GuidedDraft(fixture(), 'test', store, send);
    await session.change(doc => changeItem(doc, 0, { decision: 'select' }));
    expect(send).toHaveBeenCalledExactlyOnceWith('/api/papers/synthetic-paper/review/draft', expect.objectContaining({ base_revision: null, document: expect.objectContaining({ finalize: false }) }));
    expect(session.getSnapshot().document.items[0]).toMatchObject({ decision: 'select', approved: false });
    expect(session.getSnapshot()).toMatchObject({ dirty: false, busy: false, revision_id: 'revision-1', finalized: false });
    expect(store.getItem('test')).toBeNull();
  });
  it('preserves failed edits across reload, then retries using the original base revision', async () => {
    const store = storage(), send = sendMock().mockRejectedValue(new Error('Synthetic save failure'));
    const session = new GuidedDraft(fixture(), 'test', store, send);
    await session.change(doc => changeItem(doc, 1, { decision: 'reject', comment: 'Synthetic rejection reason.' }));
    expect(session.getSnapshot()).toMatchObject({ dirty: true, error: 'Synthetic save failure' });
    const restored = new GuidedDraft(fixture(), 'test', store, send);
    expect(restored.getSnapshot().document.items[1]).toMatchObject({ decision: 'reject', comment: 'Synthetic rejection reason.' });
    expect(restored.getSnapshot().error).toContain('Recovered unsaved changes');
    send.mockResolvedValue(receipt);
    await restored.save();
    expect(restored.getSnapshot().dirty).toBe(false);
  });
  it('reconciles a committed write with a lost response without duplicate history writes', async () => {
    const initial = fixture(), store = storage(), send = sendMock();
    const saved = changeItem(initial.document, 0, { decision: 'select' });
    send.mockRejectedValueOnce(new Error('Response lost')).mockResolvedValueOnce({ ...initial, ...receipt, document: saved });
    const session = new GuidedDraft(initial, 'test', store, send);
    await session.change(() => saved);
    expect(send).toHaveBeenCalledTimes(2);
    expect(send.mock.calls[1]).toEqual(['/api/papers/synthetic-paper/review']);
    expect(session.getSnapshot()).toMatchObject({ dirty: false, revision_id: 'revision-1', error: '' });
    expect(store.getItem('test')).toBeNull();
  });
  it('never overwrites a conflicting newer revision or drops the recovery copy', async () => {
    const store = storage(), initial = fixture(), send = sendMock().mockRejectedValue(new Error('Newer review exists'));
    const first = new GuidedDraft(initial, 'test', store, send);
    await first.change(doc => changeItem(doc, 0, { decision: 'select' }));
    const session = new GuidedDraft({ ...initial, ...receipt }, 'test', store, send);
    expect(session.getSnapshot().error).toContain('newer review');
    expect(session.getSnapshot().revision_id).toBeNull();
    expect(store.getItem('test')).not.toBeNull();
    send.mockResolvedValue({ ...initial, ...receipt });
    await session.reloadSaved();
    expect(session.getSnapshot().document).toEqual(initial.document);
    expect(store.getItem('test')).toBeNull();
  });
  it('blocks overlapping writes while a save is in flight', async () => {
    let resolve!: (value: unknown) => void;
    const send = sendMock().mockImplementation(() => new Promise(r => { resolve = r; }));
    const session = new GuidedDraft(fixture(), 'test', storage(), send);
    const first = session.change(doc => changeItem(doc, 0, { decision: 'select' }));
    await session.change(doc => changeItem(doc, 1, { decision: 'select' }));
    expect(send).toHaveBeenCalledTimes(1);
    resolve(receipt); await first;
    expect(session.getSnapshot().document.items[1].decision).toBe('pending');
  });
  it('warns when browser backup storage fails while retaining edits and retry', async () => {
    const store = storage(); store.setItem = () => { throw new Error('Quota'); };
    const session = new GuidedDraft(fixture(), 'test', store, sendMock().mockRejectedValue(new Error('Offline')));
    await session.change(doc => changeItem(doc, 0, { decision: 'select' }));
    expect(session.getSnapshot().recovery).toContain('Keep this window open');
    expect(session.getSnapshot().dirty).toBe(true);
  });
  it('isolates recovery by real/synthetic source and analysis identity', () => {
    expect(recoveryKey('real', 'paper', 'bundle')).not.toBe(recoveryKey('synthetic', 'paper', 'bundle'));
    expect(recoveryKey('real', 'paper', 'old')).not.toBe(recoveryKey('real', 'paper', 'new'));
    const store = storage(); store.setItem('test', JSON.stringify({ document: { ...fixture().document, paper_id: 'other' }, base_revision: null }));
    const session = new GuidedDraft(fixture(), 'test', store, sendMock());
    expect(session.getSnapshot().document.paper_id).toBe('synthetic-paper');
    expect(session.getSnapshot().recovery).toContain('cannot be read');
    expect(store.getItem('test')).not.toBeNull();
  });
  it('keeps approval explicit and never retries a failed finalization', async () => {
    const initial = fixture(), send = sendMock().mockRejectedValue(new Error('Evidence not checked'));
    const session = new GuidedDraft(initial, 'test', storage(), send);
    await expect(session.finalize({ ...initial.document, finalize: true })).rejects.toThrow('Evidence not checked');
    expect(send.mock.calls[0][0]).toContain('/review/finalize');
    expect(send.mock.calls[0][1]).toMatchObject({ confirm_final_approval: true });
    expect(send.mock.calls.filter(call => call[0].endsWith('/finalize'))).toHaveLength(1);
    expect(session.getSnapshot().finalized).toBe(false);
  });
});

it('does not transfer quote checks to edited wording, quotations or page numbers', () => {
  const f = fixture(), item = f.document.items[0];
  expect(checkedItem(item, f.bundle, []).evidence[0].validation_status).toBe('verified_quote');
  item.proposed.evidence[0].page_number = 999;
  expect(checkedItem(item, f.bundle, []).evidence).toEqual([]);
  expect(checkedItem(item, f.bundle, []).warnings[0]).toContain('not been checked');
});
it('suggests overlap without merging and removes resolved hints after a deliberate merge', () => {
  const f = fixture();
  expect(overlapPairs(f.document, f.bundle)).toEqual([[0, 1]]);
  const merged = mergeItems(f.document, [0, 1], { ...f.document.items[0].proposed, evidence: combinedEvidence(f.document.items) }, 'Compared synthetic source meanings.');
  expect(overlapPairs(merged, f.bundle)).toEqual([]);
  expect(merged.items[0].source_claim_ids).toEqual(['claim-1', 'claim-2']);
  expect(merged.items[0].proposed.evidence).toHaveLength(2);
});
it('compares saved documents independently of JSON object ordering', () => {
  expect(sameDocument({ b: [1, 2], a: 'x' }, { a: 'x', b: [1, 2] })).toBe(true);
  expect(sameDocument({ b: [1, 2] }, { b: [2, 1] })).toBe(false);
});
