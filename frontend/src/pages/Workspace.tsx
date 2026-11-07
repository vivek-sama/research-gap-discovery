import { ExternalDraftNotice } from '../components/ExternalDraftNotice';
import { useCallback, useEffect, useState } from 'react';
import EvidenceViewer, { type PageSelection } from '../components/EvidenceViewer';
import { EditDialog, FinalizeDialog, MergeDialog, RejectDialog } from '../components/ReviewDialogs';
import { Badge, Empty, ErrorState, Icon, Loading, StatusBadge, safeExternal } from '../components/ui';
import { ApiError, request } from '../lib/api';
import { changeItem, date, itemKey, mergeItems, originals, publicationLabel, roleNames, wording } from '../lib/review';
import { useResource } from '../lib/useResource';
import type { Bundle, Claim, Evidence, PaperDetail, ReviewDocument, ReviewItem, ReviewResult, Revision, Role } from '../types';

type Tab = 'overview' | 'questions' | 'evidence' | 'pdf' | 'history';
const tabs: [Tab, string][] = [['overview', 'Overview'], ['questions', 'Research Questions'], ['evidence', 'Evidence'], ['pdf', 'Original PDF'], ['history', 'Review History']];
type Dialog = { type: 'edit' | 'reject' | 'merge'; index: number } | { type: 'finalize' } | null;

function InterpretationCard({ item, index, sources, validation, approved, overlap, disabled, onChange, onDialog, onEvidence }: {
  item: ReviewItem; index: number; sources: Claim[]; validation?: ReviewResult['validation'][number]; approved: boolean;
  overlap: boolean; disabled: boolean; onChange: (index: number, change: Partial<ReviewItem>) => void;
  onDialog: (value: Dialog) => void; onEvidence: (value: PageSelection) => void;
}) {
  const warnings = validation?.validated.warnings || [...new Set(sources.flatMap(c => c.validated.warnings))];
  return <article className={`interpretation-card decision-${item.decision}`} data-testid="interpretation-card" data-role={item.role}>
    <div className="card-topline"><div className="badge-row">{item.role === 'gaps' && <Badge tone={item.proposed.kind === 'explicit' ? 'blue' : 'violet'}>{item.proposed.kind === 'explicit' ? 'Explicit · author-stated candidate' : 'Inferred · interpretation'}</Badge>}{overlap && <Badge tone="amber">Possible overlap</Badge>}{item.source_claim_ids.length > 1 && <Badge>Consolidated formulation</Badge>}</div>{approved ? <Badge tone="green">Researcher approved</Badge> : <StatusBadge status={item.decision}/>}</div>
    <h3>{wording(item.proposed)}</h3>
    {item.proposed.reason_unanswered && <div className="question-explanation"><span>Why this paper left it unanswered</span><p>{item.proposed.reason_unanswered}</p></div>}
    {item.role === 'gaps' && <p className="small muted">Academic importance has not been independently assessed. Consider its fit with AI-assisted venture capital decisions.</p>}
    <div className="passage-list">{item.proposed.evidence.map((e, i) => <button className="passage-button" key={i} onClick={() => onEvidence({ page: e.page_number, quote: e.quote })}><blockquote>“{e.quote}”</blockquote><span><Icon name="book" size={15}/>Physical PDF page {e.page_number}<Icon name="arrow" size={15}/></span></button>)}{!item.proposed.evidence.length && <p className="warning-text">No supporting passage is recorded. Evidence is required for final approval.</p>}</div>
    {warnings.length > 0 && <details className="validation-warnings"><summary>Review source context · {warnings.length} validation note{warnings.length === 1 ? '' : 's'}</summary><ul>{warnings.map(w => <li key={w}>{w}</li>)}</ul></details>}
    <div className="card-actions"><button className={`button small ${item.decision === 'select' ? 'selected' : 'secondary'}`} disabled={disabled} aria-pressed={item.decision === 'select'} onClick={() => onChange(index, { decision: 'select' })}><Icon name="check" size={16}/>Keep</button><button className="button small secondary" disabled={disabled} onClick={() => onDialog({ type: 'edit', index })}>Edit</button>{item.role === 'gaps' && <button className="button small secondary" disabled={disabled} onClick={() => onDialog({ type: 'merge', index })}>Merge</button>}<button className="button small quiet" disabled={disabled} onClick={() => onDialog({ type: 'reject', index })}>Reject</button>{item.decision !== 'pending' && <button className="button small quiet" disabled={disabled} onClick={() => onChange(index, { decision: 'pending' })}>Leave pending</button>}</div>
    {item.decision === 'select' && <label className="item-approval"><input type="checkbox" disabled={disabled} checked={item.approved} onChange={e => onChange(index, { approved: e.target.checked })}/><span>I checked this interpretation and approve it for final review.</span></label>}
    {item.comment && <div className="review-comment"><strong>Your review note</strong><p>{item.comment}</p></div>}
    <details className="source-details"><summary>Original interpretation and source attribution</summary>{sources.map(c => <div key={c.claim_id}><p><strong>{wording(c.original)}</strong></p><p>{c.original.kind && `${c.original.kind === 'explicit' ? 'Explicit' : 'Inferred'} attribution · `}{c.source_segments.length ? `Source segments ${c.source_segments.join(', ')}` : 'External draft source'}</p>{c.original.evidence.map((e, i) => <button className="text-link" key={i} onClick={() => onEvidence({ page: e.page_number, quote: e.quote })}>Original passage · PDF page {e.page_number}<Icon name="arrow" size={14}/></button>)}</div>)}</details>
  </article>;
}

