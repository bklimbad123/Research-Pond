# Research Pond

Research Pond maps a local library of academic papers. Start with a question, add PDFs, inspect what they cite, and trace findings back to an exact passage and PDF page.

## Run the project

1. Install Python 3.11 or newer with SQLite FTS5 support, and Node.js 20.19+ on the 20.x line or 22.12+ on newer lines.
2. Open a terminal and change to the application directory (the directory containing this `README.md`).
3. Set up the Python environment and frontend dependencies. This downloads packages from the Python and npm registries:

   ```bash
   ./scripts/setup.sh
   ```

4. Start the app:

   ```bash
   ./research-atlas start
   ```

5. Open [http://127.0.0.1:8765](http://127.0.0.1:8765) in your browser. Select **Open sample project** to explore seven synthetic papers, or **New project** to start with your own PDFs.
6. To stop the server, press `Ctrl+C` in the terminal where it is running.

The app runs locally from this directory without Git, a repository host, an account, or a hosted database.

**Settings → Appearance** lets you combine Light, Dark, or System with Pond Current, Blue Slate, Iris, or Sandstone. The settings apply to every project in the current browser.

## Research workflow

1. **Add papers.** Choose one or more PDFs. The app stores the original bytes by SHA-256, extracts text and bibliography entries, and links references that match papers in the project. You can also explicitly look up a DOI and attach its PDF later.
2. **Inspect the citation map.** Select a paper or citation to view its source. Use **References** to link unresolved entries to other papers in the project. Use **Notes** to save notes and topic tags. Tags populate the topic map and timeline filter.
3. **Run research.** Set citation depth and paper limits. Runs can follow references, find citing papers, search independently, and extract candidate findings. You can retry incomplete runs. The app reuses cached lookups and skips repeated analysis of unchanged files.
4. **Check the evidence.** Key findings shows a short list of concrete statements selected against the project question. Each links to the exact stored passage and PDF version. Use Review candidates to keep a useful passage the automatic rules missed or restore a hidden finding. Save an interpretation from a paper’s **Evidence** tab or connect findings with a labeled relationship. **Search** retrieves passages and can highlight their papers on the map.
5. **Export.** Download a Markdown report, JSON project and citation data, or the CSV paper library.

Open **Reading order** for a suggested route through the project. It ranks papers using matches to the research question and places relevant cited foundations before the papers that cite them. Papers without an available PDF appear separately. Open any paper to see **Key topics**, with source excerpts and page links where available. Both features work offline and use the text already available to the app.

## Local data and optional services

- The server binds to `127.0.0.1`. The default data directory is `~/.research-atlas`. Set `ATLAS_DATA_DIR` before starting to use a different directory outside the app source. Use `ATLAS_PORT` to change the port or `ATLAS_PYTHON` to select a Python executable for setup.
- Network access for research is off by default. **Enable Crossref and OpenAlex lookups** or explicitly submit a DOI to send citation strings, titles, DOIs, or search queries to those providers. PDFs are stored locally. Set `ATLAS_OPENALEX_KEY` in the environment if more OpenAlex API capacity is needed. Successful metadata lookups and DOI misses are cached for 30 days. Provider limits can yield partial runs with a retry option. [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) · [OpenAlex authentication](https://help.openalex.org/api/authentication/)
- **Extract candidate passages** works offline using sentence cues. To enable model extraction and cited synthesis, run Ollama locally on port 11434 with an installed local model and set `ATLAS_OLLAMA_MODEL` to that model’s name before starting. The research backend sends selected excerpts to Ollama only when this mode is selected. The graph reads persisted records and uses deterministic layouts. [Ollama generate endpoint](https://docs.ollama.com/api/generate)
- To back up a workspace, stop the server and copy the data directory, including the SQLite files and the `papers/` directory. Restore by pointing `ATLAS_DATA_DIR` at the copy.

## Current limits

PDF text extraction works on text PDFs. Scanned PDFs can be stored and opened, but this version does not perform OCR. Bibliography parsing handles common numbered and author/year formats; check unresolved entries or ambiguous layouts manually. A paper may have full text, an abstract only, or metadata only. Provider searches add metadata and an open access link when available. To analyze the full text, attach the PDF.

Discovery takes a bounded first page from each provider query and accepts at most the configured number of papers in a project through a run. Graphs show up to 120 papers at once. Use filters or the library to reach the rest. Finding selection uses local text rules and can miss relevant statements that use different terminology. Kept findings stay on the shortlist, and Markdown reports use the shortlist. Verify findings and model answers against the cited pages.

## Verification

```bash
.venv/bin/python -m unittest discover -s tests -v
npm --prefix frontend run build
```

The tests use synthetic PDFs and temporary databases. Provider response fixtures exercise citation direction, lookup caching, and paper limits without network calls.
