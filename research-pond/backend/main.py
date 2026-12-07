import csv
import io
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit

import anyio
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from .demo import load_demo
from .evidence import KINDS, LINKS, add_claim, answer, get_claims, model_name, relevance, search
from .findings import curate_claims
from .reading import paper_topics, reading_plan
from .library import MAX_PDF_BYTES, DOI_RE, doi_from, graph, import_pdf, paper_record, project_papers, resolve_local
from .providers import Metadata
from .research import PIPELINE, run_record, run_research, save_work
from .storage import ROOT, Store, data_root, encode, uid

DIST = ROOT / "frontend" / "dist"


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class ProjectInput(Body):
    name: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=1200)


class IdentifierInput(Body):
    doi: str = Field(min_length=5, max_length=350)


class PaperInput(Body):
    notes: str = Field(default="", max_length=12000)
    tags: list[str] = Field(default_factory=list, max_length=24)


class RunInput(Body):
    depth: int = Field(default=1, ge=0, le=4)
    max_papers: int = Field(default=50, ge=1, le=500)
    references: bool = True
    citing: bool = False
    online: bool = False
    discover: bool = False
    query: str = Field(default="", max_length=500)
    extract: Literal["none", "extractive", "ollama"] = "extractive"

    @model_validator(mode="after")
    def external_access(self):
        if self.discover and not self.online:
            raise ValueError("Enable online metadata for literature search.")
        if self.extract == "ollama" and not model_name():
            raise ValueError("Set ATLAS_OLLAMA_MODEL to enable Ollama extraction.")
        return self


class AnswerInput(Body):
    query: str = Field(min_length=1, max_length=1200)
    synthesize: bool = False


class ReferenceInput(Body):
    target_id: str


class ClaimInput(Body):
    passage_id: str
    kind: str
    content: str = Field(min_length=1, max_length=1800)
    quote: str = Field(min_length=1, max_length=3000)


class ClaimLinkInput(Body):
    source_id: str
    target_id: str
    kind: str


class ClaimReviewInput(Body):
    state: Literal["auto", "kept", "hidden"]


def required(row, message="Record not found."):
    if row is None:
        raise HTTPException(404, message)
    return row


def project_row(db, project):
    return required(db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone(),
                    "Project not found.")


def paper_row(db, paper):
    return required(db.execute("SELECT * FROM papers WHERE id=?", (paper,)).fetchone(),
                    "Paper not found.")


