import { useCallback, useEffect, useState } from 'react';
import ExecutionPreview from '../components/ExecutionPreview';
import { ErrorState, Icon, Loading, Modal, safeExternal } from '../components/ui';
import { request } from '../lib/api';
import { useResource } from '../lib/useResource';
import type { PaperSummary } from '../types';
import type { ResearchSpecs, SavedSession, SessionDetail, SessionIndex, SessionQuestion } from '../lib/sessions';

export function QuestionDetails({ question: q, onClose }: { question: SessionQuestion; onClose: () => void }) {
  const [tab, setTab] = useState('Overview');
  const tabId = (name: string) => `question-${name.toLowerCase().replaceAll(' ', '-')}`;
  return <Modal title="Research question" onClose={onClose} wide><div className="question-detail"><p className="quiet-label">Provisional · literature verification pending</p><h2>{q.question}</h2>
    <div className="minimal-tabs" role="tablist" aria-label="Question details">{['Overview', 'Supporting Papers', 'Evidence'].map(t => <button role="tab" id={tabId(t)} aria-controls="question-panel" aria-selected={tab === t} key={t} onClick={() => setTab(t)} onKeyDown={e => { if (['ArrowLeft', 'ArrowRight'].includes(e.key)) { const tabs = ['Overview', 'Supporting Papers', 'Evidence']; const next = tabs[(tabs.indexOf(tab) + (e.key === 'ArrowRight' ? 1 : 2)) % 3]; setTab(next); document.getElementById(tabId(next))?.focus(); } }}>{t}</button>)}</div>
    <div id="question-panel" role="tabpanel" aria-labelledby={tabId(tab)}>
      {tab === 'Overview' && <><h3>Why this question matters</h3>{q.relationship.basis && <p className="quiet-label">Basis: {q.relationship.basis.replaceAll('_', ' ')} · academic interpretation not reviewed</p>}<p>{q.relationship.text}</p><h3>What the papers established or suggested</h3>{q.established.basis && <p className="quiet-label">Basis: {q.established.basis.replaceAll('_', ' ')}</p>}<p>{q.established.text}</p><h3>What remains unanswered in this material</h3><p>{q.unanswered.text}</p><h3>Proposed methodology</h3><p>{q.methodology}</p><h3>Potential datasets</h3><p>{q.data_requirements}</p><h3>Feasibility and limitations</h3><p>{q.feasibility_reason}</p><p>{q.uncertainty}</p></>}
      {tab === 'Supporting Papers' && q.papers.map(p => <article className="simple-paper" key={p.paper_id}><h3>{p.title}</h3><p className="quiet-label">{p.authors.join(', ')} · {p.year}</p><ul>{p.relevant_claims.map((c, i) => <li key={i}>{c.text || c.question}</li>)}</ul>{(p.doi || p.source_urls?.[0]) && <a target="_blank" rel="noreferrer" href={safeExternal(p.doi ? `https://doi.org/${p.doi}` : p.source_urls![0])}>View source ↗</a>}</article>)}
      {tab === 'Evidence' && <><p className="muted">Original recorded quotations. Pages refer to physical PDF pages; quote matching does not verify interpretation.</p>{q.evidence.map(e => { const paper = q.papers.find(p => p.paper_id === e.paper_id); return <figure className="source-quote" key={e.evidence_id}><blockquote>{e.quote}</blockquote><figcaption>{paper?.title} · PDF page {e.page_number}{paper?.pdf_available && <a href={`/api/papers/${e.paper_id}/pdf#page=${e.page_number}`} target="_blank" rel="noreferrer">Open PDF page ↗</a>}</figcaption></figure>; })}<h3>Counterevidence and boundaries</h3>{q.potential_counterevidence.map((c, i) => <p key={i}>{c.basis && <><span className="quiet-label">Basis: {c.basis.replaceAll('_', ' ')} - hypotheses are not observed findings</span><br/></>}{c.text}</p>)}<p>{q.counterevidence_limitations}</p><p>{q.uncertainty}</p><h3>Literature verification pending</h3><p>No independent answering-study search is recorded for this draft.</p>{q.verification_leads.length > 0 && <><h3>Externally identified leads</h3><p className="muted">Researcher-supplied metadata; not pipeline search results or verified answers.</p>{q.verification_leads.map(l => <article className="simple-paper" key={l.url}><a href={safeExternal(l.url)} target="_blank" rel="noreferrer">{l.title} ↗</a><p>{l.year} · {l.publication}</p><p>{l.relevance}</p></article>)}</>}</>}
    </div></div></Modal>;
}