function History({ paperId, refresh }: { paperId: string; refresh: number }) {
  const result = useResource<Revision[]>(`/api/papers/${paperId}/history`, refresh);
  if (result.loading) return <Loading/>;
  if (result.error) return <ErrorState message={result.error} retry={result.reload}/>;
  if (!result.data?.length) return <Empty icon="clock" title="Your review history starts here">Save a draft to preserve your decisions. Every later revision is retained separately.</Empty>;
  return <section className="history-list"><h2>Review history</h2><p className="muted">Saved revisions are retained. A later draft does not replace an earlier finalized approval.</p>{[...result.data].reverse().map(r => <article className="panel history-card" key={r.revision_id}><div className="card-topline"><Badge tone={r.approved ? 'green' : 'blue'}>{r.approved ? 'Review finalized' : 'Draft saved'}</Badge><time>{date(r.created_at)}</time></div><h3>{r.reviewer || 'Reviewer not named in this draft'}</h3><p>{r.items.filter(i => i.decision === 'select').length} kept · {r.items.filter(i => i.decision === 'reject').length} rejected · {r.items.filter(i => i.changed_from_model).length} edited or consolidated</p><details><summary>View decisions and edits</summary>{r.items.filter(i => i.decision !== 'pending' || i.changed_from_model).map((i, n) => <div className="history-decision" key={n}><StatusBadge status={i.decision}/><p><strong>{wording(i.proposed)}</strong></p><p>{i.comment || 'Original interpretation retained.'}</p></div>)}<small className="muted">Revision {r.revision_id}</small></details></article>)}</section>;
}

export function TechnicalDetails({ bundle }: { bundle: Bundle }) {
  return <details className="technical-details"><summary><Icon name="settings" size={16}/>Technical details</summary><dl><dt>Original AI completion</dt><dd>{bundle.original_ai_analysis_status || 'No saved analysis'}</dd><dt>PDF SHA-256</dt><dd>{bundle.content_hash || 'Not available'}</dd><dt>Extraction version</dt><dd>{bundle.extraction_version || 'Not available'}</dd><dt>Extraction diagnostics</dt><dd><pre>{JSON.stringify(bundle.extraction_quality || {}, null, 2)}</pre></dd></dl>{bundle.original_segments.map(s => <details key={s.checkpoint_key}><summary>Source segment {s.segment_number}</summary><p>Requested model: {s.requested_model}</p><p>Provider-reported models: {s.provider_reported_models.join(', ') || 'Not recorded'}</p><p>Checkpoint: {s.checkpoint_key}</p><pre>{JSON.stringify(s.original_response, null, 2)}</pre></details>)}</details>;
}

