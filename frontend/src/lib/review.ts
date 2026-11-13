import type { Claim, Interpretation, PaperSummary, ReviewDocument, ReviewItem } from '../types';

export const roleNames = { research_objective: 'Research objective', main_findings: 'Finding', limitations: 'Limitation', future_research: 'Future research', gaps: 'Research question' };
export const wording = (value: Interpretation) => value.question || value.text || '';
export const date = (value?: string | null) => value && !Number.isNaN(new Date(value).getTime()) ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : 'Date not recorded';
export const humanize = (value: string) => value.replaceAll('_', ' ').replace(/^./, x => x.toUpperCase());
export const originLabel = (value: string) => value.startsWith('Technically validated Gemini analysis recovered offline') ? 'Recovered Gemini analysis' : value.startsWith('External ChatGPT') ? 'External ChatGPT assistance' : value;
export const publicationLabel = (values?: string[]) => (values || ['unknown']).map(v => (({ published_version_reported_peer_review_unverified: 'Published version · peer review unverified', synthetic_fixture: 'Synthetic fixture', unknown: 'Publication status not recorded' } as Record<string, string>)[v] || humanize(v))).join(', ');
export const itemKey = (item: ReviewItem) => item.source_claim_ids.join(':');

export function changeItem(document: ReviewDocument, index: number, updates: Partial<ReviewItem>): ReviewDocument {
  const copy = structuredClone(document);
  copy.finalize = false;
  copy.items[index] = { ...copy.items[index], ...updates, approved: updates.approved ?? false };
  if (updates.proposed || updates.source_claim_ids) copy.attestations.checked_evidence_and_attribution = false;
  if (updates.decision === 'select' && copy.items[index].role === 'research_objective') {
    copy.items.forEach((item, i) => { if (i !== index && item.role === 'research_objective') { item.decision = 'pending'; item.approved = false; } });
  }
  return copy;
}

export function mergeItems(document: ReviewDocument, indexes: number[], proposed: Interpretation, comment: string): ReviewDocument {
  if (indexes.length < 2 || !comment.trim()) throw new Error('Choose at least two formulations and explain your consolidation.');
  const chosen = indexes.map(i => document.items[i]);
  if (chosen.some(i => i.role !== 'gaps')) throw new Error('Only research questions can be merged here.');
  const copy = structuredClone(document);
  const ids = [...new Set(chosen.flatMap(i => i.source_claim_ids))];
  const first = Math.min(...indexes);
  copy.items[first] = { source_claim_ids: ids, role: 'gaps', decision: 'select', approved: false, proposed: structuredClone(proposed), comment };
  copy.items = copy.items.filter((_, i) => i === first || !indexes.includes(i));
  copy.finalize = false;
  copy.attestations.checked_evidence_and_attribution = false;
  return copy;
}

export function combinedEvidence(items: ReviewItem[]) {
  return items.flatMap(i => i.proposed.evidence).filter((e, index, all) => all.findIndex(x => x.page_number === e.page_number && x.quote === e.quote) === index);
}

export function originals(item: ReviewItem, claims: Claim[]) { return claims.filter(c => item.source_claim_ids.includes(c.claim_id)); }

export function matchesPaper(p: PaperSummary, query: string, filter: string) {
  const text = [p.paper.title, ...p.paper.authors, p.paper.doi, p.paper.year].join(' ').toLowerCase();
  if (!text.includes(query.toLowerCase())) return false;
  const category = p.paper.relevance_category || 'unclassified';
  switch (filter) {
    case 'core': return ['core', 'core_research'].includes(category);
    case 'background': return ['background', 'related', 'related_background', 'background_related'].includes(category);
    case 'pdf': return p.pdf_available;
    case 'no_pdf': return !p.pdf_available;
    case 'analyzed': return ['analyzed', 'researcher_reviewed'].includes(p.analysis_status);
    case 'not_analyzed': return !['analyzed', 'researcher_reviewed'].includes(p.analysis_status);
    case 'awaiting': return p.awaiting_questions > 0;
    case 'reviewed': return p.review_status === 'reviewed';
    default: return true;
  }
}
