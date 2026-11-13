import { useState } from 'react';
import ResearchReport from '../components/ResearchReport';
import { Badge, ErrorState, Icon, Loading } from '../components/ui';
import { request } from '../lib/api';
import { reportKind } from '../lib/reports';
import { useResource } from '../lib/useResource';
import type { Report, ReportDocument } from '../types';

export default function ReportViewer({ reportId, refresh }: { reportId: string; refresh: number }) {
  const result = useResource<{ report: Report; document: ReportDocument }>(`/api/reports/${reportId}`, refresh);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function regenerate() {
    setBusy(true); setError('');
    try { const report = await request<Report>('/api/reports', { excel: result.data?.report.has_excel ?? true }); window.location.hash = report.viewer_url; }
    catch (e) { setError(e instanceof Error ? e.message : 'The report could not be regenerated.'); }
    finally { setBusy(false); }
  }
  if (result.loading) return <Loading label="Opening saved report…"/>;
  if (result.error || !result.data) return <ErrorState message={result.error} retry={result.reload}/>;
  const { report, document } = result.data;
  return <><a className="back-link" href="#/reports">← Back to report library</a><div className="report-viewer-toolbar"><div><Badge tone={report.report_kind === 'synthetic' ? 'amber' : 'blue'}>{reportKind[report.report_kind]}</Badge><p>Saved snapshot · paper workspaces may contain newer review decisions.</p></div><div className="button-row"><a className="button secondary" href={report.html_url} download="research-evidence-report.html"><Icon name="reports" size={16}/>Export HTML</a>{report.excel_url && <a className="button secondary" href={report.excel_url} download>Export Excel</a>}<button className="button quiet" disabled={busy} onClick={regenerate}><Icon name="refresh" size={16}/>{busy ? 'Regenerating…' : 'Regenerate report'}</button></div></div>{error && <ErrorState message={error}/>}<ResearchReport document={document}/></>;
}
