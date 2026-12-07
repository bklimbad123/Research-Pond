export interface Project { id: string; name: string; question: string; paper_count?: number }
export interface Paper {
  id: string; project_id: string; title: string; authors: string[]; year: number | null; venue: string | null;
  doi: string | null; url: string | null; oa_url: string | null; abstract: string | null;
  availability: 'full_text' | 'abstract_only' | 'metadata_only'; text_status: string | null;
  active_file: string | null; seed: boolean; source: string; reason: string; depth: number | null;
  relevance: number; citations: number; notes: string; tags: string[];
}
export interface Reference {
  id: string; ordinal: number; page: number; raw: string; target_id: string | null; target_title: string | null;
  source: string | null; confidence: number | null;
}
export interface Passage { id: string; file_id: string; page: number; section: string; text: string }
export interface PaperDetail extends Paper {
  files: { id: string; filename: string; page_count: number }[];
  references: Reference[]; passages: Passage[];
  topics: PaperTopic[];
}
export interface PaperTopic {
  label: string; source: 'title' | 'abstract' | 'pdf'; quote: string;
  file_id: string | null; page: number | null; section: string | null;
}
export interface ReadingEntry {
  paper: Pick<Paper, 'id' | 'title' | 'year' | 'authors' | 'availability' | 'active_file' | 'oa_url'>;
  role: 'foundation' | 'core' | 'additional' | 'find_text';
  matched_terms: string[];
  cited_by_next: string[];
  source: { file_id: string; page: number; section: string; quote: string } | null;
}
export interface ReadingPlanData { entries: ReadingEntry[]; has_question_matches: boolean }
export interface Edge {
  id: string; source: string; target: string;
  provenance: { origin: string; reference_id: string | null; confidence: number | null; evidence: string | null }[];
}
export interface GraphData { nodes: Paper[]; edges: Edge[] }
export interface Claim {
  id: string; kind: string; content: string; quote: string; method: string; version: string;
  title: string; paper_id: string; page: number; section: string; file_id: string;
  review: 'auto' | 'kept' | 'hidden'; selection_note: string;
}
export interface ClaimLink { source_id: string; target_id: string; kind: string }
export interface ClaimData { claims: Claim[]; links: ClaimLink[]; shortlist: string[] }
export interface Run {
  id: string; status: string; error: string | null; created_at: string;
  progress: { visited?: number; added?: number; resolved?: number; analyzed?: number; requests?: number; warnings?: string[] };
}
export interface Answer {
  answer: string; mode: string; highlight_nodes: string[];
  evidence: { id: string; paper_id: string; title: string; page: number | null; section: string; text: string;
    file_id: string | null; scope: string }[];
}

export const KINDS = ['Claim', 'Method', 'Algorithm', 'Proof', 'Assumption', 'Limitation', 'Counterexample', 'Dataset',
  'System', 'Benchmark', 'Result', 'Open question'];
export const AVAILABILITY = { full_text: 'Full text', abstract_only: 'Abstract only', metadata_only: 'Metadata only' };

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch('/api' + path, init);
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new Error(typeof data?.detail === 'string' ? data.detail
      : data?.detail?.[0]?.msg ?? `Request failed (${res.status}).`);
  }
  return res.json();
}

export function send<T>(path: string, body?: unknown, method = 'POST') {
  return api<T>(path, { method, ...(body !== undefined ? {
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  } : {}) });
}

export const pdfUrl = (paper: string, version?: string | null, page?: number | null) =>
  `/api/papers/${paper}/file${version ? '?version=' + version : ''}${page ? '#page=' + page : ''}`;
