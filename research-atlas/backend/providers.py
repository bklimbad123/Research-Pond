import hashlib
import json
import os
import re
from html import unescape
from urllib.parse import quote, urlsplit

import httpx

from .library import doi_from, normalize, similarity
from .storage import encode

HOSTS = {"Crossref": "https://api.crossref.org", "OpenAlex": "https://api.openalex.org"}
MAX_REQUESTS = 120


def clean(value):
    return unescape(re.sub(r"<[^>]+>", "", value or "")).strip()


def safe_url(url):
    if url:
        try:
            parts = urlsplit(url)
            if parts.scheme in ("https", "http") and parts.hostname and not parts.username:
                return url
        except ValueError:
            pass
    return None


def work_id(value):
    token = (value or "").split("/")[-1]
    return token if re.fullmatch(r"W\d+", token) else None


def crossref(item):
    doi = doi_from(item.get("DOI"))
    if not doi or not item.get("title"):
        return None
    dates = (item.get("published") or {}).get("date-parts", [[]])
    return {
        "doi": doi, "title": clean(item["title"][0]),
        "authors": [" ".join(filter(None, (a.get("given"), a.get("family")))) for a in item.get("author", [])],
        "year": (dates[0] or [None])[0], "venue": clean((item.get("container-title") or [""])[0]),
        "abstract": clean(item.get("abstract")), "url": f"https://doi.org/{doi}",
        "citations": item.get("is-referenced-by-count") or 0, "source": "Crossref",
    }


def openalex(item):
    key = work_id(item.get("id"))
    title = clean(item.get("display_name"))
    if not key or not title:
        return None
    positions = item.get("abstract_inverted_index") or {}
    abstract = " ".join(word for _, word in sorted(
        (position, word) for word, indexes in positions.items() for position in indexes
    ))
    primary = item.get("primary_location") or {}
    best = item.get("best_oa_location") or {}
    return {
        "openalex": key, "doi": doi_from(item.get("doi")), "title": title,
        "authors": [a["author"]["display_name"] for a in item.get("authorships", [])
                    if (a.get("author") or {}).get("display_name")],
        "year": item.get("publication_year"), "abstract": abstract,
        "venue": (primary.get("source") or {}).get("display_name"),
        "url": safe_url(primary.get("landing_page_url")) or f"https://openalex.org/{key}",
        "oa_url": safe_url(best.get("pdf_url")) if best.get("is_oa") else None,
        "citations": item.get("cited_by_count") or 0, "source": "OpenAlex",
    }


class Metadata:
    def __init__(self, store):
        self.store = store
        self.requests = 0
        self.warnings = set()
        self.paused = set()
        self.client = httpx.Client(timeout=8, trust_env=False, headers={"User-Agent": "ResearchAtlas/0.1"})

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.client.close()

    def get(self, provider, path, params=None):
        url = HOSTS[provider] + path
        key = hashlib.sha256(encode([url, sorted((params or {}).items())]).encode()).hexdigest()
        with self.store.connect() as db:
            cached = db.execute("""
                SELECT response FROM metadata_cache WHERE key=? AND cached_at>=datetime('now','-30 days')
            """, (key,)).fetchone()
        if cached:
            return json.loads(cached["response"])
        if provider in self.paused:
            return None
        if self.requests >= MAX_REQUESTS:
            self.warnings.add(f"Stopped at the {MAX_REQUESTS} request limit.")
            return None
        headers = {}
        if provider == "OpenAlex" and os.environ.get("ATLAS_OPENALEX_KEY"):
            headers["Authorization"] = f"Bearer {os.environ['ATLAS_OPENALEX_KEY']}"
        self.requests += 1
        try:
            response = self.client.get(url, params=params, headers=headers)
            if response.status_code == 404:
                result = None
            else:
                response.raise_for_status()
                result = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            self.warnings.add(f"{provider}: " + (f"HTTP {code}." if code else "request failed."))
            if code in (401, 403, 429) or code is None or code >= 500:
                self.paused.add(provider)
            return None
        with self.store.connect(write=True) as db:
            db.execute("""
                INSERT INTO metadata_cache(key,response) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET response=excluded.response,cached_at=CURRENT_TIMESTAMP
            """, (key, encode(result)))
        return result

    def resolve(self, ref):
        if ref["doi"]:
            result = self.get("Crossref", "/works/" + quote(ref["doi"], safe="/"))
            item = crossref(result["message"]) if result else None
            if item and item["doi"] == ref["doi"]:
                return item, 1.0
            result = self.get("OpenAlex", "/works/https://doi.org/" + quote(ref["doi"], safe="/"))
            item = openalex(result) if result else None
            return (item, 1.0) if item and item["doi"] == ref["doi"] else None
        result = self.get("Crossref", "/works", {"query.bibliographic": ref["raw"][:500], "rows": 5})
        raw = f" {normalize(ref['raw'])} "
        hits = {}
        for entry in (result or {}).get("message", {}).get("items", []):
            item = crossref(entry)
            if not item:
                continue
            title = normalize(item["title"])
            first_author = normalize(item["authors"][0]).split() if item["authors"] else []
            if (len(title) >= 18 and f" {title} " in raw and first_author
                    and f" {first_author[-1]} " in raw and item["year"]
                    and f" {item['year']} " in raw):
                hits[item["doi"]] = item
        if len(hits) == 1:
            return next(iter(hits.values())), 0.93
        return None

    def identify(self, paper):
        if paper["openalex"]:
            return paper["openalex"]
        if paper["doi"]:
            item = self.get("OpenAlex", "/works/https://doi.org/" + quote(paper["doi"], safe="/"))
            return work_id(item.get("id")) if item else None
        result = self.get("OpenAlex", "/works", {"search": paper["title"], "per_page": 5})
        matches = []
        for item in (result or {}).get("results", []):
            work = openalex(item)
            if not work or similarity(work["title"], paper["title"]) < 0.97:
                continue
            if paper["year"] and work["year"] != paper["year"]:
                continue
            if paper["authors"] and work["authors"]:
                if normalize(paper["authors"][0]).split()[-1:] != normalize(work["authors"][0]).split()[-1:]:
                    continue
            elif not paper["year"]:
                continue
            matches.append(work["openalex"])
        return matches[0] if len(matches) == 1 else None

    def list_openalex(self, params):
        result = self.get("OpenAlex", "/works", params)
        return [work for item in (result or {}).get("results", []) if (work := openalex(item))]
