import hashlib
import json
import logging
from collections import deque

from .evidence import VERSION, add_claim, extract_model, extract_sentences, model_name, relevance
from .library import normalize, project_papers, resolve_local
from .providers import MAX_REQUESTS, Metadata
from .storage import encode, record, uid

LOG = logging.getLogger(__name__)
PIPELINE = "atlas-research-1"


def save_work(db, project, work, reason, depth, budget):
    paper = db.execute("""
        SELECT * FROM papers WHERE project_id=? AND (doi=? OR openalex=?)
        ORDER BY seed DESC, active_file IS NULL, id LIMIT 1
    """, (project, work.get("doi"), work.get("openalex"))).fetchone()
    # Only match titles with corroborating metadata. Keep preprints and editions separate.
    if not paper and work.get("authors") and work.get("year"):
        matches = [p for p in project_papers(db, project)
                   if normalize(p["title"]) == normalize(work["title"]) and p["year"] == work["year"]
                   and p["authors"] and normalize(p["authors"][0]).split()[-1:]
                   == normalize(work["authors"][0]).split()[-1:]
                   and not (p["doi"] and work.get("doi") and p["doi"] != work["doi"])
                   and not (p["openalex"] and work.get("openalex") and p["openalex"] != work["openalex"])]
        if len(matches) == 1:
            paper = matches[0]
    if paper:
        db.execute("""
            UPDATE papers SET
            doi=COALESCE(doi,(SELECT ? WHERE NOT EXISTS(SELECT 1 FROM papers WHERE project_id=? AND doi=?))),
            openalex=COALESCE(openalex,(SELECT ? WHERE NOT EXISTS(SELECT 1 FROM papers WHERE project_id=? AND openalex=?))),
            abstract=COALESCE(NULLIF(abstract,''),?), oa_url=COALESCE(oa_url,?),url=COALESCE(url,?),
            venue=COALESCE(NULLIF(venue,''),?),year=COALESCE(year,?),citations=MAX(citations,?),
            authors=CASE WHEN authors='[]' THEN ? ELSE authors END,
            depth=CASE WHEN ? IS NULL THEN depth ELSE MIN(COALESCE(depth,?),?) END WHERE id=?
        """, (work.get("doi"), project, work.get("doi"), work.get("openalex"), project, work.get("openalex"),
              work.get("abstract"), work.get("oa_url"), work.get("url"), work.get("venue"), work.get("year"),
              work.get("citations", 0), encode(work.get("authors", [])), depth, depth, depth, paper["id"]))
        return paper["id"], False
    count = db.execute("SELECT COUNT(*) FROM papers WHERE project_id=?", (project,)).fetchone()[0]
    if count >= budget:
        return None, False
    paper_id = uid()
    db.execute("""
        INSERT INTO papers(id,project_id,title,authors,year,doi,openalex,url,venue,abstract,oa_url,
                           citations,source,reason,depth)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (paper_id, project, work["title"], encode(work.get("authors", [])), work.get("year"),
          work.get("doi"), work.get("openalex"), work.get("url"), work.get("venue"), work.get("abstract"),
          work.get("oa_url"), work.get("citations", 0), work["source"], reason, depth))
    return paper_id, True


def run_record(row):
    return record(row, ("options", "progress"))


def persist_progress(store, run_id, metrics, provider):
    metrics["requests"] = provider.requests
    metrics["warnings"] = sorted(provider.warnings)
    with store.connect(write=True) as db:
        db.execute("UPDATE runs SET progress=? WHERE id=?", (encode(metrics), run_id))


def analyze_file(store, paper, question, method, run_id):
    version = VERSION if method == "Extractive" else f"{VERSION}:{hashlib.sha256(question.encode()).hexdigest()[:12]}"
    file_id = paper["active_file"]
    with store.connect() as db:
        if db.execute(
            "SELECT 1 FROM analysis_done WHERE file_id=? AND method=? AND version=?", (file_id, method, version)
        ).fetchone():
            return False
        passages = db.execute("SELECT * FROM passages WHERE file_id=? ORDER BY page,rowid", (file_id,)).fetchall()
    if method == "Extractive":
        findings = [(p, kind, content, quote)
                    for p in passages for kind, content, quote in extract_sentences(p["text"])]
    else:
        ranked = sorted(passages, key=lambda p: -relevance(question, p["text"]))[:12]
        findings = list(extract_model(ranked, question)) if ranked else []
    with store.connect(write=True) as db:
        for passage, kind, content, quote in findings:
            add_claim(db, passage, kind, content, quote, method, version, run_id)
        db.execute("INSERT OR IGNORE INTO analysis_done VALUES(?,?,?)", (file_id, method, version))
    return True


def accept_candidate(store, project, paper, work, reason, depth, budget, relation):
    with store.connect(write=True) as db:
        target, added = save_work(db, project, work, reason, depth, budget)
        if target and paper["id"] != target:
            source, cited = (paper["id"], target) if relation == "references" else (target, paper["id"])
            db.execute("INSERT OR IGNORE INTO citations VALUES(?,?,?)", (source, cited, "OpenAlex"))
    return target, added


def expand_paper(store, provider, project, paper, question, depth, options, metrics):
    settings = options
    targets = set()
    connection = paper["id"]
    with store.connect() as db:
        refs = db.execute("""
            SELECT * FROM reference_entries WHERE paper_id=? AND file_id=?
            ORDER BY ordinal
        """, (connection, paper["active_file"])).fetchall()
        citations = db.execute("""
            SELECT source_id,target_id FROM citations WHERE source_id=? OR target_id=?
        """, (connection, connection)).fetchall()
        local_incoming = db.execute("""
            SELECT DISTINCT r.paper_id FROM reference_entries r JOIN papers p ON p.id=r.paper_id
            WHERE r.target_id=? AND r.file_id=p.active_file ORDER BY r.paper_id
        """, (connection,)).fetchall()
    if settings["references"]:
        targets.update(ref["target_id"] for ref in refs if ref["target_id"])
        targets.update(r["target_id"] for r in citations if r["source_id"] == connection)
    if settings["citing"]:
        targets.update(r["paper_id"] for r in local_incoming)
        targets.update(r["source_id"] for r in citations if r["target_id"] == connection)
    if not settings["online"]:
        return targets
    if settings["references"]:
        for ref in refs:
            if ref["target_id"]:
                continue
            if provider.requests >= MAX_REQUESTS:
                provider.warnings.add(f"Stopped at the {MAX_REQUESTS} request limit.")
                break
            resolved = provider.resolve(ref)
            if not resolved:
                continue
            item, confidence = resolved
            with store.connect(write=True) as db:
                target, added = save_work(db, project, item, f"Referenced by {paper['title']}", depth,
                                          settings["max_papers"])
                if target and target != connection:
                    result = db.execute("""
                        UPDATE reference_entries SET target_id=?,confidence=?,source=?
                        WHERE id=? AND target_id IS NULL
                    """, (target, confidence, item["source"], ref["id"]))
                    targets.add(target)
                    metrics["resolved"] += result.rowcount
                metrics["added"] += added
    if (settings["references"] and not paper["active_file"]) or settings["citing"]:
        key = provider.identify(paper)
        if key:
            with store.connect(write=True) as db:
                db.execute("""
                    UPDATE papers SET openalex=? WHERE id=? AND openalex IS NULL AND NOT EXISTS
                    (SELECT 1 FROM papers WHERE project_id=? AND openalex=?)
                """, (key, connection, project, key))
            for relation, filt in (("references", "cited_by"), ("citing", "cites")):
                if not settings[relation] or (relation == "references" and paper["active_file"]):
                    continue
                found = provider.list_openalex({"filter": f"{filt}:{key}", "per_page": 25})
                found.sort(key=lambda w: (-relevance(question, w["title"] + " " + (w.get("abstract") or "")),
                                          -w["citations"], w["openalex"]))
                for item in found:
                    prefix = "Referenced by" if relation == "references" else "Cites"
                    target, added = accept_candidate(
                        store, project, paper, item, f"{prefix} {paper['title']}", depth,
                        settings["max_papers"], relation,
                    )
                    if target and target != connection:
                        targets.add(target)
                    metrics["added"] += added
    return targets


def run_research(store, project, run_id):
    metrics = {"visited": 0, "added": 0, "resolved": 0, "analyzed": 0, "requests": 0, "warnings": []}
    try:
        with store.connect(write=True) as db:
            options = json.loads(db.execute("SELECT options FROM runs WHERE id=?", (run_id,)).fetchone()[0])
            question = options["question"]
            db.execute("UPDATE runs SET status='running',progress=? WHERE id=?", (encode(metrics), run_id))
            resolve_local(db, project)
            papers = project_papers(db, project)
        with Metadata(store) as provider:
            seeds = [p["id"] for p in papers if p["seed"]]
            frontier = deque((paper_id, 0) for paper_id in (seeds or [p["id"] for p in papers]))
            if options["discover"]:
                query = options["query"] or question
                works = provider.list_openalex({"search": query, "per_page": min(75, options["max_papers"])})
                works.sort(key=lambda w: (-relevance(query, w["title"] + " " + (w.get("abstract") or "")),
                                          -w["citations"], w["openalex"]))
                with store.connect(write=True) as db:
                    for work in works:
                        _, added = save_work(db, project, work, f"Literature search: {query}", None,
                                             options["max_papers"])
                        metrics["added"] += added
                persist_progress(store, run_id, metrics, provider)
            visited = set()
            while frontier and len(visited) < options["max_papers"]:
                paper_id, depth = frontier.popleft()
                if paper_id in visited or depth >= options["depth"]:
                    continue
                visited.add(paper_id)
                with store.connect() as db:
                    paper = dict(db.execute("SELECT * FROM papers WHERE id=?", (paper_id,)).fetchone())
                    paper["authors"] = json.loads(paper["authors"])
                targets = expand_paper(store, provider, project, paper, question, depth + 1, options, metrics)
                if targets:
                    with store.connect(write=True) as db:
                        db.executemany("""
                            UPDATE papers SET depth=MIN(COALESCE(depth,?),?) WHERE id=?
                        """, [(depth + 1, depth + 1, target) for target in sorted(targets)])
                frontier.extend((target, depth + 1) for target in sorted(targets - visited))
                metrics["visited"] = len(visited)
                persist_progress(store, run_id, metrics, provider)
            if options["extract"] != "none":
                with store.connect() as db:
                    papers = project_papers(db, project)
                method = "Extractive" if options["extract"] == "extractive" else f"Ollama · {model_name()}"
                for paper in [p for p in papers if p["text_status"] == "parsed"][:options["max_papers"]]:
                    metrics["analyzed"] += analyze_file(store, paper, question, method, run_id)
                    persist_progress(store, run_id, metrics, provider)
            persist_progress(store, run_id, metrics, provider)
        state, error = ("partial" if metrics["warnings"] else "complete"), None
    except ValueError as exc:
        state, error = "failed", str(exc)
    except Exception:
        LOG.exception("Research run %s failed", run_id)
        state, error = "failed", "A stage failed. Saved work is available and the run can be retried."
    with store.connect(write=True) as db:
        db.execute("UPDATE runs SET status=?,error=?,finished_at=CURRENT_TIMESTAMP WHERE id=?",
                   (state, error, run_id))
