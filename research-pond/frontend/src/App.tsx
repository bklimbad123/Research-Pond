import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, ArrowDownToLine, ArrowRight, BookOpen, ChevronDown, CircleDot, Compass, FileText,
  CalendarDays, FlaskConical, FolderOpen, Layers3, Network, PanelLeftClose, PanelLeftOpen, Play,
  Plus, Route, Search, Settings2, Waypoints } from 'lucide-react';
import { api, AVAILABILITY, send } from './api';
import type { Answer, ClaimData, GraphData, Paper, Project, Run } from './api';
import { Dialog, DialogFrame, ProjectForm, RunForm, UploadForm } from './Dialogs';
import { Graph } from './Graph';
import type { MapNode } from './Graph';
import { Settings } from './Settings';
import { EdgeInspector, PaperInspector } from './Inspector';
import type { PaperDrawerSize } from './Inspector';
import { Findings } from './Findings';
import { ReadingPlan } from './ReadingPlan';
import { Library, RunHistory, SearchView, Timeline } from './Views';
import { useMediaQuery } from './useMediaQuery';

const NAV = [
  ['Citation map', Network], ['Paper library', BookOpen], ['Reading order', Route], ['Findings', Layers3],
  ['Timeline', CalendarDays], ['Search', Search], ['Research runs', Activity],
] as const;
type View = typeof NAV[number][0];
type Modal = 'new' | 'settings' | 'upload' | 'run' | 'export' | null;
const EMPTY_GRAPH: GraphData = { nodes: [], edges: [] };
const EMPTY_CLAIMS: ClaimData = { claims: [], links: [], shortlist: [] };
const READY = ['queued', 'running'];
const SIDEBAR_PREFERENCE = 'atlas.sidebarCollapsed';
const PAPER_DRAWER_PREFERENCE = 'atlas.paperDrawerSize';

function storedSidebarPreference() {
  try { return localStorage.getItem(SIDEBAR_PREFERENCE) === 'true'; }
  catch { return false; }
}

function storedPaperDrawerSize(): PaperDrawerSize {
  try {
    const size = localStorage.getItem(PAPER_DRAWER_PREFERENCE);
    return size === 'compact' || size === 'wide' ? size : 'standard';
  } catch { return 'standard'; }
}

function PondMark() {
  return <div className="pond-mark" aria-hidden="true">
    <svg viewBox="0 0 32 32" fill="none">
      <circle className="pond-ripple" cx="16" cy="16" r="5" />
      <circle className="pond-ripple" cx="16" cy="16" r="10" />
      <circle className="pond-ripple" cx="16" cy="16" r="14" />
      <circle className="pond-core" cx="16" cy="16" r="2" />
    </svg>
  </div>;
}

function EmptyAtlas({ create, sample, busy }: { create: () => void; sample: () => void; busy: boolean }) {
  return <section className="welcome panel">
    <div className="constellation" aria-hidden="true">
      <svg viewBox="0 0 520 390" fill="none">
        <g stroke="var(--graph-edge)" strokeWidth="1.2">
          <path d="M257 191L138 88 304 61 448 136 394 288 260 337 99 274 138 88M257 191L304 61M257 191L448 136M257 191L394 288M257 191L260 337M257 191L99 274M138 88L448 136M99 274L394 288" />
          <circle cx="257" cy="191" r="112" strokeDasharray="3 7" opacity=".6" /><circle cx="257" cy="191" r="169" opacity=".3" />
        </g>
        <circle cx="257" cy="191" r="26" fill="var(--tone-soft)" /><circle cx="257" cy="191" r="13" fill="var(--graph-seed)" />
        {[ [138,88], [304,61], [448,136], [394,288], [260,337], [99,274] ].map(([x,y], i) =>
          <circle key={i} cx={x} cy={y} r={i === 3 ? 9 : 6} fill={i === 3 ? 'var(--graph-topic)' : 'var(--graph-paper)'} />)}
      </svg>
    </div>
    <div className="welcome-copy">
      <span className="eyebrow"><CircleDot size={13} /> LOCAL RESEARCH WORKSPACE</span>
      <h1>Build a map of your research.</h1>
      <p>Start with a research question and a few papers. Explore what they cite and trace findings back to the page.</p>
      <div className="row wrap">
        <button className="primary" onClick={create}><Plus size={18} /> New project</button>
        <button className="secondary" onClick={sample} disabled={busy}><FlaskConical size={16} /> {busy ? 'Loading…' : 'Open sample project'}</button>
      </div>
    </div>
  </section>;
}

