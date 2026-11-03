import { useState } from 'react';
import { Badge, Empty, ErrorState, Icon, Loading, PageHeading } from '../components/ui';
import { request } from '../lib/api';
import { reportDate, reportGroups, reportKind } from '../lib/reports';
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
  const groups = reportGroups(result.data || []);
  return <><PageHeading eyebrow="From reading to discussion" title="Research you can bring to the table." description="Read a saved report inside your workspace, or export a self-contained copy for discussion."/>
    <section className="report-builder"><div className="report-builder-icon"><Icon name="reports" size={32}/></div><div><h2>Generate from saved research</h2><p>Create an updated snapshot of the evidence and review decisions. Opening a saved report never starts new analysis or generates another version.</p><label className="inline-checkbox"><input type="checkbox" checked={excel} disabled={busy} onChange={e => setExcel(e.target.checked)}/>Include an Excel workbook</label></div><button className="button primary" disabled={busy} onClick={generate}><Icon name="reports" size={17}/>{busy ? 'Generating report…' : 'Generate Report'}</button></section>
    {notice && <div className="success-panel" role="status"><Icon name="check"/>{notice}</div>}{error && <ErrorState message={error} retry={generate}/>}
    <div className="section-heading"><h2>Saved reports</h2><span className="muted small">Earlier versions are retained in each report’s history</span></div>
    {result.loading ? <Loading/> : result.error ? <ErrorState message={result.error} retry={result.reload}/> : groups.length ? <div className="reports-list">{groups.map(({ key, latest: r, older }, index) => <article className="panel report-library-group" key={key}>
      <div className="saved-report report-library-latest"><div className="report-symbol"><Icon name="reports" size={26}/></div><div className="report-library-description"><div className="badge-row"><Badge tone={r.report_kind === 'synthetic' ? 'amber' : 'blue'}>{reportKind[r.report_kind]}</Badge>{index === 0 && <Badge tone="green">Latest report</Badge>}</div><h3>{r.title}</h3><p><time dateTime={r.created_at}>{reportDate(r.created_at)}</time> · {r.paper_count} source papers</p><p>{r.question_formulations} source question formulations · {r.approved_questions} researcher-approved questions</p><Badge tone={r.approved_questions ? 'green' : 'amber'}>{r.review_status}</Badge><p className="small muted">{r.source.label} · {older.length + 1} saved version{older.length ? 's' : ''}</p></div>
      <div className="report-actions"><a className="button primary" href={r.viewer_url}>Open report<Icon name="arrow" size={15}/></a><a className="button secondary" href={r.html_url} download="research-evidence-report.html">Export HTML</a>{r.excel_url && <a className="button quiet" href={r.excel_url} download>Download Excel</a>}</div></div>
      {!!older.length && <details className="report-version-history"><summary>Earlier versions ({older.length})</summary><p className="small muted">Every saved report is retained. Matching research content may still have different audit details.</p>{older.map((v, i) => <div className="report-version-row" key={v.report_id}><div><strong>Version {older.length - i}</strong><time dateTime={v.created_at}>{reportDate(v.created_at)}</time><p>{v.paper_count} papers · {v.approved_questions} approved questions</p><small>{v.content_signature === r.content_signature ? 'Same findings and review status as the latest report' : 'Different saved research content or review status'}</small></div><div className="button-row"><a className="button secondary" href={v.viewer_url}>Open version</a><a className="button quiet" href={v.html_url} download="research-evidence-report.html">Export HTML</a>{v.excel_url && <a className="button quiet" href={v.excel_url} download>Excel</a>}</div></div>)}</details>}
    </article>)}</div> : <Empty icon="reports" title="No reports in this data source">Generate your first report from the saved records above.</Empty>}
  </>;
}
