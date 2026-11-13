import { useState } from 'react';
import { request } from '../lib/api';
import { combinedEvidence, roleNames, wording } from '../lib/review';
import type { Claim, Evidence, Interpretation, ReviewDocument, ReviewItem } from '../types';
import { Badge, ErrorState, Icon, Modal } from './ui';

export function EvidenceEditor({ value, onChange, paperId }: { value: Evidence[]; onChange: (value: Evidence[]) => void; paperId: string }) {
  const [checks, setChecks] = useState<Evidence[] | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  function update(next: Evidence[]) { setChecks(null); setError(''); onChange(next); }
  async function validate() {
    setBusy(true); setError('');
    try { setChecks((await request<{ evidence: Evidence[] }>(`/api/papers/${paperId}/evidence/validate`, { evidence: value })).evidence); }
    catch (e) { setError(e instanceof Error ? e.message : 'Evidence could not be checked.'); }
    finally { setBusy(false); }
  }
  return <fieldset className="evidence-editor"><legend>Supporting evidence</legend><p className="small muted">Use exact quotations and physical PDF page numbers. Each interpretation supports up to three brief passages. Nothing is silently dropped.</p>
    {value.map((e, i) => <div className="evidence-edit-row" key={i}><label>Quotation {i + 1}<textarea aria-label={`Quotation ${i + 1}`} value={e.quote} maxLength={300} required onChange={event => update(value.map((p, n) => n === i ? { ...p, quote: event.target.value } : p))}/></label><div className="inline-fields"><label>Physical PDF page<input type="number" min={1} required value={e.page_number} onChange={event => update(value.map((p, n) => n === i ? { ...p, page_number: Number(event.target.value) } : p))}/></label><button type="button" className="button text-danger" onClick={() => update(value.filter((_, n) => n !== i))}>Remove passage</button></div>{checks?.[i] && <Badge tone={checks[i].validation_status === 'verified_quote' ? 'green' : 'amber'}>{checks[i].validation_status === 'verified_quote' ? 'Located on this page' : checks[i].validation_status === 'invalid_page' ? 'Page not available' : 'Quotation not found'}</Badge>}</div>)}
    {value.length > 3 && <p className="warning-text" role="alert">{value.length} source passages were preserved. Choose at most three explicitly before saving.</p>}
    <div className="button-row"><button type="button" className="button secondary" disabled={value.length >= 3} onClick={() => update([...value, { quote: '', page_number: 1 }])}>Add passage</button><button type="button" className="button secondary" disabled={busy} onClick={validate}>{busy ? 'Checking…' : 'Check quote locations'}</button></div>{error && <ErrorState message={error}/>}
  </fieldset>;
}

function InterpretationFields({ value, onChange, isQuestion }: { value: Interpretation; onChange: (value: Interpretation) => void; isQuestion: boolean }) {
  return <><label>{isQuestion ? 'Research question' : 'Interpretation'}<textarea aria-label={isQuestion ? 'Research question' : 'Interpretation'} required maxLength={isQuestion ? 1500 : 2000} value={wording(value)} onChange={e => onChange({ ...value, [isQuestion ? 'question' : 'text']: e.target.value })}/></label>
    {isQuestion && <><label>Attribution<select aria-label="Attribution" value={value.kind} onChange={e => onChange({ ...value, kind: e.target.value as 'explicit' | 'inferred' })}><option value="explicit">Explicit — acknowledged by the authors</option><option value="inferred">Inferred — researcher / AI interpretation</option></select></label><label>Why this paper left it unanswered<textarea aria-label="Why this paper left it unanswered" required maxLength={2000} value={value.reason_unanswered} onChange={e => onChange({ ...value, reason_unanswered: e.target.value })}/></label></>}
  </>;
}

