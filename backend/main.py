from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import (
    ADZUNA_CONFIGURED,
    FRONTEND_DIR,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    LLM_PROVIDER,
    OPENAI_API_KEY,
    OPENAI_MODEL,
)
from app.briefing import create_structured_brief
from app.job_sources import search_jobs_data
from app.preferences import get_currency_preference, save_currency_preference
from app.reporting import analyze_postings
from app.schemas import ResearchRequest, ResumeRequest

app = FastAPI(title="Scout Market Intelligence")
app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")
_SESSION_TTL_SECONDS = 1800
_pending_research: dict[str, dict[str, object]] = {}
_pending_research_lock = Lock()
_GENERIC_ROLES = {
    "engineer", "developer", "analyst", "designer", "manager", "consultant",
    "recruiter", "sales", "marketing", "administrator", "scientist",
}
_BROAD_LOCATIONS = {"texas", "california", "florida", "new york state"}
_ROLE_VARIANTS = {
    "engineer": ["software engineer", "civil engineer", "mechanical engineer"],
    "developer": ["software developer", "application developer"],
    "analyst": ["data analyst", "business analyst"],
}
_COUNTRY_CURRENCY = {
    "us": "USD", "gb": "GBP", "ca": "CAD", "au": "AUD",
    "de": "EUR", "fr": "EUR", "in": "INR",
}
_TARGET_POSTINGS = 50


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, object]:
    try:
        from app.graph import graph as _graph

        graph_available = _graph is not None
        graph_note = ""
    except ImportError as exc:
        graph_available = False
        graph_note = (
            "Application Control blocks a native dependency required by LangGraph."
            if "Application Control policy" in str(exc)
            else f"LangGraph dependency import failed ({type(exc).__name__})."
        )
    return {
        "status": "ok",
        "adzuna_configured": ADZUNA_CONFIGURED,
        "provider": "Adzuna" if ADZUNA_CONFIGURED else "Arbeitnow public API",
        "llm_provider": LLM_PROVIDER,
        "llm_configured": (
            bool(GEMINI_API_KEY)
            if LLM_PROVIDER == "gemini"
            else bool(OPENAI_API_KEY)
        ),
        "llm_model": (
            GEMINI_MODEL
            if LLM_PROVIDER == "gemini" and GEMINI_API_KEY
            else OPENAI_MODEL
            if LLM_PROVIDER == "openai" and OPENAI_API_KEY
            else None
        ),
        "graph_available": graph_available,
        "workflow_mode": "LangGraph StateGraph" if graph_available else "direct web fallback",
        "graph_note": graph_note,
        "provider_note": (
            "The public feed primarily covers Germany and Europe; UK uses Arbeitnow UK."
            if not ADZUNA_CONFIGURED
            else ""
        ),
    }


def _clarification_fields(request: ResearchRequest) -> list[str]:
    fields: list[str] = []
    if request.role.casefold() in _GENERIC_ROLES:
        fields.append("role")
    if not request.location or request.location.casefold() in _BROAD_LOCATIONS:
        fields.append("location")
    return fields[:3]


def _question_for(field: str, role: str, location: str) -> str:
    if field == "role":
        if role.casefold() == "engineer":
            return "What kind of engineer do you mean (software, civil, mechanical, or another specialty)?"
        return f"What kind of {role} role do you mean?"
    if location.casefold() in _BROAD_LOCATIONS:
        return f"Which city or metro area in {location} should we focus on?"
    return "Which city, region, or remote market should we focus on?"


def _remember_session(
    session_id: str,
    request: ResearchRequest,
    fields: list[str],
    mode: str = "direct",
) -> dict[str, object]:
    session: dict[str, object] = {
        "created_at": monotonic(),
        "role": request.role,
        "location": request.location or "",
        "country": request.country,
        "seniority": request.seniority or "",
        "workplace": request.workplace,
        "currency": request.currency or _COUNTRY_CURRENCY[request.country],
        "preference_id": str(request.preference_id) if request.preference_id else None,
        "clarification_fields": fields,
        "questions_asked": [],
        "answers": {},
        "assumptions": [],
        "retries": 0,
        "mode": mode,
        "current_field": fields[0] if fields else "",
        "current_interrupt_kind": "clarification" if fields else "search_plan_approval",
        "search_plan": {},
    }
    with _pending_research_lock:
        expired = [
            key
            for key, value in _pending_research.items()
            if monotonic() - float(value["created_at"]) > _SESSION_TTL_SECONDS
        ]
        for key in expired:
            del _pending_research[key]
        _pending_research[session_id] = session
    return session


