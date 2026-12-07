import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowUpRight, BookOpen, FileText, Link2, X } from 'lucide-react';
import { api, AVAILABILITY, KINDS, pdfUrl, send } from './api';
import type { Edge, Paper, PaperDetail, Passage } from './api';
import { Dialog } from './Dialogs';

const PAPER_DRAWER_SIZES = { compact: 'Compact', standard: 'Standard', wide: 'Wide' } as const;
export type PaperDrawerSize = keyof typeof PAPER_DRAWER_SIZES;
type PaperDrawerSizing = { size: PaperDrawerSize; setSize: (size: PaperDrawerSize) => void };

export function Status({ paper }: { paper: Pick<Paper, 'availability'> }) {
  return <span className={`status ${paper.availability}`}><i />{AVAILABILITY[paper.availability]}</span>;
}

export function EdgeInspector({ edge, papers, close, open }: {
  edge: Edge; papers: Paper[]; close: () => void; open: (id: string) => void;
}) {
  const title = (id: string) => papers.find(p => p.id === id)?.title ?? 'Paper';
  return <aside className="inspector">
    <div className="inspector-head"><span><Link2 size={15} /> Citation</span><button className="square" aria-label="Close citation" onClick={close}><X size={18} /></button></div>
    <div className="inspector-body">
      <h3>{title(edge.source)}</h3>
      <p className="muted small">cites</p>
      <button className="text-button" onClick={() => open(edge.target)}>{title(edge.target)} <ArrowUpRight size={15} /></button>
      <h4>Source records</h4>
      {edge.provenance.map((item, i) => <article className="reference" key={i}>
        <strong>{item.origin}</strong>{item.confidence !== null && <span> · {Math.round(item.confidence * 100)}% match</span>}
        {item.evidence && <p>{item.evidence}</p>}
      </article>)}
    </div>
  </aside>;
}

