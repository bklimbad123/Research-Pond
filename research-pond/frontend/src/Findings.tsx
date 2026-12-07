import { useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowUpRight, Bookmark, EyeOff, FileSearch, Link2, RotateCcw } from 'lucide-react';
import { pdfUrl, send } from './api';
import type { Claim, ClaimData } from './api';
import { Graph } from './Graph';
import type { MapNode } from './Graph';

const GROUPS = [
  { label: 'Results and counterexamples', kinds: ['Claim', 'Result', 'Counterexample'] },
  { label: 'Methods and proofs', kinds: ['Method', 'Algorithm', 'Proof', 'System', 'Dataset', 'Benchmark'] },
  { label: 'Assumptions and limits', kinds: ['Assumption', 'Limitation'] },
  { label: 'Open questions', kinds: ['Open question'] },
];

function FindingCard({ claim, all, project, pending, review, updated }: {
  claim: Claim; all: ClaimData; project: string; pending: boolean;
  review: (claim: Claim, state: Claim['review']) => void; updated: () => void;
}) {
  const [link, setLink] = useState(false);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const isSaved = claim.review === 'kept' || (claim.method === 'Manual' && claim.review !== 'hidden');
  const links = all.links.filter(l => l.source_id === claim.id || l.target_id === claim.id);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setSaving(true);
    const form = new FormData(event.currentTarget);
    try {
      await send(`/projects/${project}/claim-links`, {
        source_id: claim.id, target_id: form.get('target'), kind: form.get('kind'),
      });
      setLink(false); updated();
    } catch (e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  return <article className={`finding-entry${isSaved ? ' kept' : ''}`}>
    <div className="finding-top">
      <div className="row wrap">
        <span className="tag">{claim.kind}</span>
        {isSaved && <span className="finding-kept"><Bookmark size={13} /> Kept</span>}
      </div>
      <div className="finding-actions">
        {claim.review === 'hidden'
          ? <button type="button" className="quiet" disabled={pending} onClick={() => review(claim, 'auto')}>
            <RotateCcw size={14} /> Restore
          </button>
          : <>
            {claim.method !== 'Manual' && <button type="button" className="quiet" disabled={pending}
              onClick={() => review(claim, isSaved ? 'auto' : 'kept')}>
              <Bookmark size={14} fill={isSaved ? 'currentColor' : 'none'} /> {isSaved ? 'Unkeep' : 'Keep'}
            </button>}
            <button type="button" className="quiet" disabled={pending} onClick={() => review(claim, 'hidden')}>
              <EyeOff size={14} /> Hide
            </button>
          </>}
      </div>
    </div>
    <h3>{claim.content}</h3>
    <div className="finding-source">
      <a href={pdfUrl(claim.paper_id, claim.file_id, claim.page)} target="_blank" rel="noreferrer">
        {claim.title} · p. {claim.page} <ArrowUpRight size={14} />
      </a>
      <span className="muted small">{claim.section}</span>
    </div>
    <details>
      <summary>Source evidence</summary>
      <blockquote>{claim.quote}</blockquote>
      <p className="muted small">{claim.method} · {claim.selection_note}</p>
      {links.map(l => {
        const outbound = l.source_id === claim.id;
        const other = all.claims.find(c => c.id === (outbound ? l.target_id : l.source_id));
        return <p className="finding-relationship" key={l.source_id + l.target_id + l.kind}>
          <Link2 size={13} /> {outbound ? l.kind : l.kind + ' (incoming)'} · {other?.content}
        </p>;
      })}
      {all.claims.some(c => c.id !== claim.id && c.review !== 'hidden') && <>
        <button type="button" className="text-button finding-link" onClick={() => setLink(value => !value)}>
          <Link2 size={14} /> {link ? 'Cancel link' : 'Link finding'}
        </button>
        {link && <form className="form-grid finding-link-form" onSubmit={save}>
          <label>Relationship<select name="kind">{['Supports', 'Contradicts', 'Extends', 'Depends on']
            .map(kind => <option key={kind}>{kind}</option>)}</select></label>
          <label>Target finding<select name="target" required defaultValue=""><option value="" disabled>Select a finding</option>
            {all.claims.filter(c => c.id !== claim.id && c.review !== 'hidden').map(c =>
              <option key={c.id} value={c.id}>{c.content.slice(0, 105)}</option>)}</select></label>
          {error && <p className="error" role="alert">{error}</p>}
          <div><button className="primary" disabled={saving}>Save relationship</button></div>
        </form>}
      </>}
    </details>
  </article>;
}

export function Findings({ data, project, updated }: { data: ClaimData; project: string; updated: () => void }) {
  const [view, setView] = useState<'shortlist' | 'review'>('shortlist');
  const [hidden, setHidden] = useState(false);
  const [mode, setMode] = useState<'list' | 'map'>('list');
  const [active, setActive] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState('');
  const byId = useMemo(() => new Map(data.claims.map(c => [c.id, c])), [data.claims]);
  const selectedIds = useMemo(() => new Set(data.shortlist), [data.shortlist]);
  const shortlist = useMemo(() => data.shortlist.flatMap(id => {
    const claim = byId.get(id);
    return claim ? [claim] : [];
  }), [data.shortlist, byId]);
  const candidates = data.claims.filter(c => hidden ? c.review === 'hidden' : c.review !== 'hidden' && !selectedIds.has(c.id));
  const map = useMemo(() => {
    const nodes = shortlist.slice(0, 120).map<MapNode>(c => ({
      id: c.id, title: c.content, tone: c.kind === 'Limitation' ? 'metadata' : 'paper',
    }));
    const nodeIds = new Set(nodes.map(n => n.id));
    const edges = data.links.filter(l => nodeIds.has(l.source_id) && nodeIds.has(l.target_id))
      .map(l => ({ id: l.source_id + l.target_id + l.kind, source: l.source_id, target: l.target_id }));
    return { nodes, edges };
  }, [shortlist, data.links]);
  const selected = active && selectedIds.has(active) ? byId.get(active) : undefined;

  async function review(claim: Claim, state: Claim['review']) {
    setPending(claim.id); setError('');
    try {
      await send(`/projects/${project}/claims/${claim.id}`, { state }, 'PATCH');
      updated();
    } catch (e) { setError((e as Error).message); }
    finally { setPending(null); }
  }

  const card = (claim: Claim) => <FindingCard key={claim.id} claim={claim} all={data}
    project={project} pending={pending === claim.id} review={review} updated={updated} />;

  return <section className="panel">
    <div className="panel-head finding-head"><h2>Findings</h2>
      <div className="segmented" role="group" aria-label="Findings view">
        <button aria-pressed={view === 'shortlist'} className={view === 'shortlist' ? 'active' : ''}
          onClick={() => setView('shortlist')}>Key findings</button>
        <button aria-pressed={view === 'review'} className={view === 'review' ? 'active' : ''}
          onClick={() => setView('review')}>Review candidates</button>
      </div>
    </div>
    {error && <p className="inset error" role="alert">{error}</p>}
    {view === 'shortlist' ? <>
      <div className="finding-bar">
        <p className="muted small">{shortlist.length} {shortlist.length === 1 ? 'finding' : 'findings'}</p>
        {shortlist.length > 0 && <div className="segmented" role="group" aria-label="Key findings layout">
          <button aria-pressed={mode === 'list'} className={mode === 'list' ? 'active' : ''} onClick={() => setMode('list')}>List</button>
          <button aria-pressed={mode === 'map'} className={mode === 'map' ? 'active' : ''} onClick={() => setMode('map')}>Map</button>
        </div>}
      </div>
      {!shortlist.length && <div className="empty inline">
        <FileSearch size={26} />
        <h3>No key findings yet</h3>
        <p>{data.claims.length
          ? 'Review the source passages and keep findings that answer your question.'
          : 'Run research or save a finding from a paper’s Evidence tab.'}</p>
      </div>}
      {mode === 'map' && shortlist.length > 0 && <>
        <div className="canvas compact"><Graph {...map} active={active} onSelect={setActive} layout="grid" /></div>
        {selected && <div className="finding-feed">{card(selected)}</div>}
      </>}
      {mode === 'list' && <div className="finding-feed">{GROUPS.map(group => {
        const items = shortlist.filter(c => group.kinds.includes(c.kind));
        return items.length ? <section className="finding-group" key={group.label}>
          <h3>{group.label}</h3>
          {items.map(card)}
        </section> : null;
      })}</div>}
    </> : <>
      <div className="finding-bar"><label className="row check small"><input type="checkbox" checked={hidden}
        onChange={e => setHidden(e.target.checked)} /> Show hidden findings</label>
        <span className="muted small">{candidates.length} {hidden ? 'hidden' : 'to review'}</span>
      </div>
      {candidates.length ? <div className="finding-feed finding-review">{candidates.map(card)}</div>
        : <div className="empty inline"><p>{hidden ? 'No hidden findings.' : 'No candidates to review.'}</p></div>}
    </>}
  </section>;
}
