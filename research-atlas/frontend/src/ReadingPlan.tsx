import { useEffect, useState } from 'react';
import { ArrowUpRight, BookOpen, FileSearch, Route } from 'lucide-react';
import { api, pdfUrl } from './api';
import type { ReadingEntry, ReadingPlanData } from './api';
import { Status } from './Inspector';

function PaperStep({ entry, number, titles, open }: {
  entry: ReadingEntry; number?: number; titles: Map<string, string>; open: (paperId: string) => void;
}) {
  const { paper, role, matched_terms, cited_by_next, source } = entry;
  return <li className="reading-step">
    {number !== undefined && <span aria-hidden="true" className="reading-number">{number}</span>}
    <div className="reading-content">
      <div className="row wrap">
        {role === 'foundation' && <span className="tag">Foundation</span>}
        <Status paper={paper} />
      </div>
      <h3>{number !== undefined && <span className="sr-only">{number}. </span>}
        <button className="table-title" onClick={() => open(paper.id)}>{paper.title}</button></h3>
      {(paper.authors.length > 0 || paper.year) && <p className="muted small">
        {[paper.authors.join(', '), paper.year].filter(Boolean).join(' · ')}
      </p>}
      {cited_by_next.length > 0 && <p className="reading-reason"><strong>Cited by later papers</strong> {cited_by_next
        .map(id => titles.get(id)).filter(Boolean).join(' · ')}</p>}
      {matched_terms.length > 0 && <p className="reading-reason"><strong>Question match</strong> {matched_terms.join(', ')}</p>}
      {source && <details className="reading-evidence">
        <summary>Relevant passage · p. {source.page}</summary>
        <blockquote>{source.quote}</blockquote>
        <a href={pdfUrl(paper.id, source.file_id, source.page)} target="_blank" rel="noreferrer">
          {source.section} · Open page <ArrowUpRight size={13} />
        </a>
      </details>}
    </div>
    <div className="reading-action">
      {paper.active_file || paper.oa_url
        ? <a className="secondary" target="_blank" rel="noreferrer" href={paper.active_file
          ? pdfUrl(paper.id, paper.active_file) : paper.oa_url!}>
          {paper.active_file ? 'Open PDF' : 'Open access PDF'} <ArrowUpRight size={14} />
        </a>
        : <button className="secondary" onClick={() => open(paper.id)}>Paper details</button>}
    </div>
  </li>;
}

export function ReadingPlan({ project, refreshKey, open }: {
  project: string; refreshKey: number; open: (paperId: string) => void;
}) {
  const [plan, setPlan] = useState<ReadingPlanData | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const request = new AbortController();
    api<ReadingPlanData>(`/projects/${project}/reading-order`, { signal: request.signal })
      .then(data => { setPlan(data); setError(''); })
      .catch(e => { if (!request.signal.aborted) setError(e.message); });
    return () => request.abort();
  }, [project, refreshKey]);

  const titles = new Map(plan?.entries.map(item => [item.paper.id, item.paper.title]));
  const core = plan?.entries.filter(item => item.role === 'core' || item.role === 'foundation') ?? [];
  const additional = plan?.entries.filter(item => item.role === 'additional') ?? [];
  const missing = plan?.entries.filter(item => item.role === 'find_text') ?? [];
  return <section className="panel">
    <div className="panel-head"><h2>Reading order</h2><Route size={18} aria-hidden="true" /></div>
    {error && <p className="inset error" role="alert">{error}</p>}
    {!error && !plan && <p className="inset muted" role="status">Building the reading order…</p>}
    {plan && <>
      {!plan.entries.length ? <div className="empty inline"><BookOpen size={25} /><p>Add papers to get a suggested reading order.</p></div> : null}
      {core.length > 0 && <section className="reading-section">
        <h3>Start here</h3>
        <p className="muted small">{plan.has_question_matches
          ? 'Question matches guide the order. Cited foundations appear before the papers that cite them.'
          : 'There were no direct matches in the available text. This order uses the citation links and seed papers.'}</p>
        <ol className="reading-list">{core.map((entry, index) =>
          <PaperStep key={entry.paper.id} entry={entry} number={index + 1} titles={titles} open={open} />)}</ol>
      </section>}
      {additional.length > 0 && <details className="reading-section reading-more">
        <summary>Further reading <span className="muted small">{additional.length} {additional.length === 1 ? 'paper' : 'papers'}</span></summary>
        <ol className="reading-list" start={core.length + 1}>{additional.map((entry, index) =>
          <PaperStep key={entry.paper.id} entry={entry} number={core.length + index + 1} titles={titles} open={open} />)}</ol>
      </details>}
      {missing.length > 0 && <details className="reading-section reading-more" open={!core.length}>
        <summary><FileSearch size={16} /> Full text needed <span className="muted small">{missing.length} {missing.length === 1 ? 'paper' : 'papers'}</span></summary>
        <ul className="reading-list">{missing.map(entry =>
          <PaperStep key={entry.paper.id} entry={entry} titles={titles} open={open} />)}</ul>
      </details>}
    </>}
  </section>;
}