export default function Workspace({ paperId, query, refresh, onDirty }: { paperId: string; query: string; refresh: number; onDirty: (value: boolean) => void }) {
  const params = new URLSearchParams(query);
  const startingTab = (params.get('tab') === 'questions' ? 'questions' : params.has('page') ? 'evidence' : 'overview') as Tab;
  const result = useResource<PaperDetail>(`/api/papers/${paperId}`, refresh);
  const [document, setDocument] = useState<ReviewDocument | null>(null);
  const [revision, setRevision] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [finalized, setFinalized] = useState(false);
  const [validation, setValidation] = useState<ReviewResult['validation']>([]);
  const [dirty, setDirty] = useState(false);
  const [tab, setTab] = useState<Tab>(startingTab);
  const [selection, setSelection] = useState<PageSelection>({ page: Number(params.get('page')) || 1, quote: params.get('quote') || '' });
  const [dialog, setDialog] = useState<Dialog>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [conflict, setConflict] = useState(false);
  const [notice, setNotice] = useState('');
  const [historyRefresh, setHistoryRefresh] = useState(0);
  const markDirty = useCallback((value: boolean) => { setDirty(value); onDirty(value); }, [onDirty]);
  useEffect(() => {
    if (!result.data) return;
    const review = result.data.review;
    setDocument(review?.document ? structuredClone(review.document) : null);
    setRevision(review?.revision_id || null); setSavedAt(review?.saved_at || null);
    setFinalized(review?.finalized || false); setValidation(review?.validation || []); markDirty(false);
    const p = new URLSearchParams(query);
    if (!p.has('page')) {
      const first = review?.document?.items.find(i => i.role === (startingTab === 'questions' ? 'gaps' : 'research_objective'))?.proposed.evidence[0];
      if (first) setSelection({ page: first.page_number, quote: first.quote });
    }
  }, [result.data, markDirty]); // Query navigation is handled separately to preserve a live draft.
  useEffect(() => {
    const p = new URLSearchParams(query);
    if (p.has('page')) { setSelection({ page: Number(p.get('page')) || 1, quote: p.get('quote') || '' }); setTab('evidence'); }
  }, [query]);

  function update(index: number, updates: Partial<ReviewItem>) {
    if (!document) return;
    setDocument(changeItem(document, index, updates)); markDirty(true); setNotice(''); setError('');
    setValidation([]);
  }
  function showEvidence(value: PageSelection) {
    setSelection(value);
    if (['pdf', 'history'].includes(tab) || window.matchMedia('(max-width:1100px)').matches) {
      setTab('evidence');
      window.requestAnimationFrame(() => window.document.querySelector('.workspace-tabs')?.scrollIntoView({ block: 'start' }));
    }
  }
  async function save(approve = false, finalDocument?: ReviewDocument) {
    if (!document) return;
    setBusy(true); setError(''); setConflict(false); setNotice('');
    const submitted = { ...structuredClone(finalDocument || document), finalize: approve };
    try {
      const body = { document: submitted, base_revision: revision, ...(approve ? { confirm_final_approval: true } : {}) };
      const saved = await request<{ revision_id: string; saved_at: string; finalized: boolean; validation: ReviewResult['validation'] }>(`/api/papers/${paperId}/review/${approve ? 'finalize' : 'draft'}`, body);
      setDocument(submitted); setRevision(saved.revision_id); setSavedAt(saved.saved_at); setFinalized(saved.finalized);
      setValidation(saved.validation); markDirty(false); setHistoryRefresh(v => v + 1); setDialog(null);
      setNotice(approve ? 'Review finalized. Your explicitly approved interpretations are saved with researcher-review provenance.' : 'Draft saved locally. You can close the browser and continue later. Nothing was academically approved by saving.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The review could not be saved. Your edits remain in this window.');
      setConflict(e instanceof ApiError && e.status === 409);
    } finally { setBusy(false); }
  }
  if (result.loading) return <Loading label="Opening paper workspace…"/>;
  if (result.error || !result.data) return <ErrorState message={result.error} retry={result.reload}/>;
  const detail = result.data;
  const bundle = detail.review?.bundle;
  const paper = detail.paper;
  const selected = document?.items.filter(i => i.decision === 'select') || [];
  const questionIndexes = document?.items.map((i, index) => ({ item: i, index })).filter(v => v.item.role === 'gaps') || [];
  const activeItem = dialog && dialog.type !== 'finalize' && document ? document.items[dialog.index] : null;
  const href = paper.doi ? safeExternal(`https://doi.org/${paper.doi}`) : undefined;
  function cards(role: Role) { return document?.items.map((item, index) => item.role === role && <InterpretationCard key={itemKey(item)} item={item} index={index}
    sources={originals(item, bundle?.claims || [])} validation={validation.find(v => itemKey(v) === itemKey(item))}
    approved={finalized && !dirty && item.decision === 'select' && item.approved}
    overlap={role === 'gaps' && !!bundle?.duplicate_hints.some(h => h.claim_ids.some(cid => item.source_claim_ids.includes(cid)))} disabled={busy}
    onChange={update} onDialog={setDialog} onEvidence={showEvidence}/>); }
  return <>
    <a className="back-link" href="#/library">← Back to paper library</a>
    <header className="workspace-heading"><div className="badge-row"><Badge>{paper.year || 'Year not recorded'}</Badge><StatusBadge status={finalized && !dirty ? 'researcher_reviewed' : detail.analysis_status}/>{dirty && <Badge tone="amber">Unsaved changes</Badge>}</div><h1>{paper.title}</h1><p>{paper.authors.join(', ') || 'Authors not recorded'}</p><div className="workspace-meta">{href && <a href={href} target="_blank" rel="noreferrer">DOI {paper.doi}<Icon name="external" size={13}/></a>}<span>{detail.pdf_pages ? `${detail.pdf_pages} physical PDF pages` : 'No acquired PDF'}</span><span>{publicationLabel(paper.publication_status)}</span></div></header>
    {document && <div className="review-savebar"><div><span className={`save-indicator ${dirty ? 'unsaved' : ''}`}/><span><strong>{dirty ? 'Draft has unsaved changes' : finalized ? 'Researcher review finalized' : savedAt ? 'Draft saved locally' : 'Ready to begin reviewing'}</strong><small>{savedAt ? `Last saved ${date(savedAt)}` : 'Keep selects an interpretation; final approval is a separate action.'}</small></span></div><div className="button-row"><button className="button secondary" disabled={busy || !dirty} onClick={() => save(false)}>{busy && dialog?.type !== 'finalize' ? 'Saving…' : 'Save Draft'}</button><button className="button primary" disabled={busy} onClick={() => { setError(''); setDialog({ type: 'finalize' }); }}><Icon name="shield" size={17}/>Finalize Review</button></div></div>}
    {notice && <div className="success-panel" role="status"><Icon name="check"/>{notice}</div>}
    {error && dialog?.type !== 'finalize' && <><ErrorState message={error}/>{conflict && <button className="button secondary" onClick={() => { if (window.confirm('Reload the saved draft? Unsaved edits in this window will be discarded.')) { markDirty(false); setError(''); result.reload(); } }}>Reload saved draft</button>}</>}
    {detail.error && <ErrorState message={detail.error}/>}
    <nav className="workspace-tabs" aria-label="Paper workspace tabs">{tabs.map(([v, label]) => <button key={v} className={tab === v ? 'active' : ''} aria-current={tab === v ? 'page' : undefined} onClick={() => setTab(v)}>{label}{v === 'questions' && <span>{questionIndexes.length}</span>}</button>)}</nav>
    {bundle && <ExternalDraftNotice bundle={bundle}/>}
    <div className={`workspace-grid ${['pdf', 'evidence', 'history'].includes(tab) ? 'workspace-wide' : ''}`}>
      <aside className="paper-sidebar"><span className="eyebrow">In this paper</span><button className={tab === 'overview' ? 'active' : ''} onClick={() => setTab('overview')}><Icon name="file" size={17}/>Overview</button><button className={tab === 'questions' ? 'active' : ''} onClick={() => setTab('questions')}><Icon name="questions" size={17}/>Questions<Badge>{questionIndexes.length}</Badge></button><button onClick={() => setTab('pdf')}><Icon name="book" size={17}/>Original PDF</button><div className="sidebar-paper-stats"><p>{bundle?.provenance ? (bundle.provenance.kind === 'audited_gemini_recovery' ? 'Recovered Gemini analysis' : 'External ChatGPT-assisted draft') : <><strong>{detail.saved_segments}</strong> saved AI segments</>}</p><p><strong>{selected.length}</strong> interpretations kept</p><p><strong>{selected.filter(i => i.role === 'gaps').length}</strong> questions selected</p></div><p className="small muted">Saved interpretations require explicit review. They do not constitute completed AI consolidation.</p>{bundle && <TechnicalDetails bundle={bundle}/>}</aside>
      <div className="workspace-content">
        {tab === 'history' ? <History paperId={paperId} refresh={historyRefresh}/> : tab === 'pdf' || tab === 'evidence' ? detail.pdf_available ? <EvidenceViewer key={tab} paperId={paperId} pageCount={detail.pdf_pages} selection={selection} onSelect={setSelection} initialMode={tab === 'pdf' ? 'pdf' : 'text'}/> : <Empty title="The original PDF is unavailable">An acquired and unchanged source PDF is required to display evidence.</Empty> : !document ? <Empty icon="file" title={detail.pdf_available ? 'The PDF is ready. AI analysis is not available yet.' : 'No saved analysis is available'}>{detail.pdf_available ? 'This paper has no saved AI segment interpretations. Read the original PDF while analysis is pending. Findings and questions are never filled in automatically.' : 'This record has no acquired full text or saved interpretations.'}{detail.pdf_available && <button className="button primary" onClick={() => setTab('pdf')}>Read original PDF<Icon name="arrow" size={16}/></button>}</Empty> : tab === 'questions' ? <>
          <div className="review-guide"><span className="eyebrow">A simple review flow</span><p><strong>Read the question → check its page → keep, edit or reject → save your draft.</strong> Finalize only when you are ready to approve the selected interpretations.</p></div>
          <div className="section-heading"><div><h2>Candidate research questions</h2><p>{questionIndexes.length} current formulation{questionIndexes.length === 1 ? '' : 's'} from {detail.question_count} saved originals. Interpretation and literature novelty still need review.</p></div></div>
          {!!bundle?.duplicate_hints.length && <div className="overlap-callout"><Icon name="questions"/><div><strong>Some formulations may overlap</strong><p>Compare their wording and evidence before deciding whether to consolidate. Similarity alone does not establish equivalence.</p></div></div>}
          {questionIndexes.length ? cards('gaps') : <Empty icon="questions" title="No candidate questions were recorded">Other saved findings may still be available on Overview. No questions were invented to fill this view.</Empty>}
        </> : <>
          <div className="review-guide"><span className="eyebrow">Understand the paper first</span><p>Choose <strong>one research objective</strong> for the review. Keep findings or limitations only when their passages support the interpretation. Then review the candidate questions.</p><button className="text-link" onClick={() => setTab('questions')}>Continue to research questions<Icon name="arrow" size={16}/></button></div>
          {(['research_objective', 'main_findings', 'limitations', 'future_research'] as Role[]).map(role => document.items.some(i => i.role === role) && <section className="interpretation-section" key={role}><h2>{role === 'research_objective' ? 'Research objective' : role === 'main_findings' ? 'Saved findings' : role === 'limitations' ? 'Limitations' : 'Future research directions'}</h2>{cards(role)}</section>)}
        </>}
      </div>
      {!['pdf', 'evidence', 'history'].includes(tab) && <aside className="evidence-panel">{detail.pdf_available ? <EvidenceViewer paperId={paperId} pageCount={detail.pdf_pages} selection={selection} onSelect={setSelection}/> : <Empty title="No source PDF">Evidence needs an authorized acquired source.</Empty>}</aside>}
    </div>
    {document && activeItem && dialog?.type === 'edit' && <EditDialog item={activeItem} sources={originals(activeItem, bundle?.claims || [])} paperId={paperId} onClose={() => setDialog(null)} onSave={(proposed, comment) => { update(dialog.index, { proposed, comment }); setDialog(null); }}/>}
    {document && activeItem && dialog?.type === 'reject' && <RejectDialog item={activeItem} onClose={() => setDialog(null)} onReject={comment => { update(dialog.index, { decision: 'reject', comment }); setDialog(null); }}/>}
    {document && dialog?.type === 'merge' && <MergeDialog document={document} initialIndex={dialog.index} onClose={() => setDialog(null)} onMerge={(indexes, value, comment) => { setDocument(mergeItems(document, indexes, value, comment)); setValidation([]); markDirty(true); setDialog(null); setNotice('Questions consolidated in this draft. Every original source ID and passage is retained. Save the draft to persist your decision.'); }}/>}
    {document && dialog?.type === 'finalize' && <FinalizeDialog document={document} onClose={() => setDialog(null)} onFinalize={value => save(true, value)} busy={busy} error={error}/>}
  </>;
}
