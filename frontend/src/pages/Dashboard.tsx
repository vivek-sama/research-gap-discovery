import { Badge, Empty, ErrorState, Icon, Loading, PageHeading, SectionHeading, StatusBadge, type IconName } from '../components/ui';
import { date } from '../lib/review';
import { reportKind } from '../lib/reports';
import { useResource } from '../lib/useResource';
import type { Dashboard as DashboardData } from '../types';

export default function Dashboard({ refresh }: { refresh: number }) {
  const { data, loading, error, reload } = useResource<DashboardData>('/api/dashboard', refresh);
  if (loading) return <Loading/>;
  if (error || !data) return <ErrorState message={error} retry={reload}/>;
  const c = data.counts;
  const first = data.papers.length > 0;
  const stats: { label: string; value: number; caption: string; icon: IconName; tone: string }[] = [
    { label: 'Papers Discovered', value: c.papers_discovered, caption: `${c.acquired_pdfs} acquired PDFs in this source`, icon: 'library', tone: 'blue' },
    { label: 'Papers Analyzed', value: c.papers_analyzed, caption: `${c.papers_with_segments} with AI segments; ${c.papers_with_external_drafts || 0} external drafts`, icon: 'file', tone: 'violet' },
    { label: 'Candidate Research Gaps', value: c.candidate_questions, caption: 'Provisional question formulations', icon: 'opportunities', tone: 'teal' },
    { label: 'Questions Awaiting Review', value: c.awaiting_review, caption: `${c.approved_questions} researcher-approved questions`, icon: 'clock', tone: 'amber' },
  ];
  return <>
    <PageHeading eyebrow="Your research workspace" title="A clearer path to your next question." description="Explore the literature, check the evidence, and shape research questions you can stand behind.">
      <a className="button secondary" href="#/library"><Icon name="library"/>Browse papers</a>
    </PageHeading>
    <div className="stat-grid">{stats.map(s => <article className="stat-card" key={s.label}><div className={`stat-icon ${s.tone}`}><Icon name={s.icon}/></div><span>{s.label}</span><strong>{s.value}</strong><small>{s.caption}</small></article>)}</div>
    {first ? <section className="next-step"><div className="step-mark"><Icon name="book" size={28}/></div><div><span className="eyebrow">Start here</span><h2>Your next step: review the saved questions</h2><p>Read a question, open its supporting page, then keep, refine or reject the interpretation. Your draft stays local.</p></div><a className="button primary" href="#/review">Start Reviewing Research<Icon name="arrow"/></a></section> : <section className="next-step"><Icon name="shield" size={28}/><div><h2>{c.papers_discovered ? 'Your saved research is ready to explore' : 'Start with your saved literature'}</h2><p>{c.papers_discovered ? 'Browse papers or generate a report from existing results.' : 'This workspace has no saved paper records yet. Import research using the existing pipeline.'}</p></div></section>}
    <div className="dashboard-columns"><section className="panel"><SectionHeading eyebrow="The reading list" title="Papers requiring attention"><a href="#/library" className="text-link">View library<Icon name="arrow" size={16}/></a></SectionHeading>
      {data.papers.filter(p => p.review_status !== 'reviewed').slice(0, 3).map(p => <a href={`#/papers/${p.paper_id}`} className="attention-paper" key={p.paper_id}><div className="paper-symbol"><Icon name="file" size={22}/></div><div><StatusBadge status={p.analysis_status}/><h3>{p.paper.title}</h3><p>{p.paper.year || 'Year unavailable'}<span>·</span>{p.pdf_pages ? `${p.pdf_pages} PDF pages` : 'No acquired PDF'}<span>·</span>{p.question_count} candidate questions</p></div><Icon name="chevron"/></a>)}
      {!data.papers.some(p => p.review_status !== 'reviewed') && <Empty title="No papers awaiting attention">Approved reviews remain available in your library.</Empty>}
    </section><section className="panel progress-panel"><SectionHeading eyebrow="At a glance" title="Research progress"/>
      {[{ title: 'PDFs available', value: c.acquired_pdfs, total: c.papers_discovered, note: 'Source documents saved locally', tone: 'blue' }, { title: 'Interpretations available', value: data.papers.filter(p => p.saved_segments || p.analysis_origin || ['analyzed', 'researcher_reviewed'].includes(p.analysis_status)).length, total: c.papers_discovered, note: 'Includes provisional segments and external drafts', tone: 'violet' }, { title: 'Review finalized', value: c.reviewed_papers, total: c.papers_discovered, note: 'Requires explicit researcher approval', tone: 'teal' }].map(p => <div className="progress-item" key={p.title}><div><strong>{p.title}</strong><span>{p.value} of {p.total}</span></div><div className="progress-track" role="progressbar" aria-label={p.title} aria-valuenow={p.value} aria-valuemin={0} aria-valuemax={p.total || 1}><span className={p.tone} style={{ width: `${p.total ? p.value / p.total * 100 : 0}%` }}/></div><small>{p.note}</small></div>)}
      <div className="integrity-note"><Icon name="shield"/><p>Provisional questions are starting points. A matching quotation does not establish interpretation or novelty.</p></div>
    </section></div>
    <div className="dashboard-columns"><section className="panel"><SectionHeading eyebrow="Workspace timeline" title="Recent activity"/>
      {data.activity.length ? <ol className="activity-list">{data.activity.map((a, i) => <li key={`${a.created_at}-${i}`}><span className="activity-dot"/><div><strong>{a.action}</strong><Badge>{a.status.replaceAll('_', ' ')}</Badge><a href={`#/papers/${a.paper_id}`}>{a.title}</a><time>{date(a.created_at)}</time></div></li>)}</ol> : <p className="muted">No review activity yet. Save a draft to begin your review history.</p>}
    </section><section className="panel"><SectionHeading eyebrow="Ready to share locally" title="Latest research report"/>
      {data.latest_report ? <div className="latest-report"><div className="report-illustration"><Icon name="reports" size={40}/></div><Badge tone="blue">{reportKind[data.latest_report.report_kind]}</Badge><h3>{data.latest_report.title}</h3><p>{data.latest_report.paper_count} source papers · {date(data.latest_report.created_at)}</p><p className="muted">Includes source-backed provisional interpretations and their review status.</p><a className="button secondary" href={data.latest_report.viewer_url}>Open report<Icon name="external" size={16}/></a><a className="text-link" href="#/reports">View all reports</a></div> : <Empty icon="reports" title="Your first report is a click away">Generate a report from saved records, without contacting any research APIs.<a className="text-link" href="#/reports">Go to reports<Icon name="arrow" size={16}/></a></Empty>}
    </section></div>
  </>;
}
