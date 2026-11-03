import { useState } from 'react';
import { Badge, Empty, ErrorState, Icon, Loading, PageHeading } from '../components/ui';
import { request } from '../lib/api';
import { date } from '../lib/review';
import { useResource } from '../lib/useResource';
import type { Report } from '../types';

export default function Reports({ refresh }: { refresh: number }) {
  const result = useResource<Report[]>('/api/reports', refresh);
  const [excel, setExcel] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  async function generate() {
    setBusy(true); setError(''); setNotice('');
    try { await request<Report>('/api/reports', { excel }); setNotice('Your new report is ready. It uses saved results only; earlier reports are preserved.'); result.reload(); }
    catch (e) { setError(e instanceof Error ? e.message : 'The report could not be generated.'); }
    finally { setBusy(false); }
  }
  return <><PageHeading eyebrow="From reading to discussion" title="Research you can bring to the table." description="Open a saved report or create a fresh view of the current evidence and review decisions."/>
    <section className="report-builder"><div className="report-builder-icon"><Icon name="reports" size={32}/></div><div><h2>Generate from saved research</h2><p>One consolidated HTML report, with provisional and approved interpretations clearly labeled. No new AI, metadata or download requests.</p><label className="inline-checkbox"><input type="checkbox" checked={excel} disabled={busy} onChange={e => setExcel(e.target.checked)}/>Include an Excel workbook</label></div><button className="button primary" disabled={busy} onClick={generate}><Icon name="reports" size={17}/>{busy ? 'Generating report…' : 'Generate Report'}</button></section>
    {notice && <div className="success-panel" role="status"><Icon name="check"/>{notice}</div>}{error && <ErrorState message={error} retry={generate}/>}
    <div className="section-heading"><h2>Saved reports</h2><span className="muted small">Only reports belonging to the active source are shown</span></div>
    {result.loading ? <Loading/> : result.error ? <ErrorState message={result.error} retry={result.reload}/> : result.data?.length ? <div className="reports-list">{result.data.map((r, i) => <article className="panel saved-report" key={r.report_id}><div className="report-symbol"><Icon name="reports" size={26}/></div><div><div className="badge-row"><Badge tone={r.source.kind === 'synthetic' ? 'amber' : 'blue'}>{r.source.label}</Badge>{i === 0 && <Badge tone="green">Latest</Badge>}</div><h3>Research evidence and review</h3><p>{date(r.created_at)} · {r.paper_count} source papers</p><small className="muted">{r.topic}</small></div><div className="report-actions"><a className="button secondary" href={r.html_url} target="_blank" rel="noreferrer">Open HTML<Icon name="external" size={15}/></a>{r.excel_url && <a className="button quiet" href={r.excel_url} download>Download Excel</a>}</div></article>)}</div> : <Empty icon="reports" title="No reports in this data source">Generate your first report from the saved records above.</Empty>}
  </>;
}
