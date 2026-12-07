import hashlib
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from threading import Lock

import pymupdf

from .storage import encode, record, uid

PDF_LOCK = Lock()
MAX_PDF_BYTES = 40 * 1024 * 1024
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:a-z0-9%+]+", re.I)
BIB = re.compile(r"^(?:(?:\d+\.?|[IVX]+\.)\s+)?(?:references|bibliography|works cited)\s*$", re.I)
NUMBER = re.compile(r"^(?:\[\d+\]|\d+\.)\s*\S")
AUTHOR_YEAR = re.compile(r"^[A-Z][\w'’-]+, .{0,120}\b(?:19|20)\d{2}[a-z]?[.)]")
SECTION = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:abstract|introduction|background|related work|method(?:s|ology)?|"
    r"approach|experiments?|evaluation|results?|discussion|limitations?|conclusions?|future work|appendix)\b",
    re.I,
)


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def doi_from(text):
    match = DOI_RE.search(text or "")
    if match is None:
        return None
    doi = match.group().rstrip(".,;:").lower()
    while doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1]
    return doi


def availability(paper):
    if paper["active_file"]:
        return "full_text"
    if paper["abstract"]:
        return "abstract_only"
    return "metadata_only"


def paper_record(row):
    data = record(row, ("authors", "tags"))
    data["availability"] = availability(data)
    data["seed"] = bool(data["seed"])
    return data


def project_papers(db, project_id):
    return [paper_record(row) for row in db.execute(
        "SELECT * FROM papers WHERE project_id=? ORDER BY seed DESC, title COLLATE NOCASE, id",
        (project_id,),
    )]


def split_references(lines):
    entries = []
    for line, page in lines:
        if not line.strip():
            continue
        if not entries or NUMBER.match(line) or AUTHOR_YEAR.match(line):
            entries.append((line, page))
        else:
            text, start = entries[-1]
            entries[-1] = (f"{text} {line}", start)
    return entries


def parse_pdf(data, filename):
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except (ValueError, RuntimeError) as exc:
        raise ValueError("This file could not be opened as a PDF.") from exc
    with doc:
        if not doc.is_pdf or doc.needs_pass or not 1 <= len(doc) <= 500:
            raise ValueError("Use an unlocked PDF with 1 to 500 pages.")
        meta = doc.metadata or {}
        title = (meta.get("title") or "").strip()
        authors = [a.strip() for a in re.split(r";|\band\b", meta.get("author") or "") if a.strip()]
        year = None
        subject = meta.get("subject") or ""
        match = re.search(r"\b(?:19|20)\d{2}\b", subject)
        if match:
            year = int(match.group())
        doi = doi_from(subject) or doi_from(meta.get("keywords"))
        passages, reference_lines = [], []
        section = "Front matter"
        abstract = []
        in_bib = False
        for page_no, page in enumerate(doc, 1):
            for x0, y0, x1, y1, text, _, kind in page.get_text("blocks", sort=True):
                if kind != 0:
                    continue
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                if not lines:
                    continue
                if not title and page_no == 1 and len(lines[0]) >= 8 and not BIB.match(lines[0]):
                    title = lines[0]
                if not doi and page_no == 1 and not in_bib:
                    first_heading = next((i for i, line in enumerate(lines) if BIB.match(line)), len(lines))
                    preamble = lines[:first_heading]
                    for line in preamble:
                        if re.match(r"^(?:doi\s*:|https?://(?:dx\.)?doi\.org/)", line, re.I):
                            doi = doi_from(line)
                            if doi:
                                break
                chunk = []
                for line in lines:
                    if BIB.match(line):
                        if chunk:
                            passages.append((page_no, section, "\n".join(chunk), [x0, y0, x1, y1]))
                            chunk = []
                        in_bib = True
                    elif in_bib and re.match(r"^(?:appendix|supplementary material)(?:\s+[A-Z])?$", line, re.I):
                        in_bib = False
                        section = line
                    elif in_bib:
                        reference_lines.append((line, page_no))
                    else:
                        if SECTION.match(line) and len(line.split()) <= 6 and not line.endswith((".", "?", "!")):
                            if chunk:
                                passages.append((page_no, section, "\n".join(chunk), [x0, y0, x1, y1]))
                                chunk = []
                            section = line
                        else:
                            chunk.append(line)
                            if re.search(r"\babstract\b", section, re.I):
                                abstract.append(line)
                if chunk:
                    passages.append((page_no, section, "\n".join(chunk), [x0, y0, x1, y1]))
        return {
            "title": (title or Path(filename).stem or "Untitled paper")[:400],
            "authors": authors, "doi": doi, "year": year, "pages": len(doc),
            "abstract": " ".join(abstract)[:10000] or None,
            "passages": passages, "references": split_references(reference_lines),
        }