def create_app(root=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(root or data_root())
        yield

    app = FastAPI(
        title="Research Pond", lifespan=lifespan, version="0.1.0", docs_url=None, redoc_url=None,
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
        max_body_size=MAX_PDF_BYTES + 65536, form_limits={"max_files": 1, "max_fields": 2},
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"] if root else
                       ["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_browser(request, call_next):
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
            try:
                parsed = urlsplit(origin)
                local = parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost")
            except ValueError:
                local = False
            if not local:
                return JSONResponse({"detail": "Only the local Research Pond interface can change data."}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def store():
        return app.state.store

    @app.get("/api/health")
    def health():
        with store().connect() as db:
            db.execute("SELECT 1")
        return {"status": "ok", "model": model_name() or None}

    @app.get("/api/projects")
    def projects():
        with store().connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT p.*, (SELECT COUNT(*) FROM papers WHERE project_id=p.id) AS paper_count
                FROM projects p ORDER BY created_at DESC,rowid DESC
            """)]

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectInput):
        project = uid()
        with store().connect(write=True) as db:
            db.execute("INSERT INTO projects(id,name,question) VALUES(?,?,?)",
                       (project, body.name, body.question))
            return dict(project_row(db, project))

    @app.post("/api/demo", status_code=201)
    def demo():
        return {"id": load_demo(store())}

    @app.get("/api/projects/{project}")
    def get_project(project: str):
        with store().connect() as db:
            return dict(project_row(db, project))

    @app.patch("/api/projects/{project}")
    def update_project(project: str, body: ProjectInput):
        with store().connect(write=True) as db:
            project_row(db, project)
            db.execute("UPDATE projects SET name=?,question=? WHERE id=?", (body.name, body.question, project))
            return dict(project_row(db, project))

    @app.get("/api/projects/{project}/papers")
    def papers(project: str):
        with store().connect() as db:
            project_row(db, project)
            return project_papers(db, project)

    @app.post("/api/projects/{project}/papers", status_code=201)
    async def upload(project: str, file: UploadFile = File(), paper_id: str | None = Form(default=None)):
        with store().connect() as db:
            project_row(db, project)
        data = await file.read(MAX_PDF_BYTES + 1)
        try:
            paper, duplicate = await anyio.to_thread.run_sync(
                import_pdf, store(), project, data, file.filename, paper_id, paper_id is None,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            await file.close()
        return {"paper": paper, "duplicate": duplicate}

    @app.post("/api/projects/{project}/papers/doi", status_code=201)
    def import_doi(project: str, body: IdentifierInput):
        value = body.doi.lower()
        for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
            if value.startswith(prefix):
                value = value[len(prefix):].strip()
                break
        doi = doi_from(value)
        if not DOI_RE.fullmatch(value) or not doi:
            raise HTTPException(422, "Enter a DOI or a doi.org link.")
        with store().connect() as db:
            project_row(db, project)
            existing = db.execute("SELECT id FROM papers WHERE project_id=? AND doi=?", (project, doi)).fetchone()
        if existing:
            paper_id = existing["id"]
        else:
            with Metadata(store()) as provider:
                result = provider.resolve({"doi": doi})
                if not result:
                    message = "No matching DOI record found."
                    if provider.warnings:
                        message += " " + " ".join(sorted(provider.warnings))
                    raise HTTPException(502 if provider.warnings else 404, message)
            with store().connect(write=True) as db:
                paper_id, _ = save_work(db, project, result[0], "Added by DOI", 0, 500)
        if not paper_id:
            raise HTTPException(409, "The project already contains 500 papers.")
        with store().connect(write=True) as db:
            db.execute("UPDATE papers SET seed=1,depth=0 WHERE id=?", (paper_id,))
            resolve_local(db, project)
            return paper_record(paper_row(db, paper_id))

    @app.get("/api/papers/{paper}")
    def paper_detail(paper: str):
        with store().connect() as db:
            item = paper_record(paper_row(db, paper))
            item["files"] = [dict(row) for row in db.execute("""
                SELECT id,filename,page_count FROM paper_files WHERE paper_id=? ORDER BY rowid DESC
            """, (paper,))]
            item["references"] = [dict(row) for row in db.execute("""
                SELECT r.*,p.title AS target_title FROM reference_entries r LEFT JOIN papers p ON p.id=r.target_id
                WHERE r.file_id=? ORDER BY r.ordinal
            """, (item["active_file"],))]
            item["passages"] = [dict(row) for row in db.execute("""
                SELECT id,file_id,page,section,text FROM passages WHERE file_id=?
                ORDER BY page,rowid LIMIT 200
            """, (item["active_file"],))]
            item["topics"] = paper_topics(db, item)
            return item

    @app.patch("/api/papers/{paper}")
    def edit_paper(paper: str, body: PaperInput):
        with store().connect(write=True) as db:
            paper_row(db, paper)
            tags = list(dict.fromkeys(tag.strip()[:60] for tag in body.tags if tag.strip()))
            db.execute("UPDATE papers SET notes=?,tags=? WHERE id=?", (body.notes, encode(tags), paper))
            return paper_record(paper_row(db, paper))

    @app.get("/api/papers/{paper}/file")
    def pdf(paper: str, version: str | None = None):
        with store().connect() as db:
            item = paper_row(db, paper)
            file = required(db.execute("SELECT * FROM paper_files WHERE paper_id=? AND id=?",
                                       (paper, version or item["active_file"])).fetchone(), "PDF unavailable.")
        try:
            path = store().file_path(file["sha256"])
        except ValueError as exc:
            raise HTTPException(404, "PDF unavailable.") from exc
        if not path.is_file():
            raise HTTPException(404, "PDF unavailable.")
        return FileResponse(path, media_type="application/pdf", filename=file["filename"],
                            content_disposition_type="inline")

    @app.patch("/api/references/{reference}")
    def link_reference(reference: str, body: ReferenceInput):
        with store().connect(write=True) as db:
            ref = required(db.execute("SELECT * FROM reference_entries WHERE id=?", (reference,)).fetchone())
            source, target = paper_row(db, ref["paper_id"]), paper_row(db, body.target_id)
            if source["project_id"] != target["project_id"] or source["id"] == target["id"]:
                raise HTTPException(422, "Choose another paper in the same project.")
            db.execute("UPDATE reference_entries SET target_id=?,confidence=NULL,source='Manual' WHERE id=?",
                       (body.target_id, reference))
        return {"status": "ok"}

    @app.get("/api/projects/{project}/graph/citations")
    def citations(project: str):
        with store().connect() as db:
            row = project_row(db, project)
            data = graph(db, project)
        for node in data["nodes"]:
            node["relevance"] = relevance(row["question"], node["title"] + " " + (node["abstract"] or ""))
        return data

    @app.get("/api/projects/{project}/reading-order")
    def reading_order(project: str):
        with store().connect() as db:
            row = project_row(db, project)
            return reading_plan(db, project, row["question"])

    @app.get("/api/projects/{project}/claims")
    def claims(project: str):
        with store().connect() as db:
            row = project_row(db, project)
            items = get_claims(db, project)
            shortlist = curate_claims(db, project, row["question"], items)
            links = [dict(row) for row in db.execute("""
                SELECT l.* FROM claim_links l JOIN claims c ON c.id=l.source_id
                JOIN passages e ON e.id=c.passage_id JOIN paper_files f ON f.id=e.file_id
                JOIN papers p ON p.id=f.paper_id WHERE p.project_id=?
                ORDER BY l.source_id,l.target_id,l.kind
            """, (project,))]
            return {"claims": items, "links": links, "shortlist": shortlist}

    @app.post("/api/projects/{project}/claims", status_code=201)
    def create_claim(project: str, body: ClaimInput):
        if body.kind not in KINDS:
            raise HTTPException(422, "Unrecognized finding type.")
        with store().connect(write=True) as db:
            passage = required(db.execute("""
                SELECT e.* FROM passages e JOIN paper_files f ON f.id=e.file_id
                JOIN papers p ON p.id=f.paper_id WHERE e.id=? AND p.project_id=?
            """, (body.passage_id, project)).fetchone())
            try:
                add_claim(db, passage, body.kind, body.content, body.quote, "Manual", "manual")
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        return {"status": "ok"}

    @app.patch("/api/projects/{project}/claims/{claim}")
    def review_claim(project: str, claim: str, body: ClaimReviewInput):
        with store().connect(write=True) as db:
            required(db.execute("""
                SELECT c.id FROM claims c JOIN passages e ON e.id=c.passage_id
                JOIN paper_files f ON f.id=e.file_id JOIN papers p ON p.id=f.paper_id
                WHERE c.id=? AND p.project_id=?
            """, (claim, project)).fetchone(), "Finding not found in this project.")
            if body.state == "auto":
                db.execute("DELETE FROM claim_review WHERE claim_id=?", (claim,))
            else:
                db.execute("""
                    INSERT INTO claim_review(claim_id,state) VALUES(?,?)
                    ON CONFLICT(claim_id) DO UPDATE SET state=excluded.state
                """, (claim, body.state))
        return {"status": "ok"}

    @app.post("/api/projects/{project}/claim-links", status_code=201)
    def link_claims(project: str, body: ClaimLinkInput):
        if body.kind not in LINKS or body.source_id == body.target_id:
            raise HTTPException(422, "Choose two different findings and a relationship.")
        with store().connect(write=True) as db:
            ids = {c["id"] for c in get_claims(db, project)}
            if body.source_id not in ids or body.target_id not in ids:
                raise HTTPException(404, "Finding not found in this project.")
            db.execute("INSERT OR IGNORE INTO claim_links VALUES(?,?,?)",
                       (body.source_id, body.target_id, body.kind))
        return {"status": "ok"}

    @app.post("/api/projects/{project}/answer")
    def question(project: str, body: AnswerInput):
        with store().connect() as db:
            project_row(db, project)
            evidence = search(db, project, body.query, limit=8)
        try:
            return answer(body.query, evidence, body.synthesize)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def enqueue(project, options, tasks):
        with store().connect(write=True) as db:
            row = project_row(db, project)
            if db.execute("SELECT 1 FROM runs WHERE project_id=? AND status IN ('queued','running')",
                          (project,)).fetchone():
                raise HTTPException(409, "A research run is already active.")
            run_id = uid()
            options = dict(options, pipeline=PIPELINE, question=options.get("question", row["question"]),
                           model=model_name() if options["extract"] == "ollama" else None)
            db.execute("INSERT INTO runs(id,project_id,status,options) VALUES(?,?,?,?)",
                       (run_id, project, "queued", encode(options)))
            tasks.add_task(run_research, store(), project, run_id)
            return run_record(db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())

    @app.post("/api/projects/{project}/research", status_code=202)
    def research(project: str, body: RunInput, tasks: BackgroundTasks):
        return enqueue(project, body.model_dump(), tasks)

    @app.get("/api/projects/{project}/runs")
    def runs(project: str):
        with store().connect() as db:
            project_row(db, project)
            return [run_record(row) for row in db.execute("""
                SELECT * FROM runs WHERE project_id=? ORDER BY created_at DESC,rowid DESC LIMIT 20
            """, (project,))]

    @app.post("/api/research-runs/{run_id}/retry", status_code=202)
    def retry(run_id: str, tasks: BackgroundTasks):
        with store().connect() as db:
            run = run_record(required(db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()))
        if run["status"] not in ("failed", "partial", "interrupted"):
            raise HTTPException(409, "Only incomplete runs can be retried.")
        return enqueue(run["project_id"], run["options"], tasks)

    @app.get("/api/projects/{project}/export/{fmt}")
    def export(project: str, fmt: Literal["md", "json", "csv"]):
        with store().connect() as db:
            row = dict(project_row(db, project))
            dataset = graph(db, project)
            findings = get_claims(db, project)
            shortlist = curate_claims(db, project, row["question"], findings)
        if fmt == "json":
            return JSONResponse({"project": row, **dataset, "claims": findings, "shortlist": shortlist},
                                headers={"Content-Disposition": 'attachment; filename="research-atlas.json"'})
        if fmt == "csv":
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(["Title", "Authors", "Year", "DOI", "Availability", "Source", "Discovery"])
            for paper in dataset["nodes"]:
                cells = [paper["title"], "; ".join(paper["authors"]), paper["year"], paper["doi"],
                         paper["availability"], paper["source"], paper["reason"]]
                writer.writerow(["'" + c if isinstance(c, str) and c.lstrip().startswith(("=", "+", "-", "@"))
                                 else c for c in cells])
            content, mimetype = buffer.getvalue(), "text/csv"
        else:
            lines = [f"# {row['name']}", "", row["question"], "", "## Papers", ""]
            lines += [f"- {p['title']} ({p['year'] or 'undated'}) · {p['availability'].replace('_', ' ')}"
                      for p in dataset["nodes"]]
            lines += ["", "## Findings", ""]
            by_id = {claim["id"]: claim for claim in findings}
            for claim_id in shortlist:
                c = by_id[claim_id]
                lines += [f"### {c['kind']} · {c['content']}", "",
                          f"{c['title']} · {c['section']} · PDF page {c['page']} · {c['method']}", "",
                          *[f"> {line}" for line in c["quote"].splitlines()], ""]
            content, mimetype = "\n".join(lines) + "\n", "text/markdown"
        return Response(content, media_type=mimetype,
                        headers={"Content-Disposition": f'attachment; filename="research-atlas.{fmt}"'})

    if (DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        if not (DIST / "index.html").is_file():
            return Response("Build the frontend with ./scripts/setup.sh", status_code=503)
        return FileResponse(DIST / "index.html")

    return app


app = create_app()
