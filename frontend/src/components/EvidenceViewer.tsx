import { useEffect, useRef, useState } from 'react';
import { useResource } from '../lib/useResource';
import { Badge, ErrorState, Icon, Loading } from './ui';
import type { PageText } from '../types';

export interface PageSelection { page: number; quote: string }
export default function EvidenceViewer({ paperId, pageCount, selection, onSelect, initialMode = 'text' }: {
  paperId: string; pageCount: number | null; selection: PageSelection; onSelect: (selection: PageSelection) => void; initialMode?: 'text' | 'pdf';
}) {
  const [mode, setMode] = useState(initialMode);
  const result = useResource<PageText>(`/api/papers/${paperId}/pages/${selection.page}${selection.quote ? `?quote=${encodeURIComponent(selection.quote)}` : ''}`);
  const url = `/api/papers/${paperId}/pdf#page=${selection.page}`;
  const page = result.data;
  const pageRef = useRef<HTMLDivElement>(null);
  const markRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (mode === 'text' && !result.loading && pageRef.current && markRef.current) {
      pageRef.current.scrollTop = Math.max(0, markRef.current.offsetTop - pageRef.current.clientHeight / 2);
    }
  }, [page, mode, result.loading]);
  const go = (value: number) => onSelect({ page: Math.max(1, Math.min(pageCount || 9999, value)), quote: '' });
  return <section className="evidence-viewer" aria-label="Supporting evidence viewer"><div className="evidence-heading"><div className="evidence-icon"><Icon name="book"/></div><div><span className="eyebrow">Go to the source</span><h2>Supporting evidence</h2></div></div>
    <div className="segmented-control" aria-label="Evidence display"><button className={mode === 'text' ? 'active' : ''} aria-pressed={mode === 'text'} onClick={() => setMode('text')}>Extracted text</button><button className={mode === 'pdf' ? 'active' : ''} aria-pressed={mode === 'pdf'} onClick={() => setMode('pdf')}>Original PDF</button></div>
    <div className="page-navigation"><button className="icon-button" aria-label="Previous PDF page" disabled={selection.page <= 1} onClick={() => go(selection.page - 1)}>←</button><label>PDF page <input aria-label="Physical PDF page" type="number" min={1} max={pageCount || undefined} value={selection.page} onChange={e => { const n = Number(e.target.value); if (Number.isInteger(n) && n >= 1) go(n); }}/>{pageCount ? ` of ${pageCount}` : ''}</label><button className="icon-button" aria-label="Next PDF page" disabled={!!pageCount && selection.page >= pageCount} onClick={() => go(selection.page + 1)}>→</button></div>
    {mode === 'pdf' ? <div className="native-pdf"><iframe key={url} src={url} title={`Original PDF, physical page ${selection.page}`}/><p>Browser PDF controls may show printed labels. Our references use physical PDF pages.</p></div> : result.loading ? <Loading label="Opening the saved page…"/> : result.error ? <ErrorState message={result.error} retry={result.reload}/> : page && <>
      <div className="extraction-notice"><Badge tone={page.validation_status === 'verified_quote' ? 'green' : 'neutral'}>{page.validation_status === 'verified_quote' ? 'Quotation located' : 'Saved extracted text'}</Badge><p>This is extracted text, not the original PDF rendering. Column order and spacing may differ.</p>{page.validation_status && page.validation_status !== 'verified_quote' && <p className="inline-error">This quotation was not located on this page. Check the original PDF before approving.</p>}</div>
      <div ref={pageRef} className="extracted-page" tabIndex={0} aria-label={`Extracted physical page ${selection.page}`}>
        {page.highlight ? <>{page.text.slice(0, page.highlight[0])}<mark ref={markRef}>{page.text.slice(page.highlight[0], page.highlight[1])}</mark>{page.text.slice(page.highlight[1])}</> : page.text}
      </div>{page.warnings?.length > 0 && <p className="small muted">Extraction notes: {page.warnings.join(' ')}</p>}
    </>}
    <a className="button secondary full-width" href={url} target="_blank" rel="noreferrer">Open original PDF page<Icon name="external" size={16}/></a><p className="small muted">If the embedded viewer is unavailable, use this button to open your browser’s PDF viewer.</p>
  </section>;
}
