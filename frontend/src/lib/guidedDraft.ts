import type { ReviewDocument, ReviewResult } from '../types';
import { request } from './api';

type Storage = Pick<globalThis.Storage, 'getItem' | 'setItem' | 'removeItem'>;
type Send = typeof request;
type Receipt = Pick<ReviewResult, 'revision_id' | 'saved_at' | 'finalized' | 'validation'>;
export interface DraftState extends Receipt {
  document: ReviewDocument; busy: boolean; dirty: boolean; error: string; recovery: string;
}
// Object key order is irrelevant when reconciling a response lost after commit.
export function sameDocument(a: unknown, b: unknown): boolean {
  const canonical = (value: unknown): unknown => Array.isArray(value) ? value.map(canonical) : value && typeof value === 'object'
    ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => [k, canonical(v)])) : value;
  return JSON.stringify(canonical(a)) === JSON.stringify(canonical(b));
}
export const recoveryKey = (source: string, paper: string, bundle: string) => `research-review:${source}:${paper}:${bundle}`;

function validBackup(value: ReviewDocument, initial: ReviewDocument) {
  const ids = new Set(initial.items.flatMap(i => i.source_claim_ids));
  return value && value.paper_id === initial.paper_id && value.review_source_id === initial.review_source_id && value.finalize === false
    && typeof value.reviewer === 'string' && value.attestations && Object.values(value.attestations).every(v => typeof v === 'boolean')
    && Array.isArray(value.items) && value.items.length > 0 && value.items.every(i => i && ['gaps', 'research_objective', 'main_findings', 'limitations', 'future_research'].includes(i.role)
      && ['pending', 'select', 'reject'].includes(i.decision) && typeof i.approved === 'boolean' && typeof i.comment === 'string'
      && Array.isArray(i.source_claim_ids) && i.source_claim_ids.length > 0 && i.source_claim_ids.every(id => ids.has(id))
      && i.proposed && ['text', 'question', 'reason_unanswered', 'kind'].every(k => i.proposed[k as keyof typeof i.proposed] === undefined || typeof i.proposed[k as keyof typeof i.proposed] === 'string')
      && Array.isArray(i.proposed.evidence) && i.proposed.evidence.every(e => typeof e.quote === 'string' && Number.isInteger(e.page_number)));
}

/** Serial autosaving adapter. Academic validation and approval remain in apply_review. */
export class GuidedDraft {
  private state: DraftState;
  private listeners = new Set<() => void>();
  constructor(initial: ReviewResult & { document: ReviewDocument }, private key: string, private storage: Storage | null, private send: Send = request) {
    this.state = { ...initial, document: structuredClone(initial.document), busy: false, dirty: false, error: '', recovery: '' };
    try {
      const raw = storage?.getItem(key);
      if (raw) {
        const backup = JSON.parse(raw);
        if (!validBackup(backup.document, initial.document) || !(backup.base_revision === null || typeof backup.base_revision === 'string')) throw new Error('Invalid recovery copy');
        if (sameDocument(backup.document, initial.document)) storage?.removeItem(key);
        else this.state = { ...this.state, document: backup.document, revision_id: backup.base_revision, dirty: true, finalized: false,
          error: backup.base_revision !== initial.revision_id ? 'A newer review was saved elsewhere. Your unsaved copy is preserved; reload the saved review before continuing.' : 'Recovered unsaved changes. Retry saving to store them in your research database.' };
      }
    } catch { this.state.recovery = 'Browser recovery is unavailable or its saved copy cannot be read. Keep this window open until your changes are saved.'; }
  }
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  getSnapshot = () => this.state;
  private update(value: Partial<DraftState>) { this.state = { ...this.state, ...value }; this.listeners.forEach(fn => fn()); }
  private backup() {
    try {
      if (!this.storage) throw new Error('No browser storage');
      this.storage.setItem(this.key, JSON.stringify({ document: this.state.document, base_revision: this.state.revision_id }));
    } catch { this.update({ recovery: 'Browser recovery is unavailable. Keep this window open until the database save succeeds.' }); }
  }
  private acknowledge(receipt: Receipt, document: ReviewDocument) {
    let recovery = '';
    try { this.storage?.removeItem(this.key); } catch { recovery = 'The database save succeeded, but the browser recovery copy could not be cleared.'; }
    this.update({ ...receipt, document, dirty: false, error: '', recovery });
  }
  async change(transform: (document: ReviewDocument) => ReviewDocument) {
    if (this.state.busy) return;
    const document = transform(structuredClone(this.state.document));
    document.finalize = false;
    if (!this.state.dirty && sameDocument(document, this.state.document)) return;
    this.update({ document, dirty: true, finalized: false }); this.backup();
    await this.save();
  }
  async save() {
    if (this.state.busy || !this.state.dirty) return;
    const document = this.state.document;
    this.update({ busy: true, error: '' });
    try {
      const result = await this.send<Receipt>(`/api/papers/${document.paper_id}/review/draft`, { document, base_revision: this.state.revision_id });
      this.acknowledge(result, document);
    } catch (error) {
      // Read before offering retry: the write may have succeeded even if its response was lost.
      try {
        const saved = await this.send<ReviewResult>(`/api/papers/${document.paper_id}/review`);
        if (saved.revision_id && !saved.finalized && sameDocument(saved.document, document)) { this.acknowledge(saved, document); return; }
      } catch { /* Preserve the recovery copy and original save error. */ }
      this.update({ error: error instanceof Error ? error.message : 'Your draft could not be saved. Retry saving.' });
    } finally { this.update({ busy: false }); }
  }
  async reloadSaved() {
    if (this.state.busy) return;
    this.update({ busy: true });
    try {
      const saved = await this.send<ReviewResult>(`/api/papers/${this.state.document.paper_id}/review`);
      if (!saved.document) throw new Error('The saved analysis is no longer available. Your unsaved copy is preserved.');
      this.acknowledge(saved, saved.document);
    } catch (error) { this.update({ error: error instanceof Error ? error.message : 'Unable to load the saved review.' }); }
    finally { this.update({ busy: false }); }
  }
  async finalize(document: ReviewDocument) {
    if (this.state.busy || this.state.dirty) throw new Error('Save your draft before final approval.');
    this.update({ busy: true });
    try {
      const receipt = await this.send<Receipt>(`/api/papers/${document.paper_id}/review/finalize`, { document, base_revision: this.state.revision_id, confirm_final_approval: true });
      this.acknowledge(receipt, document);
    } catch (error) {
      try {
        const saved = await this.send<ReviewResult>(`/api/papers/${document.paper_id}/review`);
        if (saved.finalized && sameDocument(saved.document, document)) { this.acknowledge(saved, document); return; }
      } catch { /* Final approval is never retried automatically. */ }
      throw error;
    } finally { this.update({ busy: false }); }
  }
}
