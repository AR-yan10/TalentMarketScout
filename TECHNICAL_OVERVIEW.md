# Talent Market Scout — Technical Overview

## Architecture

Talent Market Scout uses FastAPI to serve a lightweight web interface and research API. Its workflow is a LangGraph `StateGraph` with a typed `AgentState` that carries the hiring request, clarification answers, search plan, postings, analysis, and final brief. Explicit state and nodes make the workflow easier to inspect, test, and resume than a single long-running agent prompt.

The graph clarifies incomplete requests, prepares a search plan, fetches and deduplicates listings, analyzes them, and produces a Pydantic-validated brief. Searches target 50 postings and can broaden up to twice. LangGraph can fan out listing analysis in batches of no more than 200. Core metrics are calculated from the returned listings; model-assisted writing is optional. A direct workflow fallback is available if LangGraph cannot load.

## Human-in-the-loop

For a vague role or location, the graph pauses with a clarification question. The API returns the question and a session ID. After the user answers, the app resumes the same graph thread with `Command(resume=...)`.

Before listings are fetched, the app pauses again so the user can review or edit the search plan, including role, location, title variants, date window, and target count. This avoids silently researching the wrong market. The checkpointer and pending sessions are in memory, so a server restart can lose an in-progress session.

## Failure modes and limitations

Results depend on provider coverage and listing quality. Without Adzuna credentials, the app uses Arbeitnow, whose public feed mainly covers Germany and Europe, with a UK feed. Searches in markets such as India may return no listings; that is a coverage gap, not evidence that no jobs exist. Listings can also be stale, incomplete, or duplicated.

Salary analysis counts only pay explicitly marked as annual and in the selected currency, so salary evidence can be sparse. A language model may misinterpret listing text or produce imperfect narrative. Pydantic validates the brief's structure, while key metrics are computed from listings; neither guarantees every narrative statement is correct. Provider timeouts, rate limits, or invalid responses can stop a search.

## What’s next

I would add broader, permitted job-data sources and clearer zero-result guidance; persist sessions so research can survive restarts; and improve automated tests for provider failures and deployment behavior. Before wider public use, I would also add authentication, rate limiting, monitoring, and stronger evaluation of generated summaries.