@app.get("/api/preferences/{preference_id}")
def read_preferences(preference_id: UUID) -> dict[str, str | None]:
    return {"currency": get_currency_preference(str(preference_id))}


def _ask_next_question(
    session_id: str,
    session: dict[str, object],
) -> dict[str, object]:
    fields = session["clarification_fields"]
    if not isinstance(fields, list) or not fields:
        raise ValueError("No clarification questions remain.")
    field = str(fields[0])
    question = _question_for(field, str(session["role"]), str(session["location"]))
    questions = session["questions_asked"]
    if isinstance(questions, list):
        questions.append(question)
    return {
        "status": "needs_clarification",
        "session_id": session_id,
        "question": question,
        "field": field,
    }


def _ask_search_plan_approval(
    session_id: str,
    session: dict[str, object],
) -> dict[str, object]:
    role = str(session["role"])
    location = str(session["location"])
    country = str(session["country"])
    seniority = str(session["seniority"])
    workplace = str(session["workplace"])
    variants = [role]
    if seniority:
        variants.append(f"{role} {seniority}")
    plan = {
        "role": role,
        "location": location,
        "country": country,
        "seniority": seniority,
        "workplace": workplace,
        "currency": str(session["currency"]),
        "title_variants": list(dict.fromkeys(variants)),
        "posted_within_days": 60,
        "target_count": _TARGET_POSTINGS,
        "results_per_page": 50,
    }
    session["search_plan"] = plan
    session["current_interrupt_kind"] = "search_plan_approval"
    return {
        "status": "needs_search_plan_approval",
        "session_id": session_id,
        "question": "Approve this search plan before I gather job listings?",
        "search_plan": plan,
    }


def _dedupe_key(posting: dict[str, object]) -> str:
    posting_id = posting.get("id")
    url = posting.get("redirect_url")
    company = posting.get("company")
    company_name = company.get("display_name", "") if isinstance(company, dict) else ""
    location = posting.get("location")
    location_name = location.get("display_name", "") if isinstance(location, dict) else ""
    return str(
        posting_id
        or url
        or "|".join(
            (
                str(posting.get("title", "")).casefold(),
                str(company_name).casefold(),
                str(location_name).casefold(),
            )
        )
    )


def _search_variants(
    role: str,
    seniority: str,
    retry: int,
) -> list[str]:
    variants = [role]
    if seniority:
        variants.insert(0, f"{role} {seniority}")
    if retry >= 1 and role.casefold() in _ROLE_VARIANTS:
        variants.extend(_ROLE_VARIANTS[role.casefold()])
    if retry >= 2:
        words = role.split()
        if len(words) > 1:
            variants.append(" ".join(words[:-1]))
    return list(dict.fromkeys(variants))


def _run_direct_research(session: dict[str, object], session_id: str) -> dict[str, object]:
    plan = session.get("search_plan")
    if not isinstance(plan, dict) or not plan:
        raise HTTPException(status_code=409, detail="The search plan is missing; start a new search.")
    role = str(plan["role"])
    location = str(plan["location"])
    country = str(plan["country"])
    seniority = str(plan["seniority"])
    target = int(plan["target_count"])
    postings_by_key: dict[str, dict[str, object]] = {}
    retry_count = 0

    while True:
        variants = list(plan["title_variants"])
        if retry_count:
            variants.extend(_search_variants(role, seniority, retry_count)[1:])
        variants = list(dict.fromkeys(variants))

        def fetch_variant(variant: str) -> list[dict[str, object]]:
            return search_jobs_data(
                role=variant,
                location=location,
                country=country,
                page=1,
                results_per_page=50,
                posted_within_days=(
                    plan["posted_within_days"] if retry_count == 0 else None
                ),
                workplace=str(plan["workplace"]),
            )

        try:
            first_results = fetch_variant(variants[0])
            for posting in first_results:
                postings_by_key.setdefault(_dedupe_key(posting), posting)
            remaining_results: list[list[dict[str, object]]] = []
            if len(postings_by_key) < target and len(variants) > 1:
                with ThreadPoolExecutor(max_workers=min(2, len(variants) - 1)) as executor:
                    remaining_results = list(executor.map(fetch_variant, variants[1:]))
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            if status_code == 429:
                detail = "The job provider rate-limited this search. Wait briefly and try again."
            else:
                detail = f"The job provider returned HTTP {status_code}. Try again later."
            raise HTTPException(status_code=502, detail=detail) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Could not reach the job provider ({type(exc).__name__}).",
            ) from exc
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        for results in remaining_results:
            for posting in results:
                postings_by_key.setdefault(_dedupe_key(posting), posting)

        if len(postings_by_key) >= target or retry_count >= 2:
            break
        retry_count += 1

    postings = list(postings_by_key.values())
    currency = str(plan["currency"])
    analysis = analyze_postings(postings, country, currency)
    source = "Adzuna" if ADZUNA_CONFIGURED else "Arbeitnow public API"
    analysis.update(
        {
            "source": source,
            "currency": currency,
            "role": role,
            "location": location,
            "source_url": (
                "https://www.adzuna.com/"
                if ADZUNA_CONFIGURED
                else "https://www.arbeitnow.co.uk/api/job-board-api"
                if country == "gb"
                else "https://www.arbeitnow.com/api/job-board-api"
            ),
            "coverage_note": (
                "Salary statistics include only postings explicitly marked annual and "
                "in the selected currency; postings without an explicit period are excluded."
                if ADZUNA_CONFIGURED
                else "The free feed primarily covers Germany and Europe; it may return few or no matches elsewhere."
            ),
            "retried": retry_count,
            "date_range_days": plan["posted_within_days"] if retry_count == 0 else None,
            "target_count": target,
            "seniority": seniority,
            "workplace": session["workplace"],
        }
    )
    brief = create_structured_brief(
        role,
        location,
        analysis,
        postings,
        source,
        questions_asked=session["questions_asked"],
        answers_given=session["answers"],
        assumptions=session["assumptions"],
        retry_count=retry_count,
        target_count=target,
    )
    return {
        "status": "complete",
        "session_id": session_id,
        "brief": brief,
        "metrics": analysis,
        "postings": postings,
    }