function CitationMap({ data, select, openEdge, active, highlights, topics, upload }: {
  data: GraphData; select: (id: string) => void; openEdge: (id: string) => void;
  active: string | null; highlights: string[]; topics: boolean; upload: () => void;
}) {
  const [filter, setFilter] = useState('');
  const [year, setYear] = useState('');
  const [query, setQuery] = useState('');
  const [layout, setLayout] = useState<'orbit' | 'grid'>('orbit');
  const years = [...new Set(data.nodes.map(p => p.year).filter(Boolean))].sort((a,b) => Number(b) - Number(a));
  const map = useMemo(() => {
    const q = query.trim().toLocaleLowerCase();
    const matching = data.nodes.filter(p => (!year || String(p.year) === year) && (!filter || filter === p.availability) &&
      (!q || `${p.title} ${p.authors.join(' ')} ${p.tags.join(' ')}`.toLocaleLowerCase().includes(q))
      && (!topics || p.tags.length > 0));
    const shown = [...matching].sort((a,b) => Number(highlights.includes(b.id)) - Number(highlights.includes(a.id))
      || Number(b.seed) - Number(a.seed) || b.relevance - a.relevance || a.title.localeCompare(b.title)).slice(0, 120);
    const ids = new Set(shown.map(p => p.id));
    const tags = topics ? [...new Set(shown.flatMap(p => p.tags))].sort().slice(0, 40) : [];
    const nodes: MapNode[] = [
      ...shown.map<MapNode>(p => ({
        id: p.id, title: p.title, seed: p.seed && !topics,
        tone: p.seed && !topics ? 'seed' : p.availability === 'full_text' ? 'paper' : 'metadata',
      })),
      ...tags.map<MapNode>(t => ({ id: 'topic:' + t, title: t, seed: true, tone: 'topic' })),
    ];
    return {
      total: matching.length,
      nodes,
      edges: topics ? shown.flatMap(p => p.tags.filter(t => tags.includes(t)).map(t => (
        { id: p.id + 'topic:' + t, source: p.id, target: 'topic:' + t }
      ))) : data.edges.filter(e => ids.has(e.source) && ids.has(e.target)),
      shown: shown.length,
    };
  }, [data, filter, year, query, topics, highlights]);

  return <section className="panel map-panel">
    <div className="toolbar map-toolbar">
      <label className="search-field"><Search size={16} /><input aria-label="Filter papers on map" value={query}
        onChange={e => setQuery(e.target.value)} placeholder="Filter papers…" /></label>
      <div className="row wrap">
        <select aria-label="Filter by publication year" value={year} onChange={e => setYear(e.target.value)}><option value="">All years</option>
          {years.map(y => <option key={y} value={String(y)}>{y}</option>)}</select>
        <select aria-label="Filter by availability" value={filter} onChange={e => setFilter(e.target.value)}><option value="">All availability</option>
          {Object.entries(AVAILABILITY).map(([key, label]) => <option value={key} key={key}>{label}</option>)}</select>
        <select aria-label="Graph layout" value={layout} onChange={e => setLayout(e.target.value as typeof layout)}>
          <option value="orbit">Orbit</option><option value="grid">Grid</option>
        </select>
      </div>
    </div>
    <div className="canvas">
      {map.nodes.length ? <Graph nodes={map.nodes} edges={map.edges} active={active} highlights={highlights}
        onSelect={id => { if (id.startsWith('topic:')) setQuery(id.slice(6)); else select(id); }}
        onEdge={topics ? undefined : openEdge} layout={layout} />
      : <div className="empty map-empty"><div className="empty-icon"><Waypoints size={28} strokeWidth={1.45} /></div>
        <h3>{!data.nodes.length ? 'Your map starts with a paper' : topics && !data.nodes.some(p => p.tags.length) ? 'Add tags to map topics' : 'No matching papers'}</h3>
        <p>{!data.nodes.length ? 'Import PDFs to see papers and the citations that connect them.' : topics && !data.nodes.some(p => p.tags.length) ? 'Open a paper and add topic tags in its Notes tab.' : 'Change the search or clear the filters.'}</p>
        {!data.nodes.length && <button className="primary" onClick={upload}><Plus size={17} /> Add papers</button>}
      </div>}
      <span className="canvas-label">{topics ? 'TOPIC MAP' : 'CITATION MAP'}</span>
    </div>
    <div className="map-footer"><div className="row wrap">
      <span className="key"><i className={topics ? "topic-dot" : "seed-dot"} /> {topics ? 'Topic' : 'Seed paper'}</span>
      <span className="key"><i /> Full text</span><span className="key"><i className="meta-dot" /> Abstract or metadata</span>
      {!topics && <span className="key"><ArrowRight size={14} /> Cites</span>}
    </div><span className="muted small">{map.shown}{map.total > map.shown ? ` / ${map.total}` : ''} papers shown</span></div>
  </section>;
}