export function EditDialog({ item, sources, paperId, onClose, onSave }: { item: ReviewItem; sources: Claim[]; paperId: string; onClose: () => void; onSave: (value: Interpretation, comment: string) => void }) {
  const [value, setValue] = useState<Interpretation>(structuredClone(item.proposed));
  const [comment, setComment] = useState(item.comment);
  return <Modal title={`Edit ${roleNames[item.role].toLowerCase()}`} onClose={onClose} wide><form onSubmit={e => { e.preventDefault(); onSave(value, comment); }}>
    <p className="muted">Refine the interpretation while preserving its original source. Changes require an explanation and clear any previous item approval.</p>
    <details className="original-comparison"><summary>Compare with original AI interpretation{sources.length > 1 ? 's' : ''}</summary>{sources.map(c => <div key={c.claim_id}><p><strong>{wording(c.original)}</strong></p><p>{c.original.reason_unanswered}</p>{c.original.evidence.map((e, i) => <blockquote key={i}>{e.quote}<cite>Physical PDF page {e.page_number}</cite></blockquote>)}</div>)}</details>
    <InterpretationFields value={value} onChange={setValue} isQuestion={item.role === 'gaps'}/>
    <EvidenceEditor paperId={paperId} value={value.evidence} onChange={evidence => setValue({ ...value, evidence })}/>
    <label>Explanation for your edits<textarea aria-label="Explanation for your edits" required maxLength={3000} placeholder="Explain what changed and why the source supports it." value={comment} onChange={e => setComment(e.target.value)}/></label>
    <div className="modal-footer"><button type="button" className="button secondary" onClick={onClose}>Cancel</button><button className="button primary" type="submit">Apply edits to draft</button></div>
  </form></Modal>;
}

export function RejectDialog({ item, onClose, onReject }: { item: ReviewItem; onClose: () => void; onReject: (reason: string) => void }) {
  const [reason, setReason] = useState(item.comment);
  return <Modal title="Record a rejection" onClose={onClose}><p className="muted">The original interpretation and your reason will remain in review history when you save.</p><blockquote>{wording(item.proposed)}</blockquote><form onSubmit={e => { e.preventDefault(); onReject(reason); }}><label>Why are you rejecting this interpretation?<textarea aria-label="Why are you rejecting this interpretation?" required maxLength={3000} value={reason} onChange={e => setReason(e.target.value)} placeholder="For example: the passage does not establish an author-stated research gap."/></label><div className="modal-footer"><button type="button" className="button secondary" onClick={onClose}>Cancel</button><button type="submit" className="button danger">Reject in draft</button></div></form></Modal>;
}

export function MergeDialog({ document, initialIndex, initialIndexes, onClose, onMerge }: { document: ReviewDocument; initialIndex: number; initialIndexes?: number[]; onClose: () => void; onMerge: (indexes: number[], value: Interpretation, comment: string) => void }) {
  const [selected, setSelected] = useState(initialIndexes || [initialIndex]);
  const [value, setValue] = useState<Interpretation>({ question: '', kind: 'inferred', reason_unanswered: '', evidence: combinedEvidence((initialIndexes || [initialIndex]).map(i => document.items[i])) });
  const [comment, setComment] = useState('');
  const [error, setError] = useState('');
  function choose(index: number) {
    const next = selected.includes(index) ? selected.filter(i => i !== index) : [...selected, index];
    setSelected(next); setError('');
    setValue(v => ({ ...v, evidence: combinedEvidence(next.map(i => document.items[i])) }));
  }
  return <Modal title="Compare and consolidate formulations" onClose={onClose} wide><p className="muted">Similar wording is only a suggestion. Select two or more questions, compare their sources, and write a consolidated interpretation only if the evidence supports it.</p><form onSubmit={e => { e.preventDefault(); if (selected.length < 2) setError('Select at least two formulations.'); else if (!comment.trim()) setError('Explain why these questions can be merged.'); else onMerge(selected, value, comment); }}>
    <fieldset className="merge-choices"><legend>Choose formulations to compare</legend>{document.items.map((item, i) => item.role === 'gaps' && <label key={i} className={`check-card ${selected.includes(i) ? 'chosen' : ''}`}><input type="checkbox" checked={selected.includes(i)} onChange={() => choose(i)}/><span>{wording(item.proposed)}</span></label>)}</fieldset>
    <div className="comparison-grid">{selected.map(i => <article key={i}><Badge>{document.items[i].proposed.kind === 'explicit' ? 'Author-stated candidate' : 'Inferred candidate'}</Badge><h3>{wording(document.items[i].proposed)}</h3>{document.items[i].proposed.evidence.map((e, j) => <blockquote key={j}>{e.quote}<cite>PDF page {e.page_number}</cite></blockquote>)}</article>)}</div>
    <InterpretationFields value={value} onChange={setValue} isQuestion/>
    <EvidenceEditor paperId={document.paper_id} value={value.evidence} onChange={evidence => setValue({ ...value, evidence })}/>
    <label>Why these formulations can be consolidated<textarea aria-label="Why these formulations can be consolidated" required maxLength={3000} value={comment} onChange={e => setComment(e.target.value)} placeholder="Explain the relationship and any differences in attribution or evidence."/></label>
    {error && <ErrorState message={error}/>}<div className="modal-footer"><button type="button" className="button secondary" onClick={onClose}>Cancel</button><button type="submit" className="button primary">Consolidate into draft</button></div>
  </form></Modal>;
}

