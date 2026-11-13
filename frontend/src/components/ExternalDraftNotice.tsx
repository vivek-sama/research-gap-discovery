import type { Bundle } from '../types';

export function ExternalDraftNotice({ bundle }: { bundle: Bundle }) {
  if (!bundle.provenance) return null;
  if (bundle.provenance.kind === 'audited_gemini_recovery') return <aside className="callout" aria-label="Recovered Gemini analysis provenance">
    <strong>Recovered Gemini analysis · technical validation passed</strong>
    <p>The original request failed validation and was recovered through an audited offline policy. Interpretations remain provisional until separately approved. Keep and Save Draft do not approve findings. Literature verification remains pending after human review.</p>
  </aside>;
  return <aside className="callout" aria-label="External analysis provenance">
    <strong>External ChatGPT-assisted draft</strong>
    <p>These interpretations were imported from external AI assistance. They are not Gemini results or completed automated analyses. Keep and Save Draft do not approve findings. Literature verification remains pending after human review.</p>
    {bundle.original_external_record?.publication_note && <p>{bundle.original_external_record.publication_note}</p>}
    {bundle.original_external_record?.human_review_notes && <details><summary>Imported review notes (unverified)</summary><p>{bundle.original_external_record.human_review_notes}</p></details>}
    {!!bundle.quarantined_claims?.length && <details><summary>{bundle.quarantined_claims.length} interpretation excluded: quotation validation failed</summary>
      <p>The original text is preserved below. It cannot be selected or approved. Correct the external source document explicitly and reimport a new version if appropriate.</p>
      {bundle.quarantined_claims.map(c => <div key={c.claim_id}><p>{c.original.text || c.original.question}</p><p>{c.reason}</p>{c.original.evidence.map((e, i) => <blockquote key={i}>{e.quote}<footer>Claimed physical PDF page {e.page_number}</footer></blockquote>)}</div>)}
    </details>}
  </aside>;
}
