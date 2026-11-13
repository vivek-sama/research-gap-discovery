import { useCallback, useEffect, useRef, useState } from 'react';
import AdvancedApp from './AdvancedApp';
export { AppErrorBoundary } from './AdvancedApp';
import { ErrorState, Icon, Loading } from './components/ui';
import { useResource } from './lib/useResource';
import type { Session } from './types';
import type { SessionIndex } from './lib/sessions';
import Research from './pages/Research';
import SimpleLibrary from './pages/SimpleLibrary';
import './minimal.css';

export default function App() {
  const [route, setRoute] = useState(window.location.hash || '#/new');
  const routeRef = useRef(route), dirty = useRef(false);
  const advanced = useRef(/^#\/(dashboard|review|papers|questions|opportunities|reports)(\/|\?|$)/.test(route));
  const [menu, setMenu] = useState(false);
  const session = useResource<Session>('/api/session');
  const index = useResource<SessionIndex>('/api/research-sessions');
  const onDirty = useCallback((value: boolean) => { dirty.current = value; }, []);
  useEffect(() => {
    // Let the preserved advanced workspace's unsaved-review guard settle the
    // hash before replacing its component with the simple assistant.
    const changed = () => queueMicrotask(() => {
      const next = window.location.hash || '#/new';
      if (dirty.current && next !== routeRef.current && !window.confirm('Leave without saving these changes? Previously saved research remains available.')) { window.history.replaceState(null, '', routeRef.current); return; }
      dirty.current = false; routeRef.current = next; setRoute(next); setMenu(false); window.scrollTo(0, 0);
      if (/^#\/(new|sessions)(\/|$)/.test(next)) advanced.current = false;
      else if (/^#\/(dashboard|review|papers|questions|opportunities|reports)(\/|\?|$)/.test(next)) advanced.current = true;
    });
    const unloading = (e: BeforeUnloadEvent) => { if (dirty.current) { e.preventDefault(); e.returnValue = ''; } };
    window.addEventListener('hashchange', changed); window.addEventListener('beforeunload', unloading);
    return () => { window.removeEventListener('hashchange', changed); window.removeEventListener('beforeunload', unloading); };
  }, []);
  const path = route.replace(/^#\//, '');
  const selected = /^sessions\/(session-[a-f0-9]{32})$/.exec(path)?.[1];
  if (advanced.current) return <AdvancedApp/>;
  const library = path.startsWith('library'), settings = path === 'settings';
  return <div className="minimal-app"><a className="skip-link" href="#minimal-main">Skip to main content</a>
    <aside className={`minimal-sidebar ${menu ? 'is-open' : ''}`} aria-label="Research navigation"><a className="minimal-brand" href="#/new"><Icon name="book" size={23}/><span>Research Gap Discovery</span></a>
      <a className="new-research" href="#/new"><span>+</span> New Research</a>
      <div className="session-list"><p className="quiet-label">Saved research</p>{index.data?.sessions.map(s => <a key={s.session_id} href={`#/sessions/${s.session_id}`} className={selected === s.session_id ? 'selected' : ''}>{s.title}<small>{s.status === 'saved_provisional' ? 'Provisional questions' : s.status === 'partial_review' ? 'Partial review' : 'Saved request'}</small></a>)}{index.data?.sessions.length === 0 && <p className="sidebar-empty">Your saved research will appear here.</p>}</div>
      <nav className="minimal-bottom"><a href="#/library"><Icon name="library" size={18}/>Paper Library</a><a href="#/settings"><Icon name="settings" size={18}/>Settings</a><p>Stored locally on this device</p></nav>
    </aside>
    <div className="minimal-main"><header className="minimal-header"><button className="icon-button minimal-menu" aria-label="Toggle navigation" aria-expanded={menu} onClick={() => setMenu(v => !v)}>&#9776;</button><span>{library ? 'Paper Library' : settings ? 'Settings' : 'Research workspace'}</span><span className="workspace-label">{session.data?.source.kind === 'synthetic' ? 'Synthetic demonstration' : session.data?.source.label}</span></header>
      <main id="minimal-main" tabIndex={-1}>
        {session.data?.source.kind === 'synthetic' && <p className="synthetic-banner">Synthetic demonstration &mdash; invented fixture records for software testing.</p>}
        {index.loading || session.loading ? <Loading label="Opening your local workspace..."/> : index.error || session.error ? <ErrorState message={index.error || session.error} retry={() => { index.reload(); session.reload(); }}/> : index.data && <>
          {index.data.import_warning && <p role="alert" className="session-message">{index.data.import_warning}</p>}
          {library ? <SimpleLibrary key={path} paperId={/^library\/(paper-[a-f0-9]{32})$/.exec(path)?.[1]}/> : settings ? <div className="simple-settings"><h1>Settings</h1><section><h2>Your local workspace</h2><p>{session.data?.source.label}</p><p>Sessions and research notes are saved in SQLite on this device. Page refreshes and application restarts preserve saved work.</p><p>Ordinary browsing, Start Research and exports make no external research requests.</p></section><section><h2>Research safeguards</h2><p>Questions remain provisional until explicit researcher review. Literature verification and final approval are separate decisions.</p><p>Both Gemini allowances are spent: 18/18 and 1/1. New research operations require separate authorization.</p></section><details><summary>Advanced research tools</summary><p>Default startup opens the four-paper benchmark. For the older workspace use start-dashboard.cmd --workspace technical-evaluation.</p><a href="#/dashboard">Open advanced review and reporting tools</a></details></div> : <Research key={selected || 'new'} id={selected} index={index.data} onSaved={index.reload} onDirty={onDirty}/>}
        </>}
      </main>
    </div>
  </div>;
}
