import { useState } from 'react';
import { ErrorState, Loading } from '../components/ui';
import { useResource } from '../lib/useResource';
import type { PaperDetail, PaperSummary } from '../types';
import type { SessionDetail, SessionIndex } from '../lib/sessions';

function PaperView({ id }: { id: string }) {
  const result = useResource<PaperDetail>(`/api/papers/${id}`);
  const sessions = useResource<SessionIndex>('/api/research-sessions');
  const imported = sessions.data?.sessions.find(s => s.status === 'saved_provisional');
  const related = useResource<SessionDetail>(imported ? `/api/research-sessions/${imported.session_id}` : '/api/research-sessions');
  if (result.loading) return <Loading/>;
  if (result.error) return <ErrorState message={result.error} retry={result.reload}/>;
  const p = result.data!, claims = p.review?.bundle.claims || [];
  return <div className="paper-reading"><a href="#/library">← Paper Library</a><h1>{p.paper.title}</h1><p>{p.paper.authors.join(', ')} · {p.paper.year}</p><p className="quiet-label">{p.analysis_origin || (p.analysis_status === 'no_analysis' ? 'Analysis not available' : 'Saved interpretation')}</p>
    {['research_objective', 'main_findings', 'limitations'].map(role => <section key={role}><h2>{role === 'research_objective' ? 'Summary' : role === 'main_findings' ? 'Key findings' : 'Limitations'}</h2>{claims.filter(c => c.role === role).map(c => <p key={c.claim_id}>{c.original.text}</p>)}{!claims.some(c => c.role === role) && <p>No saved interpretation is available for this section.</p>}</section>)}
    <section><h2>Original PDF</h2>{p.pdf_available ? <><a className="minimal-secondary" href={`/api/papers/${id}/pdf`} target="_blank" rel="noreferrer">Open original PDF ↗</a><details><summary>Read PDF here</summary><iframe className="simple-pdf" title="Original paper PDF" src={`/api/papers/${id}/pdf#page=1`}/></details></> : <p>No accessible local PDF is available.</p>}</section>
    <section><h2>Related research questions</h2>{related.error ? <p>Related saved research is currently unavailable.</p> : related.data?.questions?.filter(q => q.papers.some(paper => paper.paper_id === id)).map(q => <p key={q.opportunity_id}><a href={`#/sessions/${imported?.session_id}`}>{q.question}</a></p>)}<details><summary>Advanced paper review</summary><a href={`#/papers/${id}`}>Open evidence validation and researcher approval tools</a></details></section>
  </div>;
}

export default function SimpleLibrary({ paperId }: { paperId?: string }) {
  const result = useResource<PaperSummary[]>('/api/papers');
  const [search, setSearch] = useState('');
  if (paperId) return <PaperView id={paperId}/>;
  const filtered = result.data?.filter(p => `${p.paper.title} ${p.paper.authors.join(' ')}`.toLowerCase().includes(search.toLowerCase()));
  return <div className="simple-library"><h1>Paper Library</h1><p>Your saved source papers. External drafts remain provisional.</p><label className="sr-only" htmlFor="library-search">Search papers</label><input id="library-search" type="search" placeholder="Search your papers" value={search} onChange={e => setSearch(e.target.value)}/>
    {result.loading ? <Loading/> : result.error ? <ErrorState message={result.error} retry={result.reload}/> : <div className="simple-paper-list">{filtered?.map(p => <article className="simple-paper" key={p.paper_id}><h2><a href={`#/library/${p.paper_id}`}>{p.paper.title}</a></h2><p>{p.paper.authors.join(', ')} · {p.paper.year}</p><p className="quiet-label">{p.pdf_available ? 'PDF saved' : 'PDF unavailable'} · {p.analysis_origin ? 'External ChatGPT-assisted draft' : p.analysis_status === 'no_analysis' ? 'Analysis not available' : 'Saved interpretation'}</p></article>)}{filtered?.length === 0 && <p>No papers match your search.</p>}</div>}
  </div>;
}
