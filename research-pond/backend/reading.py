"""Local reading recommendations and source-backed topic phrases."""

import math
import re
from collections import Counter, defaultdict

from .evidence import STOP_WORDS, keywords
from .findings import GENERAL, WEAK_ALONE, canonical, terms
from .library import graph, normalize

CORE_SIZE = 8
ANCHOR_COUNT = 4
WORD = re.compile(r"[^\W\d_][^\W_]*(?:[-‑–][^\W\d_][^\W_]*)*")
SENTENCE = re.compile(r"[^.!?]+(?:[.!?]+|$)")
SKIP_SECTIONS = re.compile(r"\b(?:front matter|references|bibliography|acknowledg\w*|related work)\b", re.I)
TOPIC_STOP = STOP_WORDS | GENERAL | set("""
about across after also among another any approach apply assume assumes based because before being both
against along assumptions benchmarking bring called case cases change changes chapter checks
compose composes contain contains context demonstrate description developed each either every examine examples example
explicit first follow following form found foundations give given has have here however include instead
into introduce introduces introduced introduction largely last like limited lift lifts make makes many
might more most much must new next
novel now only other others over part particular paper presented preserve preserves preserved preserving
previous prior propose proposed prove proves put related remain report review same section see several
set should since small some still such suggests suite support supports take taken term test than
them then thus through track tracks typically unless up under until often upon
variant vary verify verifies verifying verified via we well while without within write writes yet
""".split())


def matching_passages(db, project_id, words, focus):
    """Return the strongest question match per active PDF with its source page."""
    query_words = set(words)
    for word in focus:
        if word.isalpha() and len(word) > 2:
            query_words.update((word, word[:-1] + "ies" if word.endswith("y") else word + "s"))
    if not query_words:
        return {}
    clause = " OR ".join(f'"{word}"' for word in sorted(query_words))
    hits = {}
    for row in db.execute("""
        SELECT p.id AS paper_id, e.file_id, e.page, e.section, substr(e.text,1,4500) AS text
        FROM passage_search s JOIN passages e ON e.id=s.passage_id
        JOIN papers p ON p.active_file=e.file_id
        WHERE passage_search MATCH ? AND s.project_id=? AND p.project_id=?
          AND lower(e.section) != 'front matter'
        ORDER BY bm25(passage_search), p.id, e.page, e.rowid LIMIT 1500
    """, (clause, project_id, project_id)):
        paper_id = row["paper_id"]
        if paper_id in hits:
            continue
        if SKIP_SECTIONS.search(row["section"]):
            continue
        sentences = [m.group().strip() for m in SENTENCE.finditer(row["text"]) if m.group().strip()]
        sentence = max(sentences, key=lambda text: len(focus & terms(text)), default="")
        if not (focus & terms(sentence)):
            continue
        hits[paper_id] = {key: row[key] for key in ("file_id", "page", "section")}
        hits[paper_id]["quote"] = sentence[:260].rstrip()
    return hits


def citation_order(priorities, references):
    """Visit local references first. Break cycles at the edge already being visited."""
    position = {paper_id: i for i, paper_id in enumerate(priorities)}
    ordered, visited, visiting = [], set(), set()

    def visit(paper_id):
        if paper_id in visited or paper_id in visiting:
            return
        visiting.add(paper_id)
        for parent in sorted(references[paper_id] & position.keys(), key=position.__getitem__):
            visit(parent)
        visiting.remove(paper_id)
        visited.add(paper_id)
        ordered.append(paper_id)

    for paper_id in priorities:
        visit(paper_id)
    return ordered