def _try_graph_research(
    request: ResearchRequest,
    session_id: str,
    fields: list[str],
) -> dict[str, object] | None:
    try:
        from app.graph import graph
    except ImportError as exc:
        if "Application Control policy" in str(exc):
            return None
        raise HTTPException(
            status_code=503,
            detail=f"LangGraph failed to import: {type(exc).__name__}.",
        ) from exc

    state = {
        "role": request.role,
        "location": request.location or "",
        "country": request.country,
        "seniority": request.seniority or "",
        "workplace": request.workplace,
        "currency": request.currency or _COUNTRY_CURRENCY[request.country],
        "clarification_fields": fields,
        "questions_asked": [],
        "user_answers": {},
        "assumptions": [],
        "clarification_needed": bool(fields),
        "clarification_question": "",
        "search_plan": {},
        "postings": [],
        "retries": 0,
        "analysis": {},
        "final_brief": {},
        "batch_summaries": [],
        "batch_index": 0,
        "batch_postings": [],
    }
    result = graph.invoke(state, {"configurable": {"thread_id": session_id}})
    interruptions = result.get("__interrupt__", [])
    if interruptions:
        value = getattr(interruptions[0], "value", {})
        if value.get("kind") == "search_plan_approval":
            return {
                "status": "needs_search_plan_approval",
                "session_id": session_id,
                "question": value.get("question", "Approve this search plan?"),
                "search_plan": value.get("search_plan", {}),
            }
        return {
            "status": "needs_clarification",
            "session_id": session_id,
            "question": value.get("question", "Please clarify your request."),
            "field": value.get("field", "location"),
        }
    return {
        "status": "complete",
        "session_id": session_id,
        "brief": result["final_brief"],
        "metrics": result["analysis"],
        "postings": result["postings"],
    }


@app.post("/api/research")
def research(request: ResearchRequest) -> dict[str, object]:
    currency = (
        request.currency
        or get_currency_preference(request.preference_id)
        or _COUNTRY_CURRENCY[request.country]
    )
    request = request.model_copy(update={"currency": currency})
    save_currency_preference(
        str(request.preference_id) if request.preference_id else None,
        currency,
    )
    session_id = str(uuid4())
    fields = _clarification_fields(request)
    graph_result = _try_graph_research(request, session_id, fields)
    if graph_result is not None:
        if graph_result["status"] == "needs_clarification":
            session = _remember_session(session_id, request, fields, mode="graph")
            session["current_field"] = graph_result["field"]
            session["current_interrupt_kind"] = "clarification"
        elif graph_result["status"] == "needs_search_plan_approval":
            session = _remember_session(session_id, request, fields, mode="graph")
            session["current_field"] = ""
            session["current_interrupt_kind"] = "search_plan_approval"
        return graph_result

    session = _remember_session(session_id, request, fields)
    if fields:
        return _ask_next_question(session_id, session)
    return _ask_search_plan_approval(session_id, session)