export default function Research({ id, index, onSaved, onDirty }: { id?: string; index: SessionIndex; onSaved: () => void; onDirty: (dirty: boolean) => void }) {
  const resource = useResource<SessionDetail>(id ? `/api/research-sessions/${id}` : '/api/research-sessions');
  const papers = useResource<PaperSummary[]>('/api/papers');
  const [title, setTitle] = useState('New research');
  const [prompt, setPrompt] = useState(index.default_prompt);
  const [specs, setSpecs] = useState<ResearchSpecs>(index.defaults);
  const [notes, setNotes] = useState('');
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [selected, setSelected] = useState<SessionQuestion | null>(null);
  const [exports, setExports] = useState<{ html_url: string; excel_url: string } | null>(null);
  const saved = id ? resource.data as SessionDetail | null : null;
  const executionComplete = useCallback(() => { resource.reload(); onSaved(); }, [resource.reload, onSaved]);
  useEffect(() => { if (id && saved && saved.session_id === id) { setTitle(saved.title); setPrompt(saved.prompt); setSpecs(saved.specifications); setNotes(saved.notes); setDirty(false); onDirty(false); } }, [saved, id, onDirty]);
  const change = () => { setDirty(true); onDirty(true); setNotice(''); setExports(null); };
  const setting = <K extends keyof ResearchSpecs>(key: K, value: ResearchSpecs[K]) => { setSpecs(s => ({ ...s, [key]: value })); change(); };
  async function save(start = false) {
    setBusy(true); setError('');
    try {
      let value: SavedSession;
      const fields = { title, prompt, specifications: specs, notes };
      if (!id) value = await request<SavedSession>('/api/research-sessions', fields);
      else if (dirty) value = await request<SavedSession>(`/api/research-sessions/${id}`, { ...fields, revision: saved!.revision });
      else value = saved!;
      if (start) value = await request<SavedSession>(`/api/research-sessions/${value.session_id}/start`, { revision: value.revision });
      setDirty(false); onDirty(false); setNotice(start ? value.message : 'Saved locally. You can return to this session at any time.');
      onSaved();
      if (id === value.session_id) resource.reload(); else window.location.hash = `/sessions/${value.session_id}`;
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not save this request.'); }
    finally { setBusy(false); }
  }
  async function exportResearch() {
    setBusy(true); setError('');
    try { setExports(await request(`/api/research-sessions/${id}/export`, {})); }
    catch (e) { setError(e instanceof Error ? e.message : 'Export could not be created.'); }
    finally { setBusy(false); }
  }
  if (id && resource.loading) return <Loading label="Opening saved research…"/>;
  if (id && resource.error) return <ErrorState message={resource.error} retry={resource.reload}/>;
  const questions = !dirty ? saved?.questions || [] : [];
  const hasSavedResults = !!saved?.questions.length;
  const composer = <form className="research-composer" onSubmit={e => { e.preventDefault(); void save(true); }}>
      <label className="sr-only" htmlFor="research-request">Research request</label><textarea id="research-request" maxLength={6000} rows={4} value={prompt} onChange={e => { setPrompt(e.target.value); change(); }}/>
      <details className="research-settings"><summary>Research Settings <span>{specs.paper_ids.length} papers selected</span></summary><div className="research-fields">
        <label>Session title<input required maxLength={160} value={title} onChange={e => { setTitle(e.target.value); change(); }}/></label>
        <label>Research topic<input required maxLength={300} value={specs.topic} onChange={e => setting('topic', e.target.value)}/></label>
        <label className="span-two">Keywords or focus areas<input maxLength={1000} value={specs.keywords} onChange={e => setting('keywords', e.target.value)}/></label>
        <label>Published from<input type="number" min={2020} max={specs.year_to} value={specs.year_from} onChange={e => setting('year_from', Number(e.target.value))}/></label>
        <label>Published through<input type="number" min={specs.year_from} max={2100} value={specs.year_to} onChange={e => setting('year_to', Number(e.target.value))}/></label>
        <label>Requested questions<select value={specs.question_count} onChange={e => setting('question_count', Number(e.target.value))}>{[3, 4, 5].map(n => <option key={n}>{n}</option>)}</select></label>
        <label>Paper sources<select value={specs.paper_mode} onChange={e => setting('paper_mode', e.target.value as 'saved' | 'discover')}><option value="saved">Use saved papers</option><option value="discover">Discover additional papers</option></select></label>
        <fieldset className="span-two paper-selection"><legend>Selected academic papers</legend>{papers.loading ? <Loading/> : papers.error ? <ErrorState message={papers.error} retry={papers.reload}/> : papers.data?.map(p => <label key={p.paper_id}><input type="checkbox" checked={specs.paper_ids.includes(p.paper_id)} onChange={e => setting('paper_ids', e.target.checked ? [...specs.paper_ids, p.paper_id] : specs.paper_ids.filter(x => x !== p.paper_id))}/><span>{p.paper.title}<small>{p.paper.authors.join(', ')} · {p.paper.year}</small></span></label>)}</fieldset>
        <label className="span-two">Your research notes<textarea maxLength={10000} rows={3} value={notes} onChange={e => { setNotes(e.target.value); change(); }}/></label>
      </div></details>
      <div className="composer-actions"><span>{id ? dirty ? 'Unsaved changes' : 'Saved on this device' : 'Saved papers · local workspace'}</span><div><button type="button" className="minimal-secondary" disabled={busy || (!!id && !dirty)} onClick={() => void save()}>Save {id ? 'changes' : 'request'}</button><button className="minimal-primary" disabled={busy || !specs.paper_ids.length || !prompt.trim()} type="submit">{busy ? 'Working…' : 'Start Research'} <Icon name="arrow" size={16}/></button></div></div>
    </form>;
  return <div className={`research-page ${id ? 'research-session' : 'research-home'}`}>
    <div className="research-intro">{!id ? <><h1>Explore the literature.</h1><p>Find promising research questions from academic papers.</p></> : <><p className="quiet-label">Saved research session</p><h1>{saved?.title}</h1></>}</div>
    {!hasSavedResults && composer}
    {error && <ErrorState message={error}/>}{notice && <p className="session-message" role="status">{notice}</p>}
    {!notice && saved?.message && <p className="session-message">{saved.message}</p>}
    {!dirty && saved?.execution && (saved.recovery || saved.partial_review ? <details className="advanced-details"><summary>{saved.recovery ? 'Original live execution — failed citation validation' : 'Original execution — failed citation validation'}</summary><ExecutionPreview sessionId={saved.session_id} preview={saved.execution} onComplete={executionComplete}/></details> : <ExecutionPreview sessionId={saved.session_id} preview={saved.execution} onComplete={executionComplete}/>)}
    {questions.length > 0 && <section className="research-results"><div className="results-heading"><div><h2>Research Questions</h2><p>{specs.paper_ids.length} papers reviewed · {questions.length} draft research questions</p><p className="quiet-label">Literature verification pending</p></div><button className="minimal-secondary" disabled={busy} onClick={() => void exportResearch()}>Export <Icon name="reports" size={16}/></button></div>
      <p className="provisional-note">{saved?.provenance?.source_label || 'External ChatGPT-assisted paper drafts and an offline-corrected cross-paper draft. These are provisional interpretations awaiting researcher review.'}</p>
      {saved?.provenance?.simulated && <p className="session-message" role="status">SIMULATED offline provider output — software demonstration only, not real academic findings.</p>}
      {saved?.recovery && <p className="session-message">{saved.recovery.changes.length} field corrections applied offline. The original live response remains quarantined and failed citation validation. Correction acceptance, researcher approval and literature verification remain pending.</p>}
      {saved?.partial_review && <p className="session-message">Partially checked research: these questions passed local citation checks. The complete original synthesis failed validation. Academic interpretation has not been reviewed.</p>}
      {exports && <div className="export-links" role="status">Export ready: <a href={exports.html_url} target="_blank" rel="noreferrer">Open HTML</a><a href={exports.excel_url}>Download Excel</a></div>}
      {questions.map(q => <article className="question-card" key={q.opportunity_id}><span className="quiet-label">{q.local_citation_status ? 'Passed local citation checks · academic interpretation not reviewed' : 'Draft question'} · {q.papers.length} supporting papers</span><h3>{q.question}</h3><p>{q.relationship.text}</p><button className="minimal-secondary" onClick={() => setSelected(q)}>View Details <Icon name="arrow" size={15}/></button></article>)}
      <details className="advanced-details"><summary>Advanced provenance and review</summary><p>{saved?.provenance?.origin === 'fresh_session_synthesis' || saved?.provenance?.origin === 'partial_review_not_validated_synthesis' ? 'Researcher approval and literature verification remain pending.' : 'Correction acceptance, researcher approval and literature verification remain pending.'} Local citation validation is separate from academic correctness.</p><pre>{JSON.stringify(saved?.recovery ? { provenance: saved.provenance, recovery: saved.recovery } : saved?.provenance, null, 2)}</pre>{saved?.provenance?.origin !== 'fresh_session_synthesis' && saved?.provenance?.origin !== 'partial_review_not_validated_synthesis' && <p>The complete original/replacement correction audit is available in the exported HTML and workbook.</p>}<a href="#/review">Open advanced source review</a></details>
    </section>}
    {saved?.partial_review && !dirty && <section className="honest-empty"><h2>Needs citation correction</h2><p>The original response is preserved privately; these portions are excluded from the locally checked question list.</p>{saved.partial_review.needs_correction.map(q => <article className="simple-paper" key={q.path}><h3>{q.question}</h3><p>{q.status}</p></article>)}<details className="advanced-details"><summary>Citation diagnostics and source boundaries</summary><pre>{JSON.stringify(saved.partial_review.diagnosis, null, 2)}</pre></details></section>}
    {saved?.status === 'requires_authorization' && !saved.execution && !questions.length && <section className="honest-empty"><h2>New research needs authorization</h2><p>Your request is saved. No matching analysis was found, and no new analysis or discovery has been performed.</p><p>Both Gemini allowances are exhausted. Separate authorization and an agreed request budget are required for external research operations.</p></section>}
    {saved?.provenance?.origin === 'fresh_session_synthesis' && !questions.length && <p className="session-message">The analysis returned no supported cross-paper questions. No questions were invented to fill the requested count.</p>}
    {hasSavedResults && <details className="saved-research-editor"><summary>Research prompt and settings</summary>{composer}</details>}
    {!id && <p className="home-footnote">Start Research checks for compatible saved analysis. New provider calls always require separate authorization.</p>}
    {selected && <QuestionDetails question={selected} onClose={() => setSelected(null)}/>}
  </div>;
}
