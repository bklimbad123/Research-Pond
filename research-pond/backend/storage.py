import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, question TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS papers (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
    title TEXT NOT NULL, authors TEXT NOT NULL DEFAULT '[]', year INTEGER,
    doi TEXT, openalex TEXT, url TEXT, venue TEXT, abstract TEXT, oa_url TEXT,
    citations INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL, reason TEXT NOT NULL,
    seed INTEGER NOT NULL DEFAULT 0, depth INTEGER, active_file TEXT, text_status TEXT,
    notes TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]',
    UNIQUE(project_id, doi), UNIQUE(project_id, openalex)
);
CREATE TABLE IF NOT EXISTS paper_files (
    id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers(id),
    sha256 TEXT NOT NULL, filename TEXT NOT NULL, page_count INTEGER NOT NULL,
    UNIQUE(paper_id, sha256)
);
CREATE INDEX IF NOT EXISTS files_hash ON paper_files(sha256);
CREATE TABLE IF NOT EXISTS passages (
    id TEXT PRIMARY KEY, file_id TEXT NOT NULL REFERENCES paper_files(id),
    page INTEGER NOT NULL, section TEXT NOT NULL, text TEXT NOT NULL, bbox TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS passage_search USING fts5(
    passage_id UNINDEXED, project_id UNINDEXED, text, tokenize='unicode61'
);
CREATE TABLE IF NOT EXISTS reference_entries (
    id TEXT PRIMARY KEY, paper_id TEXT NOT NULL REFERENCES papers(id),
    file_id TEXT NOT NULL REFERENCES paper_files(id), ordinal INTEGER NOT NULL,
    page INTEGER NOT NULL, raw TEXT NOT NULL, doi TEXT, target_id TEXT REFERENCES papers(id),
    confidence REAL, source TEXT, UNIQUE(file_id, ordinal)
);
CREATE TABLE IF NOT EXISTS citations (
    source_id TEXT NOT NULL REFERENCES papers(id), target_id TEXT NOT NULL REFERENCES papers(id),
    origin TEXT NOT NULL, PRIMARY KEY(source_id,target_id,origin), CHECK(source_id <> target_id)
);
CREATE TABLE IF NOT EXISTS claims (
    id TEXT PRIMARY KEY, passage_id TEXT NOT NULL REFERENCES passages(id),
    kind TEXT NOT NULL, content TEXT NOT NULL, quote TEXT NOT NULL, quote_start INTEGER NOT NULL,
    method TEXT NOT NULL, version TEXT NOT NULL, run_id TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(passage_id,kind,content,method,version)
);
CREATE TABLE IF NOT EXISTS analysis_done (
    file_id TEXT NOT NULL REFERENCES paper_files(id), method TEXT NOT NULL, version TEXT NOT NULL,
    PRIMARY KEY(file_id,method,version)
);
CREATE TABLE IF NOT EXISTS claim_links (
    source_id TEXT NOT NULL REFERENCES claims(id), target_id TEXT NOT NULL REFERENCES claims(id),
    kind TEXT NOT NULL, PRIMARY KEY(source_id,target_id,kind), CHECK(source_id <> target_id)
);
CREATE TABLE IF NOT EXISTS claim_review (
    claim_id TEXT PRIMARY KEY REFERENCES claims(id),
    state TEXT NOT NULL CHECK(state IN ('kept', 'hidden'))
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
    status TEXT NOT NULL, options TEXT NOT NULL, progress TEXT NOT NULL DEFAULT '{}',
    error TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_run ON runs(project_id) WHERE status IN ('queued','running');
CREATE INDEX IF NOT EXISTS papers_project ON papers(project_id);
CREATE INDEX IF NOT EXISTS passages_file ON passages(file_id);
CREATE INDEX IF NOT EXISTS claim_passage ON claims(passage_id);
CREATE INDEX IF NOT EXISTS refs_paper ON reference_entries(paper_id);
CREATE TABLE IF NOT EXISTS metadata_cache (
    key TEXT PRIMARY KEY, response TEXT NOT NULL, cached_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def uid():
    return uuid4().hex


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def record(row, fields=()):
    result = dict(row)
    for field in fields:
        result[field] = json.loads(result[field])
    return result


def data_root():
    root = Path(os.environ.get("ATLAS_DATA_DIR", "~/.research-atlas")).expanduser().resolve()
    if root == ROOT or ROOT in root.parents:
        raise RuntimeError("ATLAS_DATA_DIR must be outside the application directory")
    return root


class Store:
    def __init__(self, root):
        self.root = root.resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.files = self.root / "papers"
        self.files.mkdir(mode=0o700, exist_ok=True)
        if self.files.resolve() != self.files:
            raise RuntimeError("The papers directory must be inside the data directory")
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("""
                UPDATE runs SET status='interrupted', finished_at=CURRENT_TIMESTAMP,
                error='The app stopped during this run. Retry to continue with saved work.'
                WHERE status IN ('queued','running')
            """)

    @contextmanager
    def connect(self, write=False):
        conn = sqlite3.connect(self.root / "atlas.sqlite3", timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            if write:
                conn.execute("BEGIN IMMEDIATE")
            with conn:
                yield conn
        finally:
            conn.close()

    def file_path(self, sha):
        path = self.files / f"{sha}.pdf"
        if (len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha)
                or path.is_symlink()):
            raise ValueError("Invalid stored file")
        return path
