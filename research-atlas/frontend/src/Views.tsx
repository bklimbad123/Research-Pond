import { useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowRight, ArrowUpRight, BookOpen, Search as SearchIcon } from 'lucide-react';
import { AVAILABILITY, pdfUrl, send } from './api';
import type { Answer, Paper, Run } from './api';
import { Status } from './Inspector';

export function Library({ papers, open }: { papers: Paper[]; open: (id: string) => void }) {
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('');
  const matches = papers.filter(p => (!status || p.availability === status) &&
    (p.title + ' ' + p.authors.join(' ') + ' ' + p.tags.join(' ')).toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  return <section className="panel">
    <div className="panel-head"><h2>Paper library</h2><span className="muted small">{matches.length} papers</span></div>
    <div className="toolbar"><label className="search-field"><SearchIcon size={16} /><input aria-label="Search papers" placeholder="Search titles, authors, or tags" value={query} onChange={e => setQuery(e.target.value)} /></label>
      <select aria-label="Availability" value={status} onChange={e => setStatus(e.target.value)}><option value="">All availability</option>
        {Object.entries(AVAILABILITY).map(([key, label]) => <option value={key} key={key}>{label}</option>)}</select></div>
    <div className="table-scroll"><table><thead><tr><th>Paper</th><th>Year</th><th>Availability</th><th>Source</th></tr></thead><tbody>
      {matches.map(paper => <tr key={paper.id}><td><button className="table-title" onClick={() => open(paper.id)}>{paper.title}</button>
        <span className="muted small">{paper.authors.join(', ')}{paper.seed ? ' · Seed paper' : ''}</span></td>
        <td>{paper.year ?? '—'}</td><td><Status paper={paper} /></td><td>{paper.source}</td></tr>)}
    </tbody></table></div>
    {!matches.length && <div className="empty inline"><BookOpen size={25} /><p>{papers.length ? 'No papers match these filters.' : 'Add a PDF to start your library.'}</p></div>}
  </section>;
}

export function Timeline({ papers, open }: { papers: Paper[]; open: (id: string) => void }) {
  const [tag, setTag] = useState('');
  const tags = [...new Set(papers.flatMap(p => p.tags))].sort();
  const years = [...new Set(papers.map(p => p.year))].sort((a, b) => (b ?? 0) - (a ?? 0));
  return <section className="panel"><div className="panel-head"><h2>Publication timeline</h2>
    <select aria-label="Topic" value={tag} onChange={e => setTag(e.target.value)}><option value="">All topics</option>{tags.map(t => <option key={t}>{t}</option>)}</select></div>
    <div className="timeline">{years.map(year => {
      const items = papers.filter(p => p.year === year && (!tag || p.tags.includes(tag)));
      return items.length ? <div className="timeline-row" key={year ?? 'unknown'}><strong>{year ?? 'Undated'}</strong>
        <div>{items.map(p => <button className="timeline-paper" key={p.id} onClick={() => open(p.id)}><span>{p.title}</span><ArrowRight size={15} /></button>)}</div>
      </div> : null;
    })}{!years.length && <p className="muted">Publications will appear here after import.</p>}</div>
  </section>;
}

export function SearchView({ project, model, initial, answer, setAnswer, onMap }: {
  project: string; model: string | null; initial: string; answer: Answer | null;
  setAnswer: (a: Answer | null) => void; onMap: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function search(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setBusy(true); setError('');
    const form = new FormData(e.currentTarget);
    try {
      setAnswer(await send<Answer>(`/projects/${project}/answer`, {
        query: form.get('query'), synthesize: form.has('synthesize'),
      }));
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <section className="panel"><div className="panel-head"><h2>Search evidence</h2></div>
    <form className="inset dialog-form" onSubmit={search}><label>Search your corpus<input name="query" required defaultValue={initial}
      maxLength={1200} placeholder="Ask a question or enter keywords" /></label>
      {model && <label className="check"><input name="synthesize" type="checkbox" /> Synthesize with local Ollama</label>}
      <div><button className="primary" disabled={busy}><SearchIcon size={16} /> {busy ? 'Searching…' : 'Search evidence'}</button></div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
    {answer && <div className="inset answer">
      <div className="row wrap"><span className="tag">{answer.mode}</span>{answer.evidence.length > 0 &&
        <button className="text-button" onClick={onMap}>Highlight papers on graph <ArrowRight size={15} /></button>}</div>
      <h3>{answer.answer}</h3>
      {answer.evidence.map(entry => <article className="reference" key={entry.id}><strong>{entry.title}</strong>
        <p className="muted small">{entry.section} {entry.page ? `· p. ${entry.page}` : '· Abstract only'}</p>
        <blockquote>{entry.text}</blockquote>
        {entry.page && <a href={pdfUrl(entry.paper_id, entry.file_id, entry.page)} target="_blank" rel="noreferrer">Open source PDF <ArrowUpRight size={14} /></a>}
      </article>)}
    </div>}
  </section>;
}

export function RunHistory({ runs, retry }: { runs: Run[]; retry: (run: Run) => void }) {
  return <section className="panel"><div className="panel-head"><h2>Research runs</h2></div>
    {runs.length === 0 && <p className="inset muted">Run research to resolve references, discover papers, and extract candidate evidence.</p>}
    {runs.map(run => <article className="run" key={run.id}>
      <div className="row wrap"><span className={`tag run-${run.status}`}>{run.status}</span><span className="small muted">{new Date(run.created_at.replace(' ', 'T') + 'Z').toLocaleString()}</span>
        {['partial', 'failed', 'interrupted'].includes(run.status) && <button className="secondary" onClick={() => retry(run)}>Retry run</button>}</div>
      <p className="muted">{run.progress.added ?? 0} discovered · {run.progress.resolved ?? 0} resolved · {run.progress.analyzed ?? 0} analyzed · {run.progress.requests ?? 0} requests</p>
      {run.error && <p className="error">{run.error}</p>}
      {run.progress.warnings?.map(w => <p className="muted small" key={w}>{w}</p>)}
    </article>)}
  </section>;
}