export function PaperInspector({ id, papers, refreshKey, close, open, attach, updated, sizing }: {
  id: string; papers: Paper[]; refreshKey: number; close: () => void; open: (id: string) => void;
  attach: (paper: Paper) => void; updated: () => void;
  sizing?: PaperDrawerSizing;
}) {
  const [paper, setPaper] = useState<PaperDetail | null>(null);
  const [tab, setTab] = useState('Details');
  const [error, setError] = useState('');
  const [passage, setPassage] = useState<Passage | null>(null);
  useEffect(() => {
    let current = true;
    api<PaperDetail>('/papers/' + id).then(item => { if (current) setPaper(item); })
      .catch(e => { if (current) setError(e.message); });
    return () => { current = false; };
  }, [id, refreshKey]);
  async function saveNotes(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    try {
      setError('');
      await send('/papers/' + id, { notes: form.get('notes'), tags: String(form.get('tags')).split(',').map(s => s.trim()).filter(Boolean) }, 'PATCH');
      updated();
    } catch (e) { setError((e as Error).message); }
  }
  async function resolve(reference: string, target: string) {
    try {
      setError('');
      await send('/references/' + reference, { target_id: target }, 'PATCH');
      updated();
    } catch (e) { setError((e as Error).message); }
  }
  async function addFinding(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!passage || !paper) return;
    const form = new FormData(e.currentTarget);
    try {
      setError('');
      await send(`/projects/${paper.project_id}/claims`, {
        passage_id: passage.id, kind: form.get('kind'), content: form.get('content'), quote: form.get('quote'),
      });
      setPassage(null); updated();
    } catch (e) { setError((e as Error).message); }
  }
  return <aside className="inspector">
    <div className="inspector-head">
      <span><BookOpen size={15} /> Paper details</span>
      <div className="inspector-actions">
        {sizing && <div className="segmented inspector-sizes" role="group" aria-label="Paper details width">
          {(Object.keys(PAPER_DRAWER_SIZES) as PaperDrawerSize[]).map(size => (
            <button type="button" key={size} className={sizing.size === size ? 'active' : ''}
              aria-pressed={sizing.size === size} onClick={() => sizing.setSize(size)}>
              {PAPER_DRAWER_SIZES[size]}
            </button>
          ))}
        </div>}
        <button className="square" type="button" aria-label="Close paper details" title="Close paper details"
          onClick={close}><X size={18} /></button>
      </div>
    </div>
    {paper && <div className="inspector-body">
      <div className="row wrap"><Status paper={paper} />{paper.seed && <span className="tag">Seed paper</span>}</div>
      <h3>{paper.title}</h3>
      <p className="muted">{paper.authors.join(', ') || 'Unknown authors'} {paper.year ? `· ${paper.year}` : ''}</p>
      <div className="row wrap">
        {paper.active_file && <a className="secondary" href={pdfUrl(paper.id)} target="_blank" rel="noreferrer"><FileText size={15} /> Open PDF <ArrowUpRight size={14} /></a>}
        {!paper.active_file && <button className="secondary" onClick={() => attach(paper)}>Attach PDF</button>}
      </div>
      <div className="inspector-tabs">{['Details', 'References', 'Evidence', 'Notes'].map(item =>
        <button key={item} className={item === tab ? 'active' : ''} onClick={() => { setTab(item); setError(''); }}>{item}</button>)}</div>
      {error && !passage && <p className="error" role="alert">{error}</p>}
      {tab === 'Details' && <>
        {paper.text_status === 'no_text' && <p className="muted">This PDF has no extractable text. It can still be opened locally.</p>}
        <h4>Key topics</h4>
        {paper.topics.length ? <>
          {!paper.topics.some(topic => topic.source === 'pdf') && <p className="muted small">
            {paper.abstract ? 'Based on the title and abstract.' : 'Based on the title only.'}
          </p>}
          <ul className="paper-topics">{paper.topics.map(topic => <li key={topic.label}>
            <details>
              <summary><span>{topic.label}</span><span className="muted small">
                {topic.source === 'pdf' ? `p. ${topic.page}` : topic.source === 'abstract' ? 'Abstract' : 'Title'}
              </span></summary>
              <blockquote>{topic.quote}</blockquote>
              {topic.page && <a className="small" href={pdfUrl(id, topic.file_id, topic.page)} target="_blank" rel="noreferrer">
                {topic.section} · p. {topic.page} <ArrowUpRight size={13} />
              </a>}
            </details>
          </li>)}</ul>
        </> : <p className="muted small">No clear topics were found in the available text.</p>}
        {paper.abstract && <><h4>Abstract</h4><p className="body-text">{paper.abstract}</p></>}
        <h4>Why it’s here</h4><p className="body-text">{paper.reason}</p>
        <dl><dt>Source</dt><dd>{paper.source}</dd><dt>Venue</dt><dd>{paper.venue || '—'}</dd>
          <dt>Citation depth</dt><dd>{paper.depth ?? '—'}</dd><dt>DOI</dt><dd>{paper.doi || '—'}</dd></dl>
        <div className="row wrap">{paper.tags.map(tag => <span className="tag" key={tag}>{tag}</span>)}</div>
        {paper.url && <p><a href={paper.url} target="_blank" rel="noreferrer">Publication page <ArrowUpRight size={13} /></a></p>}
        {paper.oa_url && <p><a href={paper.oa_url} target="_blank" rel="noreferrer">Open access PDF <ArrowUpRight size={13} /></a></p>}
        {paper.files.length > 0 && <><h4>Local versions</h4>{paper.files.map(file => <p className="small" key={file.id}>
          <a href={pdfUrl(id, file.id)} target="_blank" rel="noreferrer">{file.filename}</a> · {file.page_count} pp.
        </p>)}<button className="text-button" onClick={() => attach(paper)}>Attach another version</button></>}
      </>}
      {tab === 'References' && <>
        {!paper.references.length && <p className="muted">No bibliography entries were found in the active PDF.</p>}
        {paper.references.map(ref => <article className="reference" key={ref.id}>
          <span className="small muted">[{ref.ordinal}] · p. {ref.page}</span><p>{ref.raw}</p>
          {ref.target_id ? <><button className="text-button" onClick={() => open(ref.target_id!)}>{ref.target_title}<ArrowUpRight size={13} /></button>
            <span className="small muted">{ref.source}</span></>
            : <select aria-label={`Link reference ${ref.ordinal} to paper`} value="" onChange={e => { if (e.target.value) void resolve(ref.id, e.target.value); }}>
              <option value="">Link to a paper…</option>{papers.filter(p => p.id !== id).map(p => <option key={p.id} value={p.id}>{p.title}</option>)}
            </select>}
        </article>)}
      </>}
      {tab === 'Evidence' && <>
        {!paper.passages.length && <p className="muted">No page text available.</p>}
        {paper.passages.map(entry => <article className="reference" key={entry.id}>
          <a className="small" href={pdfUrl(id, entry.file_id, entry.page)} target="_blank" rel="noreferrer">{entry.section} · p. {entry.page}</a>
          <p className="excerpt">{entry.text}</p><button className="text-button" onClick={() => setPassage(entry)}>Add finding</button>
        </article>)}
      </>}
      {tab === 'Notes' && <form className="dialog-form" onSubmit={saveNotes}>
        <label>Notes<textarea name="notes" defaultValue={paper.notes} rows={6} maxLength={12000} /></label>
        <label>Topic tags<input name="tags" defaultValue={paper.tags.join(', ')} placeholder="Separate tags with commas" /></label>
        <button className="secondary">Save notes and tags</button>
      </form>}
    </div>}
    {!paper && <p className="inset muted">{error || 'Loading paper…'}</p>}
    {passage && <Dialog title="Add finding" close={() => { setPassage(null); setError(''); }}>
      <form className="dialog-form" onSubmit={addFinding}>
        <label>Type<select name="kind">{KINDS.map(kind => <option key={kind}>{kind}</option>)}</select></label>
        <label>Interpretation<textarea name="content" required maxLength={1800} rows={3} /></label>
        <label>Exact source quote<textarea name="quote" required maxLength={3000} defaultValue={passage.text.slice(0, 3000)} rows={5} /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary">Save finding</button>
      </form>
    </Dialog>}
  </aside>;
}