export function FinalizeDialog({ document, onClose, onFinalize, busy, error }: { document: ReviewDocument; onClose: () => void; onFinalize: (value: ReviewDocument) => void; busy: boolean; error: string }) {
  const [value, setValue] = useState<ReviewDocument>(structuredClone(document));
  const selected = value.items.map((item, index) => ({ item, index })).filter(v => v.item.decision === 'select');
  function attest(key: keyof ReviewDocument['attestations'], checked: boolean) { setValue(v => ({ ...v, attestations: { ...v.attestations, [key]: checked } })); }
  return <Modal title="Finalize researcher review" onClose={() => { if (!busy) onClose(); }} wide><form onSubmit={e => { e.preventDefault(); onFinalize({ ...value, finalize: true }); }}>
    <div className="callout"><Icon name="shield"/><p>This separate action records your academic approval of the selected interpretations. It does not establish literature-wide novelty.</p></div>
    <p className="small muted">Keep one objective, up to three final questions, and any supported findings or limitations. Approve every selected interpretation below. The existing research engine validates the final selection.</p>
    <label>Reviewer name<input required type="text" maxLength={200} value={value.reviewer} onChange={e => setValue({ ...value, reviewer: e.target.value })} placeholder="Your name"/></label>
    <fieldset className="approval-items"><legend>Explicitly approve each selected interpretation</legend>{selected.length ? selected.map(({ item, index }) => <label className="check-card" key={index}><input type="checkbox" checked={item.approved} onChange={e => setValue(v => ({ ...v, items: v.items.map((x, i) => i === index ? { ...x, approved: e.target.checked } : x) }))}/><span><small>{roleNames[item.role]}</small>{wording(item.proposed)}</span></label>) : <p>No interpretations are selected. Continue reviewing to choose the claims you want to approve.</p>}</fieldset>
    <fieldset className="attestations"><legend>Researcher confirmations</legend><label><input type="checkbox" checked={value.attestations.checked_pdf_identity} onChange={e => attest('checked_pdf_identity', e.target.checked)}/>I checked the identity and version of the original PDF.</label><label><input type="checkbox" checked={value.attestations.checked_evidence_and_attribution} onChange={e => attest('checked_evidence_and_attribution', e.target.checked)}/>I checked the selected evidence, source context, and explicit or inferred attribution.</label><label><input type="checkbox" checked={value.attestations.understood_literature_verification_pending} onChange={e => attest('understood_literature_verification_pending', e.target.checked)}/>I understand that literature-wide novelty is not established and literature verification remains separate.</label></fieldset>
    {error && <ErrorState message={error}/>}<div className="modal-footer"><button className="button secondary" type="button" disabled={busy} onClick={onClose}>Continue reviewing</button><button className="button primary" disabled={busy} type="submit"><Icon name="shield"/>{busy ? 'Validating and saving…' : 'Approve selected interpretations'}</button></div>
  </form></Modal>;
}