export default function App() {
  const desktopLayout = useMediaQuery('(min-width: 721px)');
  const compactDesktopLayout = useMediaQuery('(max-width: 1100px)');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(storedSidebarPreference);
  const [paperDrawerSize, setPaperDrawerSize] = useState(storedPaperDrawerSize);
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState<Project | null>(null);
  const [graph, setGraph] = useState(EMPTY_GRAPH);
  const [claims, setClaims] = useState(EMPTY_CLAIMS);
  const [runs, setRuns] = useState<Run[]>([]);
  const [model, setModel] = useState<string | null>(null);
  const [view, setView] = useState<View>('Citation map');
  const [topics, setTopics] = useState(false);
  const [modal, setModal] = useState<Modal>(null);
  const [paperId, setPaperId] = useState<string | null>(null);
  const [edgeId, setEdgeId] = useState<string | null>(null);
  const [attachment, setAttachment] = useState<Paper>();
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [highlight, setHighlight] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [demoBusy, setDemoBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  function toggleSidebar() {
    const collapsed = !sidebarCollapsed;
    setSidebarCollapsed(collapsed);
    try { localStorage.setItem(SIDEBAR_PREFERENCE, String(collapsed)); }
    catch { /* Keep the current view when browser storage is unavailable. */ }
  }

  function changePaperDrawerSize(size: PaperDrawerSize) {
    setPaperDrawerSize(size);
    try { localStorage.setItem(PAPER_DRAWER_PREFERENCE, size); }
    catch { /* Keep the current size when browser storage is unavailable. */ }
  }

  const fetchProjects = useCallback(async () => {
    const items = await api<Project[]>('/projects'); setProjects(items); return items;
  }, []);

  const openProject = useCallback((item: Project) => {
    localStorage.setItem('atlas.project', item.id); setProject(item); setView('Citation map'); setTopics(false);
    setPaperId(null); setEdgeId(null); setAnswer(null); setHighlight(false); setError(''); setNotice('');
    setGraph(EMPTY_GRAPH); setClaims(EMPTY_CLAIMS); setRuns([]);
    setRefreshKey(n => n + 1);
  }, []);

  useEffect(() => {
    Promise.all([fetchProjects(), api<{ model: string | null }>('/health')]).then(([items, health]) => {
      setModel(health.model);
      const initial = items.find(p => p.id === localStorage.getItem('atlas.project')) ?? items[0];
      if (initial) openProject(initial);
    }).catch(e => setError(e.message)).finally(() => setLoading(false));
  }, [fetchProjects, openProject]);

  const id = project?.id;
  useEffect(() => {
    if (!id) return;
    let current = true;
    Promise.all([
      api<GraphData>(`/projects/${id}/graph/citations`), api<ClaimData>(`/projects/${id}/claims`), api<Run[]>(`/projects/${id}/runs`),
    ]).then(([g, c, r]) => {
      if (current) { setGraph(g); setClaims(c); setRuns(r); }
    }).catch(e => { if (current) setError(e.message); });
    return () => { current = false; };
  }, [id, refreshKey]);

  const activeRun = runs.find(r => READY.includes(r.status));
  useEffect(() => {
    if (!id || !activeRun) return;
    let current = true;
    const interval = window.setInterval(() => {
      api<Run[]>(`/projects/${id}/runs`).then(items => {
        if (!current) return;
        setRuns(items);
        if (!items.some(r => READY.includes(r.status))) {
          setRefreshKey(n => n + 1);
          void fetchProjects().catch(e => setError(e.message));
        }
      }).catch(e => { if (current) setError(e.message); });
    }, 1200);
    return () => { current = false; window.clearInterval(interval); };
  }, [id, activeRun?.id, fetchProjects]);

  const edge = graph.edges.find(e => e.id === edgeId);
  const highlights = useMemo(() => highlight ? answer?.highlight_nodes ?? [] : [], [highlight, answer]);
  const updated = () => { setRefreshKey(n => n + 1); void fetchProjects().catch(e => setError(e.message)); };
  const selectPaper = (selected: string) => { setPaperId(selected); setEdgeId(null); };
  const selectEdge = (selected: string) => { setEdgeId(selected); setPaperId(null); };
  const closeInspector = () => { setPaperId(null); setEdgeId(null); };
  const navigate = (target: View) => { setView(target); setPaperId(null); setEdgeId(null); setNotice(''); };
  const upload = (paper?: Paper) => { setAttachment(paper); setModal('upload'); };
  async function demo() {
    setDemoBusy(true); setError('');
    try {
      const result = await send<{ id: string }>('/demo');
      const items = await fetchProjects();
      const sample = items.find(p => p.id === result.id);
      if (sample) openProject(sample);
    } catch (e) { setError((e as Error).message); }
    finally { setDemoBusy(false); }
  }
  async function retry(run: Run) {
    try {
      setError('');
      const next = await send<Run>(`/research-runs/${run.id}/retry`);
      setRuns(items => [next, ...items]);
    } catch (e) { setError((e as Error).message); }
  }
  const sections = useMemo(() => [
    { label: 'Papers', value: graph.nodes.length, icon: FileText },
    { label: 'Citation links', value: graph.edges.length, icon: Waypoints },
    { label: 'Full text', value: graph.nodes.filter(n => n.active_file).length, icon: BookOpen },
    { label: 'Findings', value: claims.shortlist.length, icon: Layers3 },
  ], [graph, claims]);
  const paperDrawer = desktopLayout && Boolean(paperId);
  const showInspectorDrawer = desktopLayout && (paperDrawer || compactDesktopLayout);
  const inspector = paperId
    ? <PaperInspector id={paperId} papers={graph.nodes} refreshKey={refreshKey} close={closeInspector}
        open={selectPaper} attach={upload} updated={updated} key={paperId}
        sizing={paperDrawer ? { size: paperDrawerSize, setSize: changePaperDrawerSize } : undefined} />
    : edge ? <EdgeInspector edge={edge} papers={graph.nodes} close={closeInspector} open={selectPaper} /> : null;
  const inspectorClass = paperDrawer ? `inspector-drawer paper-drawer paper-drawer-${paperDrawerSize}`
    : showInspectorDrawer ? 'inspector-drawer' : 'inspector-inline';

  return <div className={`shell${sidebarCollapsed ? ' sidebar-collapsed' : ''}`}>
    <aside className="sidebar" id="workspace-sidebar" aria-label="Research Pond sidebar">
      <div className="sidebar-header">
        <div className="brand"><PondMark /><span>Research Pond</span></div>
        <button className="square sidebar-toggle" type="button" onClick={toggleSidebar}
          aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-expanded={!sidebarCollapsed} aria-controls="sidebar-content"
          title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
          {sidebarCollapsed ? <PanelLeftOpen size={17} aria-hidden="true" /> : <PanelLeftClose size={17} aria-hidden="true" />}
        </button>
      </div>
      <div className="sidebar-content" id="sidebar-content">
        <div className="workspace-picker">
          <div className="sidebar-label"><span>PROJECTS</span>
            {projects.length > 0 && <button aria-label="New project" title="New project" onClick={() => setModal('new')}><Plus size={16} /></button>}
          </div>
          {projects.length ? <label className="project-select" title={sidebarCollapsed ? 'Select project' : undefined}>
            {sidebarCollapsed && <FolderOpen className="project-picker-icon" size={17} aria-hidden="true" />}
            <select aria-label="Select project" value={id ?? ''}
            onChange={e => { const item = projects.find(p => p.id === e.target.value); if (item) openProject(item); }}>
            {projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
            {!sidebarCollapsed && <ChevronDown size={15} aria-hidden="true" />}
          </label>
            : <button className="sidebar-new" aria-label="New project" title={sidebarCollapsed ? 'New project' : undefined}
              onClick={() => setModal('new')}><Plus size={17} /><span>New project</span></button>}
        </div>
        <nav aria-label="Workspace views">
          <div className="sidebar-label">WORKSPACE</div>
          {NAV.map(([label, Icon]) => <button key={label} className={view === label && project ? 'active' : ''}
            aria-label={label} title={sidebarCollapsed ? label : undefined}
            aria-current={view === label && project ? 'page' : undefined}
            disabled={!project} onClick={() => navigate(label)}><Icon size={17} strokeWidth={1.7} /><span>{label}</span></button>)}
        </nav>
        <div className="sidebar-foot">
          <button className="side-setting" aria-label="Settings" title={sidebarCollapsed ? 'Settings' : undefined}
            onClick={() => setModal('settings')}><Settings2 size={16} /><span>Settings</span></button>
          <div className="local-status" title={sidebarCollapsed ? 'Local workspace' : undefined}><i /><span>Local workspace</span></div>
        </div>
      </div>
    </aside>
    <main>
      <header className="topbar">
        <div className="breadcrumb"><span>Workspace</span>{project && <><span>/</span><strong>{view}</strong></>}</div>
        {project && <div className="row wrap topbar-actions">
          <button className="quiet" onClick={() => setModal('export')}><ArrowDownToLine size={16} /> Export</button>
          <button className="secondary" onClick={() => upload()}><Plus size={17} /> Add papers</button>
          <button className="primary" onClick={() => activeRun ? navigate('Research runs') : setModal('run')}>
            {activeRun ? <Activity size={16} /> : <Play size={15} />} {activeRun ? 'Run in progress' : 'Run research'}
          </button>
        </div>}
      </header>
      <div className="main-inner">
        {error && <p className="banner error" role="alert">{error}<button className="text-button" onClick={() => setError('')}>Dismiss</button></p>}
        {notice && <p className="banner success" role="status">{notice}<button className="text-button" onClick={() => setNotice('')}>Dismiss</button></p>}
        {!project && (loading ? <p className="muted">Opening workspace…</p>
          : <EmptyAtlas create={() => setModal('new')} sample={demo} busy={demoBusy} />)}
        {project && <>
          <div className="project-heading">
            <p className="eyebrow"><Compass size={15} /> RESEARCH PROJECT</p>
            <h1>{project.name}</h1>
            <p className="research-question">{project.question}</p>
          </div>
          {view === 'Citation map' && <div className="stats">{sections.map(({ label, value, icon: Icon }) =>
            <div className="metric" key={label}><div className="metric-icon"><Icon size={18} /></div><div><strong>{value}</strong><span>{label}</span></div></div>)}</div>}
          {view === 'Citation map' && <div className="map-heading"><h2>Research map</h2><div className="row wrap">
            {highlight && <button className="text-button" onClick={() => setHighlight(false)}>Clear highlights</button>}
            <div className="segmented"><button className={!topics ? 'active' : ''} onClick={() => setTopics(false)}>Citations</button>
              <button className={topics ? 'active' : ''} onClick={() => setTopics(true)}>Topics</button></div></div></div>}
          <div className={`work-area${inspector && !showInspectorDrawer ? ' with-inspector' : ''}`}>
            <div className="work-view">
              {view === 'Citation map' && <CitationMap data={graph} select={selectPaper} openEdge={selectEdge} active={paperId}
                highlights={highlights} topics={topics} upload={() => upload()} key={id + ':' + topics} />}
              {view === 'Paper library' && <Library papers={graph.nodes} open={selectPaper} key={id} />}
              {view === 'Reading order' && <ReadingPlan project={project.id} refreshKey={refreshKey} open={selectPaper} key={id} />}
              {view === 'Timeline' && <Timeline papers={graph.nodes} open={selectPaper} key={id} />}
              {view === 'Findings' && <Findings data={claims} project={project.id} updated={updated} key={id} />}
              {view === 'Search' && <SearchView project={project.id} model={model} initial={project.question} answer={answer}
                setAnswer={setAnswer} onMap={() => { setHighlight(true); setTopics(false); navigate('Citation map'); }} key={id} />}
              {view === 'Research runs' && <RunHistory runs={runs} retry={retry} />}
            </div>
            {inspector && <DialogFrame className={inspectorClass}
              modal={showInspectorDrawer} label={paperId ? 'Paper details' : 'Citation details'} close={closeInspector}>
              {inspector}
            </DialogFrame>}
          </div>
        </>}
      </div>
    </main>
    {modal === 'settings' && <Settings project={project} close={() => setModal(null)}
      onProjectSaved={item => { setProject(item); updated(); setModal(null); }} />}
    {modal === 'new' && <Dialog title="New research project" close={() => setModal(null)}>
      <ProjectForm done={item => {
        openProject(item);
        void fetchProjects().catch(e => setError(e.message));
        setModal(null);
      }} />
    </Dialog>}
    {modal === 'upload' && project && <Dialog title={attachment ? 'Attach PDF' : 'Add papers'} close={() => setModal(null)}>
      <UploadForm project={project.id} paper={attachment} changed={updated} done={message => { updated(); setNotice(message); setModal(null); }} />
    </Dialog>}
    {modal === 'run' && project && <Dialog title="Run research" close={() => setModal(null)}>
      <RunForm project={project} model={model} done={run => { setRuns(items => [run, ...items]); navigate('Research runs'); setModal(null); }} />
    </Dialog>}
    {modal === 'export' && project && <Dialog title="Export project" close={() => setModal(null)}>
      <div className="dialog-form">{[['md', 'Markdown research report'], ['json', 'JSON project data'], ['csv', 'CSV paper library']].map(([format, label]) =>
        <a className="secondary export-link" key={format} href={`/api/projects/${project.id}/export/${format}`}>{label} <ArrowDownToLine size={16} /></a>)}</div>
    </Dialog>}
  </div>;
}