@app.post("/api/research/resume")
def resume_research(request: ResumeRequest) -> dict[str, object]:
    with _pending_research_lock:
        session = _pending_research.get(request.session_id)
        if session and monotonic() - float(session["created_at"]) > _SESSION_TTL_SECONDS:
            del _pending_research[request.session_id]
            session = None

    if session is None:
        raise HTTPException(
            status_code=404,
            detail="This research session expired or was not found. Start a new search.",
        )
    if session.get("mode") == "graph":
        try:
            from langgraph.types import Command
            from app.graph import graph
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "LangGraph cannot resume in this environment because Windows "
                    "Application Control blocks a required dependency."
                ),
            ) from exc
        interrupt_kind = str(session.get("current_interrupt_kind", ""))
        if interrupt_kind == "search_plan_approval":
            if request.answer.strip().casefold() != "approve":
                raise HTTPException(status_code=400, detail="Approve the search plan to continue.")
            resume_value: dict[str, object] = {"approved": True}
            if request.search_plan is not None:
                resume_value["search_plan"] = request.search_plan.model_dump()
                save_currency_preference(
                    session.get("preference_id") if isinstance(session.get("preference_id"), str) else None,
                    request.search_plan.currency,
                )
            result = graph.invoke(
                Command(resume=resume_value),
                {"configurable": {"thread_id": request.session_id}},
            )
        else:
            current_field = str(session["current_field"])
            if not current_field:
                raise HTTPException(status_code=409, detail="This research session is already complete.")
            result = graph.invoke(
                Command(resume={current_field: request.answer}),
                {"configurable": {"thread_id": request.session_id}},
            )
        interruptions = result.get("__interrupt__", [])
        if interruptions:
            value = getattr(interruptions[0], "value", {})
            if value.get("kind") == "search_plan_approval":
                session["current_field"] = ""
                session["current_interrupt_kind"] = "search_plan_approval"
                return {
                    "status": "needs_search_plan_approval",
                    "session_id": request.session_id,
                    "question": value.get("question", "Approve this search plan?"),
                    "search_plan": value.get("search_plan", {}),
                }
            session["current_field"] = value.get("field", "location")
            session["current_interrupt_kind"] = "clarification"
            return {
                "status": "needs_clarification",
                "session_id": request.session_id,
                "question": value.get("question", "Please clarify your request."),
                "field": value.get("field", "location"),
            }
        with _pending_research_lock:
            _pending_research.pop(request.session_id, None)
        return {
            "status": "complete",
            "session_id": request.session_id,
            "brief": result["final_brief"],
            "metrics": result["analysis"],
            "postings": result["postings"],
        }

    fields = session["clarification_fields"]
    if session.get("current_interrupt_kind") == "search_plan_approval":
        if request.answer.strip().casefold() != "approve":
            raise HTTPException(
                status_code=400,
                detail="Approve the search plan to continue.",
            )
        if request.search_plan is not None:
            plan = request.search_plan.model_dump()
            session["search_plan"] = plan
            session["role"] = plan["role"]
            session["location"] = plan["location"]
            session["country"] = plan["country"]
            session["seniority"] = plan["seniority"]
            session["workplace"] = plan["workplace"]
            session["currency"] = plan["currency"]
            save_currency_preference(
                session.get("preference_id") if isinstance(session.get("preference_id"), str) else None,
                plan["currency"],
            )
        result = _run_direct_research(session, request.session_id)
        with _pending_research_lock:
            _pending_research.pop(request.session_id, None)
        return result

    if not isinstance(fields, list) or not fields:
        raise HTTPException(status_code=409, detail="This research session is already complete.")

    field = str(fields.pop(0))
    answer = request.answer
    answers = session["answers"]
    if isinstance(answers, dict):
        answers[field] = answer
    if field == "role":
        session["role"] = answer
        if answer.casefold() in _GENERIC_ROLES and len(session["questions_asked"]) < 3:
            fields.insert(0, "role")
            session["assumptions"].append(
                f"The role remains broad after clarification: {answer}."
            )
    else:
        session["location"] = answer
        if answer.casefold() in _BROAD_LOCATIONS and len(session["questions_asked"]) < 3:
            fields.insert(0, "location")
            session["assumptions"].append(
                f"The location remains broad after clarification: {answer}."
            )

    if fields and len(session["questions_asked"]) < 3:
        return _ask_next_question(request.session_id, session)
    if fields:
        session["assumptions"].append(
            "Remaining ambiguity after three clarification questions was accepted."
        )
        fields.clear()

    return _ask_search_plan_approval(request.session_id, session)