def match_ref(ref, papers):
    candidates = [p for p in papers if p["id"] != ref["paper_id"]]
    if ref["doi"]:
        exact = [p for p in candidates if p["doi"] == ref["doi"]]
        if exact:
            return exact[0]["id"], 1.0, "DOI match"
        candidates = [p for p in candidates if not p["doi"]]
    raw = f" {normalize(ref['raw'])} "
    hits = [p for p in candidates if len(normalize(p["title"])) >= 12
            and f" {normalize(p['title'])} " in raw]
    if len(hits) == 1:
        return hits[0]["id"], 0.94, "Title in bibliography"
    return None


def resolve_local(db, project_id):
    papers = project_papers(db, project_id)
    unresolved = db.execute("""
        SELECT r.* FROM reference_entries r JOIN papers p ON p.id=r.paper_id
        WHERE p.project_id=? AND target_id IS NULL
    """, (project_id,)).fetchall()
    for ref in unresolved:
        match = match_ref(ref, papers)
        if match:
            db.execute("UPDATE reference_entries SET target_id=?,confidence=?,source=? WHERE id=?",
                       (*match, ref["id"]))


def import_pdf(store, project_id, data, filename, target_id=None, seed=True):
    if len(data) > MAX_PDF_BYTES:
        raise ValueError("PDFs must be 40 MB or smaller.")
    sha = hashlib.sha256(data).hexdigest()
    filename = Path(filename or "paper.pdf").name[:250]
    with store.connect() as db:
        existing = db.execute("""
            SELECT p.* FROM papers p JOIN paper_files f ON f.paper_id=p.id
            WHERE p.project_id=? AND f.sha256=?
        """, (project_id, sha)).fetchone()
    if existing:
        if target_id and existing["id"] != target_id:
            raise ValueError("This PDF is already linked to a different paper in the project.")
        if seed and not existing["seed"]:
            with store.connect(write=True) as db:
                db.execute("UPDATE papers SET seed=1,depth=0 WHERE id=?", (existing["id"],))
                existing = db.execute("SELECT * FROM papers WHERE id=?", (existing["id"],)).fetchone()
        return paper_record(existing), True

    with PDF_LOCK:
        parsed = parse_pdf(data, filename)
    with store.connect(write=True) as db:
        duplicate = db.execute("""
            SELECT p.* FROM papers p JOIN paper_files f ON f.paper_id=p.id
            WHERE p.project_id=? AND f.sha256=?
        """, (project_id, sha)).fetchone()
        if duplicate:
            if target_id and duplicate["id"] != target_id:
                raise ValueError("This PDF is already linked to a different paper in the project.")
            if seed and not duplicate["seed"]:
                db.execute("UPDATE papers SET seed=1,depth=0 WHERE id=?", (duplicate["id"],))
                duplicate = db.execute("SELECT * FROM papers WHERE id=?", (duplicate["id"],)).fetchone()
            return paper_record(duplicate), True
        target = db.execute("SELECT * FROM papers WHERE id=? AND project_id=?",
                            (target_id, project_id)).fetchone() if target_id else None
        if target_id and not target:
            raise ValueError("That paper is outside the project.")
        doi_paper = db.execute("SELECT * FROM papers WHERE project_id=? AND doi=?",
                               (project_id, parsed["doi"])).fetchone() if parsed["doi"] else None
        if target and ((doi_paper and target["id"] != doi_paper["id"])
                       or (target["doi"] and parsed["doi"] and target["doi"] != parsed["doi"])):
            raise ValueError("The PDF DOI belongs to a different paper.")
        existing = target or doi_paper
        if not existing and not target_id:
            title_matches = [p for p in project_papers(db, project_id)
                             if not p["active_file"] and normalize(p["title"]) == normalize(parsed["title"])
                             and len(normalize(p["title"])) >= 18
                             and not (p["doi"] and parsed["doi"] and p["doi"] != parsed["doi"])]
            if len(title_matches) == 1:
                existing = title_matches[0]
        paper_id = existing["id"] if existing else uid()
        file_id = uid()
        path = store.file_path(sha)
        if not path.exists():
            temp = path.with_suffix(f".{uid()}.tmp")
            try:
                temp.write_bytes(data)
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        if not existing:
            db.execute("""
                INSERT INTO papers(id,project_id,title,authors,year,doi,url,abstract,source,reason,seed,depth)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            """, (paper_id, project_id, parsed["title"], encode(parsed["authors"]), parsed["year"],
                  parsed["doi"], f"https://doi.org/{parsed['doi']}" if parsed["doi"] else None,
                  parsed["abstract"], "Local PDF", "Uploaded to this project", int(seed), 0 if seed else None))
        db.execute("""
            UPDATE papers SET active_file=?,text_status=?,seed=MAX(seed,?),
              depth=CASE WHEN ? THEN 0 ELSE depth END,
              doi=COALESCE(doi,?), abstract=COALESCE(abstract,?),
              year=COALESCE(year,?), authors=CASE WHEN authors='[]' THEN ? ELSE authors END
            WHERE id=?
        """, (file_id, "parsed" if parsed["passages"] else "no_text", int(seed), int(seed),
              parsed["doi"], parsed["abstract"], parsed["year"], encode(parsed["authors"]), paper_id))
        db.execute("INSERT INTO paper_files VALUES(?,?,?,?,?)",
                   (file_id, paper_id, sha, filename, parsed["pages"]))
        for page, section, passage, bbox in parsed["passages"]:
            passage_id = uid()
            db.execute("INSERT INTO passages VALUES(?,?,?,?,?,?)",
                       (passage_id, file_id, page, section, passage, encode(bbox)))
            db.execute("INSERT INTO passage_search VALUES(?,?,?)", (passage_id, project_id, passage))
        for ordinal, (raw, page) in enumerate(parsed["references"], 1):
            db.execute("""
                INSERT INTO reference_entries(id,paper_id,file_id,ordinal,page,raw,doi)
                VALUES(?,?,?,?,?,?,?)
            """, (uid(), paper_id, file_id, ordinal, page, raw, doi_from(raw)))
        resolve_local(db, project_id)
        row = db.execute("SELECT * FROM papers WHERE id=?", (paper_id,)).fetchone()
        return paper_record(row), False


def similarity(a, b):
    return SequenceMatcher(None, normalize(a), normalize(b)).ratio()


def graph(db, project_id):
    nodes = project_papers(db, project_id)
    by_edge = {}
    for row in db.execute("""
        SELECT r.paper_id AS source, r.target_id AS target, r.source AS origin,
               r.id AS reference_id, r.confidence, r.raw AS evidence
        FROM reference_entries r JOIN papers p ON p.id=r.paper_id
        WHERE p.project_id=? AND r.target_id IS NOT NULL AND r.file_id=p.active_file
        UNION ALL
        SELECT c.source_id,c.target_id,c.origin,NULL,NULL,NULL
        FROM citations c JOIN papers p ON p.id=c.source_id WHERE p.project_id=?
        ORDER BY source,target,origin,reference_id
    """, (project_id, project_id)):
        item = dict(row)
        source, target = item.pop("source"), item.pop("target")
        edge = by_edge.setdefault((source, target), {
            "id": f"{source}-{target}", "source": source, "target": target,
            "type": "CITES", "provenance": [],
        })
        edge["provenance"].append(item)
    return {"nodes": nodes, "edges": list(by_edge.values())}
