import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.demo import demo_pdf
from backend.main import create_app
from backend.providers import Metadata


class AtlasTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temporary)
        app = create_app(self.root)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.app = app
        self.http = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ))

    async def project(self):
        response = await self.http.post("/api/projects", json={
            "name": "Optimizer research", "question": "How do SQL rewrites preserve bag semantics?",
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    async def upload(self, project, index, target=None):
        response = await self.http.post(f"/api/projects/{project}/papers",
                                       files={"file": ("paper.pdf", demo_pdf(index), "application/pdf")},
                                       data={"paper_id": target} if target else None)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    async def test_local_corpus_resolution_and_evidence(self):
        project = await self.project()
        seed = (await self.upload(project, 0))["paper"]
        reference = (await self.upload(project, 1))["paper"]
        third = (await self.upload(project, 2))["paper"]
        self.assertTrue((await self.upload(project, 0))["duplicate"])
        self.assertEqual(len(list((self.root / "papers").glob("*.pdf"))), 3)
        path = f"/api/projects/{project}"
        graph = (await self.http.get(path + "/graph/citations")).json()
        self.assertEqual(len(graph["nodes"]), 3)
        self.assertEqual({(edge["source"], edge["target"]) for edge in graph["edges"]},
                         {(seed["id"], reference["id"]), (seed["id"], third["id"])})
        self.assertTrue(graph["edges"][0]["provenance"][0]["evidence"])
        self.assertEqual(graph, (await self.http.get(path + "/graph/citations")).json())
        for _ in range(2):
            result = await self.http.post(path + "/research", json={"depth": 1})
            self.assertEqual(result.status_code, 202, result.text)
        runs = (await self.http.get(path + "/runs")).json()
        self.assertEqual([(r["status"], r["progress"]["analyzed"], r["progress"]["requests"]) for r in runs],
                         [("complete", 0, 0), ("complete", 3, 0)])
        claims = (await self.http.get(path + "/claims")).json()["claims"]
        self.assertTrue(claims)
        match = next(c for c in claims if c["paper_id"] == seed["id"])
        self.assertEqual(match["page"], 1)
        self.assertEqual(match["method"], "Extractive")
        result = (await self.http.post(path + "/answer", json={"query": "bag semantics"})).json()
        self.assertTrue(result["evidence"])
        self.assertEqual(result["mode"], "Extractive search")
        report = await self.http.get(path + "/export/md")
        self.assertIn("PDF page 1", report.text)

    async def test_pdf_version_and_claim_scope(self):
        project, other = await self.project(), await self.project()
        before = (await self.upload(project, 0))["paper"]
        paper_id = before["id"]
        detail = (await self.http.get(f"/api/papers/{paper_id}")).json()
        passage = detail["passages"][-1]
        body = {"passage_id": passage["id"], "kind": "Assumption", "content": "Evidence check", "quote": passage["text"]}
        self.assertEqual((await self.http.post(f"/api/projects/{other}/claims", json=body)).status_code, 404)
        self.assertEqual((await self.http.post(f"/api/projects/{project}/claims",
                                              json={**body, "quote": "fabricated quote"})).status_code, 422)
        self.assertEqual((await self.http.post(f"/api/projects/{project}/claims", json=body)).status_code, 201)
        after = (await self.upload(project, 3, paper_id))["paper"]
        self.assertEqual(after["id"], paper_id)
        self.assertNotEqual(after["active_file"], before["active_file"])
        original = await self.http.get(f"/api/papers/{paper_id}/file", params={"version": before["active_file"]})
        self.assertEqual(original.content, demo_pdf(0))
        claims = (await self.http.get(f"/api/projects/{project}/claims")).json()
        self.assertEqual(claims["claims"][0]["file_id"], before["active_file"])
        self.assertEqual(claims["shortlist"], [claims["claims"][0]["id"]])
        self.assertEqual((await self.http.get(f"/api/papers/{paper_id}/file", params={"version": "../atlas.sqlite3"})).status_code, 404)

    async def test_findings_shortlist_and_review(self):
        sample = await self.http.post("/api/demo")
        prefix = f"/api/projects/{sample.json()['id']}"
        data = (await self.http.get(prefix + "/claims")).json()
        selected = [claim for claim in data["claims"] if claim["id"] in data["shortlist"]]
        self.assertTrue(any("changes the result when the inner column contains nulls" in
                            " ".join(item["quote"].split()) for item in selected))
        self.assertTrue(any("bag union and projection" in " ".join(item["quote"].split()) for item in selected))
        boilerplate = next(claim for claim in data["claims"] if "prototype" in claim["content"])
        self.assertNotIn(boilerplate["id"], data["shortlist"])

        # Simulate an overlapping extract from an earlier research run.
        original = next(claim for claim in selected if "rewrite preserves query equivalence" in claim["content"])
        with self.app.state.store.connect(write=True) as db:
            db.execute("""
                INSERT INTO claims(id,passage_id,kind,content,quote,quote_start,method,version)
                SELECT 'duplicate',passage_id,kind,content,quote,quote_start,method,'test-duplicate'
                FROM claims WHERE id=?
            """, (original["id"],))
        data = (await self.http.get(prefix + "/claims")).json()
        self.assertEqual(len({original["id"], "duplicate"} & set(data["shortlist"])), 1)

        path = prefix + "/claims/" + boilerplate["id"]
        kept = await self.http.patch(path, json={"state": "kept"})
        self.assertEqual(kept.status_code, 200)
        self.assertIn(boilerplate["id"], (await self.http.get(prefix + "/claims")).json()["shortlist"])
        self.assertIn(boilerplate["content"], (await self.http.get(prefix + "/export/md")).text)
        hidden = await self.http.patch(path, json={"state": "hidden"})
        self.assertEqual(hidden.status_code, 200)
        self.assertNotIn(boilerplate["id"], (await self.http.get(prefix + "/claims")).json()["shortlist"])
        self.assertNotIn(boilerplate["content"], (await self.http.get(prefix + "/export/md")).text)
        self.assertEqual((await self.http.patch(path, json={"state": "auto"})).status_code, 200)
        data = (await self.http.get(prefix + "/claims")).json()
        self.assertEqual(next(claim for claim in data["claims"] if claim["id"] == boilerplate["id"])["review"], "auto")

        change = await self.http.patch(prefix, json={"name": "Changed focus", "question": "How do cache invalidation protocols recover from crashes?"})
        self.assertEqual(change.status_code, 200)
        self.assertEqual((await self.http.get(prefix + "/claims")).json()["shortlist"], [])

    async def test_reading_order_and_topic_sources(self):
        project = (await self.http.post("/api/demo")).json()["id"]
        with self.app.state.store.connect(write=True) as db:
            db.execute("""
                INSERT INTO papers(id,project_id,title,source,reason)
                VALUES('metadata-survey',?,'SQL query rewrite survey','Test','Metadata only')
            """, (project,))
            db.execute("""
                INSERT INTO citations(source_id,target_id,origin)
                SELECT later.id, earlier.id,'Test citation'
                FROM papers later,papers earlier
                WHERE later.project_id=? AND earlier.project_id=?
                  AND later.title='Verifying SQL query rewrites' AND earlier.id='metadata-survey'
            """, (project, project))
        response = await self.http.get(f"/api/projects/{project}/reading-order")
        self.assertEqual(response.status_code, 200, response.text)
        plan = response.json()
        self.assertTrue(plan["has_question_matches"])
        entries = plan["entries"]
        titles = [item["paper"]["title"] for item in entries]
        self.assertLess(titles.index("An algebra for duplicate-aware queries"), titles.index("A semantics of SQL bags"))
        self.assertLess(titles.index("A semantics of SQL bags"), titles.index("Verifying SQL query rewrites"))
        self.assertEqual(entries[-1]["role"], "find_text")
        self.assertEqual(entries[-1]["paper"]["id"], "metadata-survey")
        self.assertIsNone(entries[-1]["source"])
        self.assertEqual(len({item["paper"]["id"] for item in entries}), len(entries))

        joins = next(item for item in entries if item["paper"]["title"] == "Preserving three-valued logic in joins")
        work = (await self.http.get(f"/api/papers/{joins['paper']['id']}")).json()
        topic = next(item for item in work["topics"] if item["label"].casefold() == "mark joins")
        self.assertEqual(topic["file_id"], work["active_file"])
        self.assertEqual(topic["page"], 1)
        self.assertIn("mark joins", topic["quote"].casefold())
        metadata = (await self.http.get("/api/papers/metadata-survey")).json()
        self.assertTrue(metadata["topics"])
        self.assertTrue(all(item["source"] == "title" and item["page"] is None for item in metadata["topics"]))

    async def test_bounded_online_discovery_and_cache(self):
        project = await self.project()
        await self.upload(project, 0)
        received = []

        def respond(request):
            received.append(request)
            works = [{"id": f"https://openalex.org/W{i}", "display_name": f"SQL bags {i}",
                      "publication_year": 2021, "cited_by_count": i} for i in range(1, 4)]
            return httpx.Response(200, json={"results": works})

        create_client = httpx.Client
        with patch("backend.providers.httpx.Client", side_effect=lambda **kwargs:
                   create_client(transport=httpx.MockTransport(respond), **kwargs)):
            for _ in range(2):
                response = await self.http.post(f"/api/projects/{project}/research", json={
                    "online": True, "discover": True, "depth": 0, "max_papers": 2, "extract": "none",
                })
                self.assertEqual(response.status_code, 202)
            with Metadata(self.app.state.store) as provider:
                self.assertTrue(provider.list_openalex({"search": "How do SQL rewrites preserve bag semantics?", "per_page": 2}))
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].url.host, "api.openalex.org")
        graph = (await self.http.get(f"/api/projects/{project}/graph/citations")).json()
        self.assertEqual(len(graph["nodes"]), 2)
        self.assertEqual(graph["nodes"][1]["availability"], "metadata_only")
        runs = (await self.http.get(f"/api/projects/{project}/runs")).json()
        self.assertEqual([r["progress"]["added"] for r in runs], [0, 1])
        self.assertEqual([r["progress"]["requests"] for r in runs], [0, 1])

    async def test_citation_direction_and_doi_import(self):
        project = await self.project()
        doi = "10.1234/atlas-test"

        def respond(request):
            if request.url.host == "api.crossref.org":
                return httpx.Response(200, json={"message": {"DOI": doi, "title": ["The imported work"]}})
            if request.url.path.startswith("/works/https://doi.org/"):
                return httpx.Response(200, json={"id": "https://openalex.org/W42"})
            filt = request.url.params.get("filter")
            work = {
                "cited_by:W42": ("W10", "Earlier foundation"),
                "cites:W42": ("W50", "Later citation"),
            }[filt]
            return httpx.Response(200, json={"results": [
                {"id": f"https://openalex.org/{work[0]}", "display_name": work[1]},
            ]})

        original = httpx.Client
        prefix = f"/api/projects/{project}"
        with patch("backend.providers.httpx.Client",
                   side_effect=lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs)):
            added = await self.http.post(prefix + "/papers/doi", json={"doi": f"https://doi.org/{doi}"})
            self.assertEqual(added.status_code, 201, added.text)
            self.assertTrue(added.json()["seed"])
            result = await self.http.post(prefix + "/research", json={"online": True, "citing": True})
            self.assertEqual(result.status_code, 202, result.text)
        graph = (await self.http.get(prefix + "/graph/citations")).json()
        titles = {paper["id"]: paper["title"] for paper in graph["nodes"]}
        self.assertEqual({(titles[e["source"]], titles[e["target"]]) for e in graph["edges"]},
                         {("The imported work", "Earlier foundation"), ("Later citation", "The imported work")})
        self.assertEqual((await self.http.get(prefix + "/runs")).json()[0]["status"], "complete")

    async def test_reject_browser_writes_from_external_origin(self):
        response = await self.http.post("/api/projects", headers={"Origin": "https://example.org"},
                                        json={"name": "External", "question": "Rejected?"})
        self.assertEqual(response.status_code, 403)
        response = await self.http.get("/api/health", headers={"Host": "external.example"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual((await self.http.get("/api/projects")).json(), [])
