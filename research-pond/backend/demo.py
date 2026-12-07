import textwrap

import pymupdf

from .library import PDF_LOCK, import_pdf
from .research import analyze_file
from .storage import encode

DEMO_ID = "demo-query-equivalence"
DEMO_QUESTION = "How can SQL rewrites preserve null and bag semantics?"
PAPERS = [
    ("Verifying SQL query rewrites", "Ada Chen", 2024, "Verification",
     "We show that a rewrite preserves query equivalence when both its null behavior and its output multiplicities are preserved.",
     "The proof assumes deterministic predicates.",
     [1, 2, 3]),
    ("A semantics of SQL bags", "Mira Rao", 2017, "Bag semantics",
     "We propose a model of SQL bags that tracks the multiplicity of every result tuple.",
     "The model is limited to a core relational fragment.",
     [4]),
    ("Preserving three-valued logic in joins", "Sam Ortiz", 2020, "Null semantics",
     "We show that mark joins preserve the unknown truth value of correlated predicates.",
     "A counterexample shows that an anti join changes the result when the inner column contains nulls.",
     [4, 5]),
    ("Decorrelation with explicit assumptions", "Noor Shah", 2022, "Decorrelation",
     "Our algorithm lifts correlated predicates into a join while preserving the binding of outer references.",
     "The transformation does not support volatile expressions.",
     [1, 2, 5]),
    ("An algebra for duplicate-aware queries", "Kit Morgan", 2013, "Bag semantics",
     "We prove that tuple multiplicities compose under bag union and projection.",
     "The algebra is limited to queries without grouping.",
     []),
    ("Foundations of correlated evaluation", "Lee Davis", 2015, "Decorrelation",
     "We introduce an evaluation model for correlated subqueries that makes outer row bindings explicit.",
     "The semantics assume a fixed input relation for the duration of evaluation.",
     []),
    ("Benchmarking verified optimizer rules", "Jo Iyer", 2025, "Verification",
     "We implement a prototype that checks optimizer rules against a small suite of counterexamples.",
     "Future work will examine equivalence under window functions.",
     [0, 1, 3]),
]


def demo_pdf(index):
    title, author, year, _, first, second, sources = PAPERS[index]
    doc = pymupdf.open()
    doc.set_metadata({"title": title, "author": author, "subject": f"Synthetic research example, {year}"})
    page = doc.new_page()
    page.insert_text((54, 65), title, fontsize=20)
    page.insert_text((54, 95), f"{author}  |  {year}  |  Synthetic demo paper", fontsize=11)
    page.insert_text((54, 140), "Abstract", fontsize=13)
    page.insert_text((54, 168), "\n".join(textwrap.wrap(first, 84)), fontsize=11)
    page.insert_text((54, 226), "Limitations", fontsize=13)
    page.insert_text((54, 254), "\n".join(textwrap.wrap(second, 84)), fontsize=11)
    if sources:
        page.insert_text((54, 320), "References", fontsize=13)
        for ordinal, source in enumerate(sources, 1):
            cited, cited_author, cited_year, *_ = PAPERS[source]
            page.insert_text((54, 325 + ordinal * 24), f"[{ordinal}] {cited_author}. {cited}. {cited_year}.", fontsize=10)
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def load_demo(store):
    with store.connect(write=True) as db:
        db.execute("INSERT OR IGNORE INTO projects(id,name,question) VALUES(?,?,?)",
                   (DEMO_ID, "SQL Query Equivalence", DEMO_QUESTION))
    for i, (title, _, _, topic, *_) in enumerate(PAPERS):
        with PDF_LOCK:
            data = demo_pdf(i)
        paper, _ = import_pdf(store, DEMO_ID, data, f"{title}.pdf", seed=i in (0, 3))
        with store.connect(write=True) as db:
            db.execute("""
                UPDATE papers SET tags=CASE WHEN tags='[]' THEN ? ELSE tags END,
                    reason='Synthetic example corpus',depth=COALESCE(depth,1) WHERE id=?
            """, (encode([topic]), paper["id"]))
        analyze_file(store, paper, DEMO_QUESTION, "Extractive", None)
    return DEMO_ID
