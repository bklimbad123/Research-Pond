import { useEffect, useId, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { FileUp, Play, X } from 'lucide-react';
import { api, send } from './api';
import type { Paper, Project, Run } from './api';

export function DialogFrame({ label, labelledBy, className, modal = true, close, children }: {
  label?: string; labelledBy?: string; className?: string; modal?: boolean; close: () => void; children: ReactNode;
}) {
  const element = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = element.current;
    if (modal) dialog?.showModal();
    else dialog?.show();
    return () => { if (dialog?.open) dialog.close(); };
  }, [modal]);
  return <dialog ref={element} className={className} aria-label={label} aria-labelledby={labelledBy}
    onCancel={e => { e.preventDefault(); close(); }}>{children}</dialog>;
}

export function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const titleId = useId();
  return <DialogFrame labelledBy={titleId} close={close}>
    <div className="dialog-heading"><h2 id={titleId}>{title}</h2><button className="square" aria-label="Close" onClick={close}><X size={19} /></button></div>
    {children}
  </DialogFrame>;
}

export function ProjectForm({ project, done }: { project?: Project; done: (project: Project) => void }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setBusy(true);
    const form = new FormData(event.currentTarget);
    try {
      done(await send<Project>(project ? '/projects/' + project.id : '/projects',
        { name: form.get('name'), question: form.get('question') }, project ? 'PATCH' : 'POST'));
    } catch (e) { setError(String((e as Error).message)); }
    finally { setBusy(false); }
  }
  return <form className="dialog-form" onSubmit={submit}>
    <label>Project name<input name="name" required maxLength={120} defaultValue={project?.name} placeholder="e.g. SQL Query Equivalence" autoFocus /></label>
    <label>Research question<textarea name="question" required maxLength={1200} defaultValue={project?.question}
      placeholder="What are you trying to find out?" rows={4} /></label>
    {error && <p className="error" role="alert">{error}</p>}
    <button className="primary" disabled={busy}>{busy ? 'Saving…' : project ? 'Save changes' : 'Create project'}</button>
  </form>;
}

export function UploadForm({ project, paper, done, changed }: { project: string; paper?: Paper; done: (message: string) => void; changed: () => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [count, setCount] = useState(0);
  const [mode, setMode] = useState('pdf');
  async function addDoi(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setErrors([]);
    const form = new FormData(event.currentTarget);
    try {
      const result = await send<Paper>(`/projects/${project}/papers/doi`, { doi: form.get('doi') });
      done(`Added ${result.title}`);
    } catch (e) { setErrors([(e as Error).message]); }
    finally { setBusy(false); }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setErrors([]); setBusy(true);
    let imported = 0, duplicates = 0;
    const failures: File[] = [];
    const messages: string[] = [];
    for (const file of files) {
      setCount(imported + duplicates + failures.length + 1);
      const form = new FormData(); form.set('file', file);
      if (paper) form.set('paper_id', paper.id);
      try {
        const result = await api<{ duplicate: boolean }>(`/projects/${project}/papers`, { method: 'POST', body: form });
        if (result.duplicate) duplicates++; else imported++;
      } catch (e) { failures.push(file); messages.push(`${file.name}: ${(e as Error).message}`); }
    }
    setBusy(false); setErrors(messages); setFiles(failures);
    if (imported || duplicates) changed();
    if (!failures.length) done(`${imported} imported${duplicates ? ` · ${duplicates} already in library` : ''}`);
  }
  return <>
    {!paper && <div className="upload-mode"><div className="segmented">
      <button disabled={busy} className={mode === 'pdf' ? 'active' : ''} onClick={() => { setMode('pdf'); setErrors([]); }}>Local PDFs</button>
      <button disabled={busy} className={mode === 'doi' ? 'active' : ''} onClick={() => { setMode('doi'); setErrors([]); }}>DOI</button>
    </div></div>}
    {mode === 'doi' ? <form className="dialog-form" onSubmit={addDoi}>
      <label>DOI or DOI link<input name="doi" placeholder="10.1145/…" required maxLength={350} autoFocus /></label>
      <p className="muted small">Looks up this identifier in Crossref or OpenAlex. You can attach a PDF afterward.</p>
      {errors.map(error => <p className="error" key={error} role="alert">{error}</p>)}
      <button className="primary" disabled={busy}>{busy ? 'Looking up…' : 'Look up & add paper'}</button>
    </form> : <form className="dialog-form" onSubmit={submit}>
    {paper && <p className="muted">Attach a local version of <strong>{paper.title}</strong>.</p>}
    <label className="file-zone"><FileUp size={26} /><strong>Choose PDF {paper ? 'file' : 'files'}</strong>
      <span>Up to 40 MB per file</span>
      <input aria-label="Choose PDFs" type="file" multiple={!paper} accept=".pdf,application/pdf" disabled={busy}
        onChange={e => { setFiles(Array.from(e.target.files ?? [])); setErrors([]); }} />
    </label>
    {files.length > 0 && <ul className="file-list">{files.map((file, i) => <li key={file.name + i}>{file.name}</li>)}</ul>}
    {errors.map(error => <p className="error" key={error} role="alert">{error}</p>)}
    <button className="primary" disabled={!files.length || busy}>{busy ? `Importing ${count} of ${files.length}…` : 'Import PDFs'}</button>
  </form>}</>;
}

export function RunForm({ project, model, done }: { project: Project; model: string | null; done: (run: Run) => void }) {
  const [online, setOnline] = useState(false);
  const [discover, setDiscover] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const form = new FormData(event.currentTarget);
    try {
      done(await send<Run>(`/projects/${project.id}/research`, {
        depth: Number(form.get('depth')), max_papers: Number(form.get('max_papers')),
        references: form.has('references'), citing: form.has('citing'),
        online, discover: online && discover, query: form.get('query') ?? '', extract: form.get('extract'),
      }));
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <form className="dialog-form" onSubmit={submit}>
    <div className="form-grid">
      <label>Citation depth<input type="number" name="depth" min={0} max={4} defaultValue={1} required /></label>
      <label>Paper limit<input type="number" name="max_papers" min={1} max={500} defaultValue={50} required /></label>
    </div>
    <label className="check"><input type="checkbox" name="references" defaultChecked /> Follow references</label>
    <label className="check"><input type="checkbox" name="citing" /> Follow citing papers</label>
    <label className="check"><input type="checkbox" checked={online} onChange={e => setOnline(e.target.checked)} /> Enable Crossref and OpenAlex lookups</label>
    {online && <>
      <p className="muted small">Lookups send titles, citation strings, or DOIs to metadata providers. PDFs stay on this device.</p>
      <label className="check"><input type="checkbox" checked={discover} onChange={e => setDiscover(e.target.checked)} /> Search for independent literature</label>
      {discover && <label>Search terms<input name="query" maxLength={500} placeholder={project.question} /></label>}
    </>}
    <label>Evidence extraction<select name="extract" defaultValue="extractive">
      <option value="extractive">Extract candidate passages</option><option value="none">Skip extraction</option>
      {model && <option value="ollama">Local Ollama · {model}</option>}
    </select></label>
    {error && <p className="error" role="alert">{error}</p>}
    <button className="primary" disabled={busy}><Play size={15} /> {busy ? 'Starting…' : 'Start research run'}</button>
  </form>;
}
