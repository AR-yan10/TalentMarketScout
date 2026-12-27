# Scout — Talent Market Intelligence

Scout turns a hiring request into a concise market brief using current job listings. It summarizes posting volume, recent activity, employer counts, common skills, and salary signals when listings disclose comparable pay. You can review or edit the proposed search before Scout fetches results, and answer a clarification question when a request is too broad.

## Live demo

Try Scout at [talentmarketscout-2.onrender.com](https://talentmarketscout-2.onrender.com/).

![Scout home page](screenshots/home-page.png)


## What it does

- Searches Adzuna when API credentials are configured; otherwise uses Arbeitnow's public job feed.
- Pauses to clarify broad roles or locations, then asks you to review the search plan.
- Produces a structured brief with evidence counts, confidence, hiring outlook, recommendations, and run notes.
- Exports completed briefs as JSON or Markdown.
- Includes a sample preview in the web interface.

## Run locally

### Requirements

- Python 3.11 or newer
- Internet access for installing packages and retrieving live job listings

### Windows (PowerShell)

Follow these steps in order:

1. Install Python 3.11 or newer. During installation, enable the Python launcher if the installer offers that option.
2. Open PowerShell and change to the project folder. Replace the example path with the folder where you downloaded or extracted Scout:

   ```powershell
   cd "C:\path\to\TalentMarketScout"
   ```

3. Create a virtual environment:

   ```powershell
   py -3 -m venv .venv
   ```

4. Install Scout's dependencies:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install --upgrade pip
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

5. Start the web app:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --reload
   ```

6. Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. Keep PowerShell open while you use Scout.
7. When finished, return to PowerShell and press `Ctrl+C` to stop the server.

If PowerShell says `py` is not recognized, install Python from [python.org](https://www.python.org/downloads/) and reopen PowerShell.

### macOS or Linux

Follow these steps in order:

1. Install Python 3.11 or newer.
2. Open Terminal and change to the project folder. Replace the example path with the folder where you downloaded or extracted Scout:

   ```sh
   cd "/path/to/TalentMarketScout"
   ```

3. Create a virtual environment:

   ```sh
   python3 -m venv .venv
   ```

4. Install Scout's dependencies:

   ```sh
   .venv/bin/python -m pip install --upgrade pip
   .venv/bin/python -m pip install -r requirements.txt
   ```

5. Start the web app:

   ```sh
   .venv/bin/python -m uvicorn main:app --app-dir backend --reload
   ```

6. Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. Keep Terminal open while you use Scout.
7. When finished, return to Terminal and press `Ctrl+C` to stop the server.

No API key is required to start the app. Without Adzuna credentials, the public feed is used. It primarily covers Germany and Europe; UK searches use Arbeitnow UK, so other markets may have few or no matches.

## Optional API configuration

For broader job-market coverage, obtain Adzuna API credentials and create a private settings file:

1. Copy `backend/.env.example` to `backend/.env`.
2. Add your Adzuna app ID and key to `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`.
3. Restart the server.

An optional language-model key enables model-assisted brief writing. Add a Gemini or OpenAI key to `backend/.env` and set `LLM_PROVIDER` to `gemini` or `openai`, respectively. Without a language-model key, Scout still produces a deterministic, evidence-based brief.

Never put credentials in source files or sample outputs. The `.gitignore` excludes local `.env` files; only `.env.example` is meant to be shared. If a key has been exposed, revoke it with its provider and create a replacement.

## Check the app

After starting the server, open `http://127.0.0.1:8000/api/health` to see whether the app and optional integrations are available. The API schema is at `http://127.0.0.1:8000/docs`.

Run the automated tests from the project root:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

For macOS or Linux, use the same commands after entering `backend`, replacing the Python executable with `../.venv/bin/python`.

## Example runs

The `samples/` folder contains captured run results. Each run includes the final brief in both JSON and Markdown; the clarified run also records the questions and answers.

- Clear request: [JSON](samples/clear-request.json) · [Markdown](samples/clear-request.md) — “Software Engineer, Seattle”; no clarification questions.
- Ambiguous request: [JSON](samples/clarified-request.json) · [Markdown](samples/clarified-request.md) — “Engineer”; Scout asked what kind of engineer and which market, then recorded the answers.

These are snapshots from a live Adzuna search, not guaranteed current market data. See [ASSESSMENT.md](ASSESSMENT.md) for workflow notes and more detail about evidence thresholds.

## Architecture

```mermaid
flowchart TD
    Browser[Browser] --> API[FastAPI]
    API --> Intake[Clarify request]
    Intake --> Plan[Review search plan]
    Plan --> Jobs[Job listing provider]
    Jobs --> Analysis[Compute market metrics]
    Analysis --> Brief[Validate and format brief]
    Brief --> Browser
```

FastAPI serves the frontend and API. The research workflow uses LangGraph when its dependencies load; a direct fallback is available otherwise. Market statistics are calculated from the returned listings, and the final brief is validated against a Pydantic schema.

## Known limitations and deployment notes

- Job-board coverage, listing freshness, and salary disclosures depend on the selected data provider. The public feed is not a substitute for broad commercial coverage.
- Salary statistics include only explicitly annual pay in the selected currency. Scout does not estimate or convert undisclosed, hourly, or differently denominated salaries.
- A new search may return a different result set; the sample files are illustrative snapshots.
- Pending sessions and currency preferences are held in memory and are not durable across server restarts. Deploying multiple app instances may interrupt a user's in-progress research.
- The app does not currently provide user authentication, persistent storage, or production rate limiting. Add those controls and configure HTTPS before exposing a deployment to untrusted users.
- For a hosted Linux deployment, use a process command such as `python -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port $PORT` and configure provider credentials as platform-managed environment variables, not as committed files.