def reading_plan(db, project_id, question):
    data = graph(db, project_id)
    papers = {p["id"]: p for p in data["nodes"]}
    references, cited_by = defaultdict(set), defaultdict(set)
    for edge in data["edges"]:
        references[edge["source"]].add(edge["target"])
        cited_by[edge["target"]].add(edge["source"])

    all_terms = terms(question)
    focus = all_terms - WEAK_ALONE or all_terms
    words = {}
    for word in keywords(question):
        if canonical(word) in focus:
            words.setdefault(canonical(word), word)
        if len(words) >= 24:
            break
    focus = set(words)
    passages = matching_passages(db, project_id, words.values(), focus)

    matches, locations = {}, {}
    frequency = Counter()
    for paper_id, paper in papers.items():
        title_terms = focus & terms(paper["title"])
        abstract_terms = focus & terms(paper["abstract"] or "")
        passage = passages.get(paper_id)
        passage_terms = focus & terms(passage["quote"]) if passage else set()
        matches[paper_id] = title_terms | abstract_terms | passage_terms
        frequency.update(matches[paper_id])
        locations[paper_id] = (title_terms, abstract_terms - title_terms, passage_terms - title_terms - abstract_terms)

    term_weight = {word: 1 + math.log((1 + len(papers)) / (1 + frequency[word])) for word in focus}
    scores = {key: sum(weight * sum(term_weight[word] for word in sorted(group))
                       for weight, group in zip((3, 2, 1), groups)) for key, groups in locations.items()}

    def priority(paper_id):
        paper = papers[paper_id]
        citing = cited_by[paper_id]
        # A citation from a question-matched paper matters more than an unrelated citation.
        signal = 2 * sum(bool(matches[key]) for key in citing) + len(citing)
        return (-scores[paper_id], -signal, not paper["seed"], paper["title"].casefold(), paper_id)

    ranked = sorted(papers, key=priority)
    readable = [key for key in ranked if papers[key]["active_file"] or papers[key]["oa_url"]]
    matched = [key for key in readable if matches[key]]
    matched_ids = set(matched)
    anchors = matched[:ANCHOR_COUNT] if matched else readable[:min(3, ANCHOR_COUNT)]
    # Bring in cited background when it matches the question, or when multiple
    # readable question papers independently point to it.
    anchor_set = set(anchors)
    foundations = [
        key for key in readable
        if key not in anchor_set and cited_by[key] & anchor_set
        and (matches[key] or len(cited_by[key] & matched_ids) >= 2)
    ]
    foundations.sort(key=lambda key: (-len(cited_by[key] & anchor_set), priority(key)))
    chosen = anchors + foundations[:CORE_SIZE - len(anchors)]
    for key in matched:
        if len(chosen) == CORE_SIZE:
            break
        if key not in chosen:
            chosen.append(key)
    core = citation_order(chosen, references)
    core_ids = set(core)
    positions = {key: n for n, key in enumerate(core)}
    readable_ids = set(readable)
    order = core + [key for key in readable if key not in core_ids] + [key for key in ranked if key not in readable_ids]

    entries = []
    for key in order:
        later_citing = sorted(
            (other for other in cited_by[key] & core_ids if positions[other] > positions.get(key, len(core))),
            key=positions.__getitem__,
        )
        entries.append({
            "paper": {field: papers[key][field] for field in (
                "id", "title", "year", "authors", "availability", "active_file", "oa_url"
            )},
            "role": ("foundation" if later_citing else "core") if key in core_ids
                    else "additional" if key in readable_ids else "find_text",
            "matched_terms": [label for term, label in words.items() if term in matches[key]],
            "cited_by_next": later_citing[:3],
            "source": passages.get(key),
        })
    return {"entries": entries, "has_question_matches": bool(matched)}


