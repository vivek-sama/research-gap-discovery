import { Component, useCallback, useEffect, useRef, useState, type ErrorInfo, type ReactNode } from 'react';
import { ErrorState, Icon, Loading, SourceBadge, type IconName } from './components/ui';
import { useResource } from './lib/useResource';
import type { Session } from './types';
import Dashboard from './pages/Dashboard';
import Library from './pages/Library';
import Workspace from './pages/Workspace';
import Questions from './pages/Questions';
import Opportunities from './pages/Opportunities';
import Reports from './pages/Reports';
import ReportViewer from './pages/ReportViewer';
import Settings from './pages/Settings';
import GuidedReview, { GuidedPaperPicker } from './pages/GuidedReview';

const navigation: { path: string; label: string; icon: IconName }[] = [
  { path: 'dashboard', label: 'Dashboard', icon: 'dashboard' }, { path: 'library', label: 'Paper Library', icon: 'library' },
  { path: 'questions', label: 'Research Questions', icon: 'questions' }, { path: 'opportunities', label: 'Research Opportunities', icon: 'opportunities' },
  { path: 'reports', label: 'Reports', icon: 'reports' }, { path: 'settings', label: 'Settings', icon: 'settings' },
];

export class AppErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(_error: Error, _info: ErrorInfo) { /* Do not log private research data. */ }
  render() { return this.state.failed ? <main className="fatal-error"><ErrorState message="The workspace could not be displayed. Previously saved reviews remain in your database. Reload the application to continue." retry={() => window.location.reload()}/></main> : this.props.children; }
}

export default function App() {
  const initial = window.location.hash || '#/dashboard';
  const [route, setRoute] = useState(initial);
  const routeRef = useRef(initial);
  const dirtyRef = useRef(false);
  const [refresh, setRefresh] = useState(0);
  const [mobileMenu, setMobileMenu] = useState(false);
  const session = useResource<Session>('/api/session');
  const onDirty = useCallback((value: boolean) => { dirtyRef.current = value; }, []);
  useEffect(() => {
    if (!window.location.hash) window.history.replaceState(null, '', '#/dashboard');
    function changed() {
      const next = window.location.hash;
      if (next !== routeRef.current && dirtyRef.current && !window.confirm('Leave this paper and discard unsaved edits? Choose Cancel to stay and save your draft first.')) {
        window.history.replaceState(null, '', routeRef.current); return;
      }
      dirtyRef.current = false; routeRef.current = next; setRoute(next); setMobileMenu(false);
      window.scrollTo({ top: 0 });
    }
    function unloading(event: BeforeUnloadEvent) { if (dirtyRef.current) { event.preventDefault(); event.returnValue = ''; } }
    window.addEventListener('hashchange', changed); window.addEventListener('beforeunload', unloading);
    return () => { window.removeEventListener('hashchange', changed); window.removeEventListener('beforeunload', unloading); };
  }, []);
  const [path, query = ''] = route.replace(/^#\//, '').split('?');
  const paper = /^papers\/(paper-[a-f0-9]{32})$/.exec(path);
  const guidedPaper = /^review\/(paper-[a-f0-9]{32})$/.exec(path);
  const guided = path === 'review' || !!guidedPaper;
  const report = /^reports\/(report-[a-f0-9]{32})$/.exec(path);
  const current = paper ? 'library' : report ? 'reports' : path;
  const label = paper ? 'Paper workspace' : report ? 'Research report' : navigation.find(n => n.path === current)?.label || 'Page not found';
  function reloadData() {
    if (dirtyRef.current && !window.confirm('Refresh saved records? Unsaved guided changes remain in browser recovery; other unsaved workspace edits will be discarded.')) return;
    dirtyRef.current = false; setRefresh(v => v + 1);
  }
  let page: ReactNode = null;
  if (guidedPaper) page = <GuidedReview key={guidedPaper[1]} paperId={guidedPaper[1]} refresh={refresh} onDirty={onDirty}/>;
  else if (path === 'review') page = <GuidedPaperPicker refresh={refresh}/>;
  else if (paper) page = <Workspace key={paper[1]} paperId={paper[1]} query={query} refresh={refresh} onDirty={onDirty}/>;
  else if (report) page = <ReportViewer key={report[1]} reportId={report[1]} refresh={refresh}/>;
  else if (current === 'dashboard') page = <Dashboard refresh={refresh}/>;
  else if (current === 'library') page = <Library refresh={refresh}/>;
  else if (current === 'questions') page = <Questions refresh={refresh}/>;
  else if (current === 'opportunities') page = <Opportunities refresh={refresh}/>;
  else if (current === 'reports') page = <Reports refresh={refresh}/>;
  else if (current === 'settings' && session.data) page = <Settings session={session.data}/>;
  else page = <ErrorState message="This page is not available. Use the navigation to return to your paper library."/>;
  return <><a className="skip-link" href="#main-content" onClick={event => { event.preventDefault(); document.getElementById('main-content')?.focus(); }}>Skip to main content</a>
    <aside hidden={guided} className={`sidebar ${mobileMenu ? 'sidebar-open' : ''}`} aria-label="Main navigation"><a className="brand" href="#/dashboard"><span className="brand-mark"><Icon name="book" size={26}/></span><span>Research Gap<span>Discovery</span></span></a><div className="sidebar-topic"><span className="eyebrow">Active research topic</span><strong>AI in Venture Capital</strong><span className="topic-line"/></div><nav>{navigation.map(n => <a key={n.path} className={current === n.path ? 'active' : ''} aria-current={current === n.path ? 'page' : undefined} href={`#/${n.path}`}><Icon name={n.icon}/><span>{n.label}</span>{current === n.path && <span className="nav-indicator"/>}</a>)}</nav><div className="sidebar-footer"><span className="local-status"><span className="status-dot"/>Local research workspace</span><p>Your evidence. Your judgment.</p><small>No research API requests</small></div></aside>
    <div className={`application ${guided ? "application-guided" : ""}`}><header className="app-header"><button hidden={guided} className="icon-button menu-button" aria-label="Toggle navigation" aria-expanded={mobileMenu} onClick={() => setMobileMenu(v => !v)}>☰</button><nav aria-label="Breadcrumb" className="breadcrumb"><a href="#/dashboard">Workspace</a><Icon name="chevron" size={13}/>{paper && <><a href="#/library">Paper Library</a><Icon name="chevron" size={13}/></>}<span>{guided ? "Guided research review" : label}</span></nav><div className="header-right"><a href="#/new">Back to research assistant</a>{session.data && <SourceBadge source={session.data.source}/>}<button className="icon-button" aria-label="Refresh saved records" title="Refresh saved records" onClick={reloadData}><Icon name="refresh" size={18}/></button><span className="researcher-avatar" title="Local researcher workspace">R</span></div></header>
    <main id="main-content" tabIndex={-1} className={`main-content ${paper ? 'main-workspace' : ''}`}>
      {session.data?.source.kind === 'synthetic' && <div className="synthetic-banner" role="status">Synthetic demonstration — invented fixture papers for software testing. These are not academic findings.</div>}
      {session.loading ? <Loading label="Connecting to saved research…"/> : session.error ? <ErrorState message={session.error} retry={session.reload}/> : page}
    </main><footer className="app-footer"><span>Research Gap Discovery</span><span>Source-backed questions. Researcher-led decisions.</span></footer></div>
  </>;
}
