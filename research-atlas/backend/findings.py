"""Select a small, question-specific set from existing evidence records."""

import re
from collections import Counter

from .evidence import keywords
from .library import normalize

MAX_FINDINGS = 8
PER_PAPER = 2
GENERAL = set("""
research paper papers literature study studies work important area method methods approaches approach
finding findings result results evidence current existing recent compare best use using review
discuss say show investigate improve impact affect effect understand different known identify
""".split())
WEAK_ALONE = {"analysis", "algorithm", "data", "model", "perform", "performance",
              "preserve", "semantic", "system"}
BOUNDARY = re.compile(
    r"\b(?:counterexample(?:s)?\s+(?:shows?|demonstrates?|violates?)|"
    r"assum(?:e|es|ing)\b|provided that|only (?:if|when|under|for)|limited to|"
    r"does not (?:handle|support|apply|cover)|fails? (?:if|when|to)|"
    r"cannot|not valid (?:for|when)|remains open)\b", re.I,
)
CONTRIBUTION = re.compile(
    r"\b(?:we (?:show|prove|find|observe|demonstrate|establish|measured)|"
    r"(?:results?|experiments?) (?:show|indicate|confirm)|"
    r"(?:our|the) (?:algorithm|method|approach) (?!is\b|was\b|uses?\b|can be\b)\w+|"
    r"we (?:propose|introduce)\b.{8,}\b(?:that|which|by|to)\b|"
    r"(?:outperform|exceed|reduc|increas|improv|preserv|violat|prevent)\w*\b)",
    re.I,
)
MEASUREMENT = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|×|x\b|ms\b|seconds?\b|fold\b)", re.I)
FILLER = re.compile(
    r"\b(?:an? important (?:area|topic|problem|challenge|direction)|widely (?:used|studied)|"
    r"has received (?:much |significant )?attention|"
    r"the remainder of (?:this|the) paper|we (?:will|first) (?:discuss|describe|present|review))\b",
    re.I,
)


def canonical(term):
    if len(term) > 4 and term.endswith("ies"):
        return term[:-3] + "y"
    if len(term) > 3 and term.endswith("s") and not term.endswith(("ss", "us", "is")):
        return term[:-1]
    return term


def terms(text):
    return {canonical(term) for term in keywords(text) if term not in GENERAL}


def fingerprint(text):
    return normalize(re.sub(r"\[\d+(?:\s*[,–-]\s*\d+)*\]", "", text))


def automatic_rank(claim, paper, focus):
    quote = " ".join(claim["quote"].split())
    scope = bool(BOUNDARY.search(quote))
    quote_terms = terms(quote)
    if claim["file_id"] != paper["active_file"]:
        return None, "From an earlier PDF version."
    if (re.search(r"\b(?:front matter|related work|bibliography|acknowledg\w*)\b", claim["section"], re.I)
            or len(quote_terms) < (4 if scope else 5)
            or not re.search(r"[.!?][\"”']?$", quote)
            or FILLER.search(quote)):
        return None, "The quotation needs more specific evidence or context."

    measurement = bool(MEASUREMENT.search(quote))
    if not (scope or measurement or CONTRIBUTION.search(quote)):
        return None, "The quotation does not make a concrete result, contribution, or qualification clear."

    direct = focus & quote_terms
    paper_match = focus & terms(paper["title"] + " " + (paper["abstract"] or ""))
    relevant_scope = scope and len(paper_match - WEAK_ALONE) >= 2
    if not (direct - WEAK_ALONE or relevant_scope):
        return None, "Weak connection to the research question."

    reason = "Matches: " + ", ".join(sorted(direct)) if direct else "Qualifies a paper that addresses the question."
    rank = (len(direct), scope or measurement, len(paper_match), claim["section"].casefold() != "abstract")
    return rank, reason


def curate_claims(db, project, question, claims):
    papers = {p["id"]: dict(p) for p in db.execute(
        "SELECT id,title,abstract,active_file FROM papers WHERE project_id=?", (project,)
    )}
    focus = terms(question)
    shortlist = []
    ranked = []

    for claim in claims:
        claim_id = claim["id"]
        if claim["review"] == "hidden":
            claim["selection_note"] = "Hidden by you."
        elif claim["review"] == "kept" or claim["method"] == "Manual":
            shortlist.append(claim_id)
            claim["selection_note"] = "Saved by you."
        else:
            rank, reason = automatic_rank(claim, papers[claim["paper_id"]], focus)
            claim["selection_note"] = reason
            if rank is not None:
                ranked.append((rank, claim))

    seen = set()

    def keys(claim):
        return {(claim["paper_id"], fingerprint(claim[field])) for field in ("quote", "content")}

    selected = set(shortlist)
    for claim in claims:
        if claim["id"] in selected:
            seen.update(keys(claim))

    ranks_by_paper = Counter()
    automatic_count = 0
    for _, claim in sorted(ranked, key=lambda item: item[0], reverse=True):
        fingerprints = keys(claim)
        if seen & fingerprints:
            claim["selection_note"] = "Repeats a finding already shown from this paper."
            continue
        paper_id = claim["paper_id"]
        if ranks_by_paper[paper_id] >= PER_PAPER or automatic_count >= MAX_FINDINGS:
            claim["selection_note"] = "A stronger candidate made the shortlist."
            continue
        ranks_by_paper[paper_id] += 1
        automatic_count += 1
        seen.update(fingerprints)
        shortlist.append(claim["id"])

    return shortlist