def phrase_candidates(text, allow_single):
    for sentence in SENTENCE.finditer(text):
        excerpt = sentence.group().strip()
        # Treat punctuation and ordinary stop words as phrase boundaries.
        words = list(WORD.finditer(excerpt))
        for index, word in enumerate(words):
            token = normalize(word.group())
            if token in TOPIC_STOP or len(token) < 2:
                continue
            if allow_single and canonical(token) not in WEAK_ALONE and (len(token) >= 9 or word.group().isupper()):
                yield tuple(canonical(part) for part in token.split()), word.group(), excerpt[:300].rstrip()
            for end in range(index + 1, min(index + 3, len(words))):
                previous, current = words[end - 1], words[end]
                if excerpt[previous.end():current.start()].strip():
                    break
                current_token = normalize(current.group())
                if current_token in TOPIC_STOP or len(current_token) < 2:
                    break
                span = excerpt[word.start():current.end()]
                excerpt_start = max(0, word.start() - 75)
                key = tuple(canonical(term) for term in normalize(span).split())
                yield key, " ".join(span.split()), excerpt[excerpt_start:excerpt_start + 300].strip()


def paper_topics(db, paper):
    """Score exact phrases by placement and recurrence, preserving an evidence excerpt."""
    passages = list(db.execute("""
        WITH ordered AS (
            SELECT file_id,page,section,text,
                   ROW_NUMBER() OVER (ORDER BY page,rowid) AS position,
                   COUNT(*) OVER () AS total
            FROM passages WHERE file_id=?
        )
        SELECT file_id,page,section,substr(text,1,5000) AS text FROM ordered
        WHERE total<=360 OR position<=24 OR position % ((total+335)/336)=0
        ORDER BY position
    """, (paper["active_file"],))) if paper["active_file"] else []
    sources = [("title", 4.2, paper["title"], None)]
    if paper["abstract"] and not any(re.search(r"\babstract\b", p["section"], re.I) for p in passages):
        sources.append(("abstract", 3.1, paper["abstract"], None))
    sections = set()
    for passage in passages:
        section = passage["section"]
        if SKIP_SECTIONS.search(section):
            continue
        if section not in sections:
            sections.add(section)
            if normalize(section) not in {"abstract", "introduction", "background", "limitations", "limitations and future work",
                                          "method", "methods", "results", "discussion", "conclusion", "conclusions"}:
                sources.append(("pdf", 2.4, section, passage))
        weight = 3.1 if re.search(r"\babstract\b", section, re.I) else 1.1
        if re.search(r"\b(?:result|limitation|evaluation|conclusion|method)s?\b", section, re.I):
            weight = 1.35
        sources.append(("pdf", weight, passage["text"], passage))

    topics = defaultdict(list)
    for source, weight, text, passage in sources:
        seen = set()
        for key, label, excerpt in phrase_candidates(text[:5000], allow_single=source == "title"):
            if key in seen or len(label) > 75:
                continue
            seen.add(key)
            topics[key].append((weight, {
                "label": label[:1].upper() + label[1:],
                "source": source,
                "quote": excerpt,
                "file_id": passage["file_id"] if passage else None,
                "page": passage["page"] if passage else None,
                "section": passage["section"] if passage else None,
            }))

    def score(candidate):
        key, instances = candidate
        weights = sorted((weight for weight, _ in instances), reverse=True)
        recurrence = 0.9 * sum(min(weight, 2.2) for weight in weights[1:5])
        phrase_bonus = (0 if len(key) == 1 else 0.7) + 0.19 * min(len(key), 3)
        return weights[0] + recurrence + phrase_bonus

    result, selected = [], []
    for key, instances in sorted(topics.items(), key=lambda candidate: (-score(candidate), candidate[0])):
        if len(instances) == 1 and instances[0][0] < 1.3:
            continue
        phrase = set(key)
        if any(phrase <= prior or prior <= phrase or
               (len(phrase & prior) >= 2 and len(phrase & prior) >= min(len(phrase), len(prior)) - 1)
               for prior in selected):
            continue
        # A located page is useful when the same phrase appears in both metadata and the PDF.
        _, evidence = max(instances, key=lambda item: (item[1]["source"] == "pdf", item[0]))
        result.append(evidence)
        selected.append(phrase)
        if len(result) == 5:
            break
    return result
