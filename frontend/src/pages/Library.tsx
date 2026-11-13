import { originLabel } from '../lib/review';
import { useState } from 'react';
import { Badge, Empty, ErrorState, Icon, Loading, PageHeading, StatusBadge } from '../components/ui';
import { humanize, matchesPaper } from '../lib/review';
import { useResource } from '../lib/useResource';
import type { PaperSummary } from '../types';

export default function Library({ refresh }: { refresh: number }) {
  const result = useResource<PaperSummary[]>('/api/papers', refresh);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const filtered = result.data?.filter(p => matchesPaper(p, query, filter)) || [];
  return <><PageHeading eyebrow="Paper library" title="Your literature, in one place." description="Find a paper, understand its analysis status, and begin reviewing the evidence."/>
    <div className="toolbar"><label className="search-field"><Icon name="search"/><input aria-label="Search papers" placeholder="Search title, author, DOI or year…" value={query} onChange={e => setQuery(e.target.value)}/></label><label className="select-field"><span>Show</span><select aria-label="Filter papers" value={filter} onChange={e => setFilter(e.target.value)}>{[['all', 'All papers'], ['core', 'Core research'], ['background', 'Related / background'], ['pdf', 'PDF available'], ['no_pdf', 'PDF unavailable'], ['analyzed', 'Analysis complete'], ['not_analyzed', 'Analysis incomplete'], ['awaiting', 'Awaiting review'], ['reviewed', 'Researcher reviewed']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label></div>
    {result.loading ? <Loading/> : result.error ? <ErrorState message={result.error} retry={result.reload}/> : <><div className="results-caption">{filtered.length} of {result.data?.length || 0} saved paper records <span>· Results belong to the active data source</span></div>
      <div className="library-list">{filtered.map(p => <article className="library-card" key={p.paper_id}><div className="paper-cover"><Icon name="file" size={35}/><span>{p.paper.year || 'PAPER'}</span></div><div className="library-paper-main"><div className="badge-row"><Badge tone={p.paper.relevance_category === 'core' ? 'blue' : 'neutral'}>{p.paper.relevance_category === 'unclassified' || !p.paper.relevance_category ? 'Relevance not classified' : humanize(p.paper.relevance_category)}</Badge><StatusBadge status={p.analysis_status}/>{p.analysis_origin && p.analysis_status !== 'external_draft' && <Badge>{originLabel(p.analysis_origin)}</Badge>}</div><h2><a href={`#/papers/${p.paper_id}`}>{p.paper.title}</a></h2><p className="authors">{p.paper.authors.join(', ') || 'Authors not recorded'}</p><p className="paper-metadata">{p.paper.year || 'Year unavailable'} · {p.paper.venues?.join(', ') || p.paper.publication_status?.join(', ') || 'Source not recorded'}</p><div className="library-footer"><span><Icon name="file" size={16}/>{p.pdf_available ? `${p.pdf_pages ?? ''} PDF pages · available` : 'PDF unavailable'}</span><span><Icon name="questions" size={16}/>{p.question_count} candidate questions</span><StatusBadge status={p.review_status}/></div>{p.error && <p className="inline-error">{p.error}</p>}</div><a href={`#/papers/${p.paper_id}`} className="button secondary paper-open">Open workspace<Icon name="arrow" size={17}/></a></article>)}</div>
      {!filtered.length && <Empty icon="search" title={result.data?.length ? 'No papers match these filters' : 'No saved papers yet'}>{result.data?.length ? 'Try another search or choose All papers.' : 'Use your existing research pipeline to import or discover papers. This dashboard makes no live research requests.'}</Empty>}</>}
  </>;
}
