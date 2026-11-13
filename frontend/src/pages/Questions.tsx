import { originLabel } from '../lib/review';
import { useState } from 'react';
import { Badge, Empty, ErrorState, Icon, Loading, PageHeading, StatusBadge } from '../components/ui';
import { useResource } from '../lib/useResource';
import { wording } from '../lib/review';
import type { Question, Source } from '../types';

export default function Questions({ refresh }: { refresh: number }) {
  const result = useResource<{ source: Source; questions: Question[] }>('/api/questions', refresh);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const questions = (result.data?.questions || []).filter(q => `${wording(q.proposed)} ${q.paper_title}`.toLowerCase().includes(query.toLowerCase()) &&
    (filter === 'all' || filter === 'approved' && q.researcher_approved || filter === 'provisional' && !q.researcher_approved || filter === 'overlap' && q.overlap || filter === 'explicit' && q.proposed.kind === 'explicit' || filter === 'inferred' && q.proposed.kind === 'inferred' || filter === 'rejected' && q.decision === 'reject'));
  return <><PageHeading eyebrow="Across your reading list" title="Questions worth a closer look." description="Compare saved formulations while keeping source attribution, uncertainty and your review decisions visible."/>
    <div className="toolbar"><label className="search-field"><Icon name="search"/><input aria-label="Search research questions" placeholder="Search questions or source papers…" value={query} onChange={e => setQuery(e.target.value)}/></label><label className="select-field"><span>Show</span><select aria-label="Filter research questions" value={filter} onChange={e => setFilter(e.target.value)}>{[['all', 'All formulations'], ['provisional', 'Provisional'], ['approved', 'Researcher approved'], ['explicit', 'Explicit candidates'], ['inferred', 'Inferred candidates'], ['overlap', 'Possible overlap'], ['rejected', 'Rejected in current review']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label></div>
    {result.loading ? <Loading/> : result.error ? <ErrorState message={result.error} retry={result.reload}/> : <>
      <div className="results-caption">{questions.length} question interpretations across saved versions <span>· Published approvals remain separate from later drafts</span></div>
      {['approved', 'provisional'].map(group => { const values = questions.filter(q => q.researcher_approved === (group === 'approved')); return !!values.length && <section className="question-group" key={group}><div className="section-heading"><h2>{group === 'approved' ? 'Researcher-approved interpretations' : 'Provisional formulations'}</h2><Badge tone={group === 'approved' ? 'green' : 'amber'}>{values.length}</Badge></div>{values.map(q => <article className={`question-library-card ${group}`} key={`${q.paper_id}-${q.source_claim_ids.join(':')}`}><div className="badge-row">{q.analysis_origin && <Badge tone="amber">{originLabel(q.analysis_origin)}</Badge>}<Badge tone={q.proposed.kind === 'explicit' ? 'blue' : 'violet'}>{q.proposed.kind === 'explicit' ? 'Explicit candidate' : 'Inferred interpretation'}</Badge>{q.overlap && <Badge tone="amber">Possible wording overlap</Badge>}{q.researcher_approved ? <Badge tone="green">Researcher approved · novelty unverified</Badge> : <StatusBadge status={q.decision}/>}</div><h3>{wording(q.proposed)}</h3><p>{q.proposed.reason_unanswered}</p><a className="question-source" href={`#/papers/${q.paper_id}?tab=questions`}><Icon name="file" size={16}/>{q.paper_title}</a><div className="card-bottom"><span>{q.proposed.evidence.length} supporting passage{q.proposed.evidence.length === 1 ? '' : 's'} · {q.relevance_category === 'unclassified' ? 'Relevance not classified' : q.relevance_category.replaceAll('_', ' ')}</span><a className="text-link" href={`#/papers/${q.paper_id}?tab=questions`}>Review in paper workspace<Icon name="arrow" size={16}/></a></div></article>)}</section>; })}
      {!questions.length && <Empty icon="questions" title="No questions match this view">Try another filter. Researcher-approved interpretations appear only after explicit final approval.</Empty>}
    </>}
  </>;
}
