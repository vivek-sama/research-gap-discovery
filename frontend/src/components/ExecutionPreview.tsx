import { useEffect, useState } from 'react';
import { request } from '../lib/api';
import type { ExecutionPreview as Preview } from '../lib/sessions';
import { ErrorState } from './ui';

const stages: Record<string, string> = { preparing_research: 'Preparing research', reviewing_selected_papers: 'Reviewing selected papers',
  analyzing_research_gaps: 'Analyzing research gaps', checking_source_evidence: 'Checking source evidence', research_ready: 'Research ready' };
const finished = (state: string) => ['ready', 'ready_report_failed', 'failed', 'validation_failed', 'stale_sources'].includes(state);

export default function ExecutionPreview({ sessionId, preview, onComplete }: { sessionId: string; preview: Preview; onComplete: () => void }) {
  const [job, setJob] = useState(preview), [active, setActive] = useState(false), [error, setError] = useState('');
  const [reviewer, setReviewer] = useState('');
  const [approved, setApproved] = useState(false), [sharing, setSharing] = useState(false), [provisional, setProvisional] = useState(false);
  useEffect(() => setJob(preview), [preview]);
  useEffect(() => {
    if (!active && job.state !== 'running') return;
    const abort = new AbortController();
    const timer = window.setInterval(() => {
      request<Preview>(`/api/research-sessions/${sessionId}/execution`, undefined, abort.signal).then(value => {
        if (abort.signal.aborted) return;
        setJob(value);
        if (finished(value.state)) { setActive(false); onComplete(); }
      }).catch(e => { if (!abort.signal.aborted) setError(e instanceof Error ? e.message : 'Cannot read saved execution status.'); });
    }, 1500);
    return () => { abort.abort(); window.clearInterval(timer); };
  }, [active, job.state, sessionId, onComplete]);
  async function execute() {
    setActive(true); setError('');
    try {
      const value = await request<Preview>(`/api/research-sessions/${sessionId}/execute`, {
        execution_id: job.execution_id, request_key: job.request_key, reviewer,
        authorize_one_request: approved, authorize_content_sharing: sharing, understand_provisional: provisional,
      });
      setJob(value); setActive(false); onComplete();
    } catch (e) { setActive(false); setError(e instanceof Error ? e.message : 'Analysis could not start.'); }
  }
  const history = <><p>Last saved stage: <strong>{stages[job.stage] || job.stage}</strong></p><ol aria-label="Recorded research stages">{job.stages.map((s, i) => <li key={`${s.stage}-${i}`}>{stages[s.stage] || s.stage}</li>)}</ol>
    <p>{job.actual_provider_attempts} external provider attempts{job.simulated ? ` · ${job.simulated_provider_attempts} simulated attempts` : ''}. Literature verification has not been performed.</p></>;
  if (job.state === 'ready' || job.state === 'ready_report_failed') return <details className="advanced-details"><summary>Research ready — execution details</summary>{job.simulated && <p><strong>SIMULATED offline provider output. This tests software integration, not academic research quality.</strong></p>}{history}{job.state === 'ready_report_failed' && <p>Validated questions were saved, but the report could not be written. Export can be retried without another model request.</p>}</details>;
  return <section className="honest-empty" aria-label="Research execution preview">
    <h2>{job.state === 'validation_failed' ? 'Original analysis failed citation validation' : job.state === 'failed' ? 'Original analysis did not complete' : job.can_execute ? 'Your research request is ready.' : 'New research needs authorization'}</h2>
    {job.simulated && <p><strong>SIMULATED provider configuration — synthetic software test only.</strong></p>}
    <p>{job.inventory.length} papers selected. {job.inventory.filter(p => p.status === 'interpretation_available').length} saved paper interpretations available.</p>
    <p>{job.request_key ? 'New cross-paper analysis required.' : 'Source preparation or discovery is required before cross-paper analysis.'}</p>
    {job.request_key && <><p>{job.provider} ({job.model}) would receive the research request, specifications, structured interpretations and verified source excerpts. Full PDFs and private research notes are not part of this synthesis request.</p>
      <p>Expected requests: {job.expected_requests}. Maximum permitted by the recorded budget: {job.maximum_permitted_requests}. No retries or model fallback.</p>
      <p>Requests remaining in the recorded allowance: {job.remaining_permitted_requests ?? (job.can_execute ? 1 : 0)}.</p>
      <p>Independent free-tier and disabled-billing confirmation: {job.independent_free_tier_confirmed ? job.simulated ? 'simulated fixture attestation only' : 'recorded server-side' : 'not recorded for a new pilot'}. A browser checkbox cannot verify provider billing.</p></>}
    {job.blockers.length > 0 && <ul>{job.blockers.map(b => <li key={b}>{b}</li>)}</ul>}
    <details><summary>Selected source material</summary><ul>{job.inventory.map(p => <li key={p.paper_id}>{p.title} — {p.status === 'interpretation_available' ? p.external_draft ? 'provisional external draft' : 'saved usable analysis' : p.reason || 'individual-paper analysis needed'}{p.extraction_status === 'partial' ? '; partial extraction' : ''}</li>)}</ul></details>
    {job.discovery && <><h3>Discovery preparation — not executed</h3><p>{job.discovery.reason || job.discovery.providers?.join(', ')}</p><ul>{job.discovery.required_authorizations?.map(a => <li key={a}>{a}</li>)}</ul><p>{job.discovery.pdf_policy}</p></>}
    {job.error_category && <p role="alert">Analysis did not complete: {job.error_category}. No automatic retry was made.{job.quarantine_id ? ' An invalid draft was preserved privately in quarantine; it is not a validated result.' : ''}</p>}
    {job.quarantine_status && !job.quarantine_id && <p role="alert">The invalid response could not be retained in private quarantine ({job.quarantine_status}). It was excluded from results and the trusted cache.</p>}
    {error && <ErrorState message={error}/>}
    {history}
    {job.request_key && !finished(job.state) && <fieldset className="paper-selection" disabled={active || job.state === 'running'}><legend>Explicit request authorization</legend>
      <div className="research-fields"><label>Reviewer name<input maxLength={160} value={reviewer} onChange={e => setReviewer(e.target.value)}/></label></div>
      <label><input type="checkbox" checked={approved} onChange={e => setApproved(e.target.checked)}/><span>I authorize this single model request within the separately recorded allowance.</span></label>
      <label><input type="checkbox" checked={sharing} onChange={e => setSharing(e.target.checked)}/><span>I authorize submitting the selected structured interpretations and excerpts to this provider.</span></label>
      <label><input type="checkbox" checked={provisional} onChange={e => setProvisional(e.target.checked)}/><span>I understand that execution does not approve academic findings or verify literature-wide novelty.</span></label>
      <button className="minimal-primary" disabled={!reviewer.trim() || !approved || !sharing || !provisional || !job.can_execute || active} onClick={() => void execute()}>Authorize and run analysis</button>
    </fieldset>}
  </section>;
}
