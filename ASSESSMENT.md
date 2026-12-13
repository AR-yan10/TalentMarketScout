# Talent Market Scout assessment notes

## Workflow and components

The app's LangGraph implementation is in `backend/app/graph.py`. It compiles a `StateGraph` with a `MemorySaver` checkpointer and routes intake and clarification with conditional edges, then fetches postings, broadens the search at most twice, analyzes, and generates a brief.

`backend/app/state.py` defines the graph state:

- `role`, `location`, `country`, `seniority`, `workplace`, and `currency` store the hiring request and selected market constraints.
- `clarification_fields`, `questions_asked`, `user_answers`, and `assumptions` record the human-in-the-loop conversation.
- `search_plan` stores title variants, country, date window, and target count.
- `postings` contains normalized and deduplicated job records; `retries` tracks broadened searches.
- `analysis` stores deterministic volume, recency, employer, salary, and skill metrics.
- `final_brief` stores the Pydantic-validated output.

`backend/app/nodes.py` contains the graph nodes and decisions. `clarify_node` pauses with `interrupt()`; the API resumes the same `thread_id` with `Command(resume=...)`. The `search_jobs` LangChain `@tool` in `backend/app/tools.py` calls the Adzuna or public-feed adapter in `backend/app/job_sources.py`.

The brief schema in `backend/app/schemas.py` enforces one of the three allowed hiring outlook labels and confidence values (`High`, `Medium`, `Low`). `backend/app/reporting.py` computes exact metrics and applies these confidence thresholds: High requires at least 30 postings and 20 supporting records; Medium requires at least 10 postings and 5 supporting records; all thinner evidence is Low. Salary statistics exclude missing/unknown pay periods, non-annual periods, and mismatched currencies instead of assuming or converting them.

When `OPENAI_API_KEY` is configured, `backend/app/briefing.py` sends postings to the model in batches of no more than 200 and requests the brief through the Pydantic structured-output schema. Deterministic metrics, confidence counts, outlook, recommendations, and run notes remain grounded in the listing calculations. Without the LLM key, the app still produces the validated deterministic brief.

## Search and edge cases

- The initial search uses a 60-day window where the provider supports it; broadening removes that limit.
- Search results are deduplicated and broadened up to two times when fewer than 50 postings are found.
- Empty results still produce an explicit thin-evidence brief and run notes.
- Salary analysis only includes explicitly annual postings in the selected currency.
- The public-feed adapter does not scrape job-board pages. It primarily covers Germany/Europe and the UK; commercial use requires provider permission.
- API timeouts, HTTP errors, rate limits, and invalid provider responses surface as API errors rather than successful empty reports.

## Live sample runs

These are captured live Adzuna results; the JSON includes the brief and aggregate metrics, not the full listing descriptions.

- Clear request: [JSON](./samples/clear-request.json) · [Markdown](./samples/clear-request.md)
- Clarified request: [JSON](./samples/clarified-request.json) · [Markdown](./samples/clarified-request.md)

## Verification

Run the focused automated checks from the project root:

```powershell
Set-Location backend
..\venv\Scripts\python.exe -m unittest discover -s tests -v
```

For a live API search after starting the server, use the browser form and verify that the result shows its source, posting count, insights, confidence, outlook reason, run notes, and working JSON/Markdown downloads.

## Platform verification note

A standalone Python import probe reported that Application Control blocked the `meteorjson` native dependency. The currently running Uvicorn process repeatedly reports `graph_available: true`; a live API test completed two clarification pauses, resumed the same session twice, and returned an Adzuna brief. Use the documented Uvicorn launch command and check `/api/health` on the target machine. If it reports false, live search still has a direct fallback, but that fallback does not satisfy the persisted LangGraph pause/resume requirement. Do not disable or work around Application Control.
