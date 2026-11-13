import type { Bundle, ReviewDocument, ReviewItem, ReviewResult } from '../types';
import { itemKey } from './review';
import { sameDocument } from './guidedDraft';

export function checkedItem(item: ReviewItem, bundle: Bundle, validation: ReviewResult['validation']) {
  const saved = validation.find(v => itemKey(v) === itemKey(item) && sameDocument(v.proposed, item.proposed));
  if (saved) return saved.validated;
  const source = bundle.claims.find(c => item.source_claim_ids.length === 1 && c.claim_id === item.source_claim_ids[0] && sameDocument(c.original, item.proposed));
  return source?.validated || { evidence: [], warnings: ['The edited source quotation and attribution have not been checked yet.'] };
}
export function overlapPairs(document: ReviewDocument, bundle: Bundle): [number, number][] {
  const pairs = new Map<string, [number, number]>();
  for (const hint of bundle.duplicate_hints) {
    const indexes = document.items.flatMap((item, index) => item.role === 'gaps' && item.source_claim_ids.some(id => hint.claim_ids.includes(id)) ? [index] : []);
    indexes.forEach((a, n) => indexes.slice(n + 1).forEach(b => pairs.set(`${a}:${b}`, [a, b])));
  }
  return [...pairs.values()];
}
export type ReviewPosition = { step: number; question: string };
export function readPosition(key: string): ReviewPosition {
  try {
    const value = JSON.parse(localStorage.getItem(`${key}:position`) || 'null');
    if (value && [0, 1, 2].includes(value.step) && typeof value.question === 'string') return value;
  } catch { /* Position is optional; the saved research draft is independent. */ }
  return { step: 0, question: '' };
}
