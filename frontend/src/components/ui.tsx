import { useEffect, useRef, type ReactNode } from 'react';
import { humanize } from '../lib/review';
import type { Source } from '../types';

export type IconName = 'dashboard' | 'library' | 'questions' | 'opportunities' | 'reports' | 'settings' | 'arrow' | 'search' | 'check' | 'book' | 'clock' | 'close' | 'file' | 'refresh' | 'external' | 'shield' | 'chevron';
const paths: Record<IconName, ReactNode> = {
  dashboard: <><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></>,
  library: <><path d="M4 4h5v16H4zM10 4h5v16h-5zM16 5l4-1 3 15-4 1z"/></>,
  questions: <><path d="M20 14a7 7 0 0 1-7 7H4l-2 2V10a8 8 0 0 1 16-4"/><path d="M9 8a3 3 0 1 1 4 3c-1 1-1 1-1 3M12 17h.01"/></>,
  opportunities: <><path d="m12 2 2.5 6.5L21 11l-6.5 2.5L12 20l-2.5-6.5L3 11l6.5-2.5zM20 2v4m-2-2h4"/></>,
  reports: <><path d="M14 2H5v20h14V7zM14 2v6h5M8 13h8M8 17h6"/></>,
  settings: <><path d="m9 3-1 3-3 1-2 3 2 3v4l3 2 3-1 3 1 3-2v-4l2-3-2-3-3-1-1-3z"/><circle cx="11" cy="11" r="3"/></>,
  arrow: <path d="M5 12h14m-5-5 5 5-5 5"/>,
  search: <><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></>,
  check: <path d="m5 12 4 4L19 6"/>,
  book: <><path d="M3 4h6l3 2 3-2h6v15h-6l-3 2-3-2H3zM12 6v15"/></>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  close: <path d="m6 6 12 12M6 18 18 6"/>,
  file: <><path d="M14 3H5v18h14V8zM14 3v5h5M8 12h8M8 16h5"/></>,
  refresh: <><path d="M20 7V3l-3 3a8 8 0 1 0 3 9M20 3h-5"/></>,
  external: <><path d="M14 3h7v7M21 3 11 13M10 5H4v15h15v-6"/></>,
  shield: <><path d="m12 2 8 3v7c0 5-8 10-8 10S4 17 4 12V5z"/><path d="m8 11 3 3 5-6"/></>,
  chevron: <path d="m9 5 7 7-7 7"/>,
};
export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}
export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: string }) { return <span className={`badge badge-${tone}`}>{children}</span>; }
export function SourceBadge({ source }: { source: Source }) { return <Badge tone={source.kind === 'synthetic' ? 'amber' : 'green'}><span className="status-dot" />{source.kind === 'synthetic' ? 'Synthetic demonstration' : 'Real research'}<span className="badge-divider">/</span>{source.label}</Badge>; }
export function StatusBadge({ status }: { status: string }) {
  const labels: Record<string, string> = { external_draft: 'External ChatGPT draft: review needed', segments_saved: 'AI segments · review needed', no_analysis: 'Analysis not available', researcher_reviewed: 'Researcher reviewed', analyzed: 'AI analysis complete', attention_required: 'Needs attention', pending: 'Pending review', select: 'Kept in draft', reject: 'Rejected', uncertain: 'Not verified', awaiting_review: 'Awaiting review', not_started: 'Not started', draft: 'Draft saved', reviewed: 'Reviewed' };
  return <Badge tone={['researcher_reviewed', 'reviewed'].includes(status) ? 'green' : ['select', 'analyzed', 'draft'].includes(status) ? 'blue' : ['segments_saved', 'pending', 'awaiting_review', 'attention_required', 'uncertain'].includes(status) ? 'amber' : 'neutral'}>{labels[status] || humanize(status)}</Badge>;
}
export function Loading({ label = 'Loading saved research…' }: { label?: string }) { return <div className="loading-state" role="status"><span className="spinner" />{label}</div>; }
export function ErrorState({ message, retry }: { message: string; retry?: () => void }) { return <div className="error-panel" role="alert"><Icon name="shield"/><div><strong>We couldn’t complete that request</strong><p>{message}</p>{retry && <button className="button secondary" onClick={retry}>Try again</button>}</div></div>; }
export function Empty({ icon = 'book', title, children, action }: { icon?: IconName; title: string; children: ReactNode; action?: ReactNode }) { return <div className="empty-state"><div className="empty-icon"><Icon name={icon} size={30}/></div><h3>{title}</h3><p>{children}</p>{action}</div>; }
export function SectionHeading({ eyebrow, title, children }: { eyebrow?: string; title: string; children?: ReactNode }) { return <div className="section-heading"><div>{eyebrow && <span className="eyebrow">{eyebrow}</span>}<h2>{title}</h2></div>{children}</div>; }
export function PageHeading({ eyebrow, title, description, children }: { eyebrow: string; title: string; description: string; children?: ReactNode }) { return <div className="page-heading"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{description}</p></div>{children && <div className="heading-actions">{children}</div>}</div>; }
export function Modal({ title, children, onClose, wide = false }: { title: string; children: ReactNode; onClose: () => void; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const dialog = ref.current!; dialog.showModal(); dialog.querySelector<HTMLElement>('form input, form textarea, form select')?.focus({ preventScroll: true }); return () => dialog.close(); }, []);
  return <dialog ref={ref} className={`modal ${wide ? 'modal-wide' : ''}`} onCancel={event => { event.preventDefault(); onClose(); }} aria-labelledby="modal-title"><div className="modal-heading"><h2 id="modal-title">{title}</h2><button className="icon-button" onClick={onClose} aria-label="Close dialog"><Icon name="close"/></button></div>{children}</dialog>;
}
export function safeExternal(value: string): string | undefined { try { const url = new URL(value); if (['http:', 'https:'].includes(url.protocol) && !url.username) return url.href; } catch { /* Unknown source URL stays unlinked. */ } return undefined; }
