from concurrent.futures import ThreadPoolExecutor
from typing import Any

from langgraph.types import interrupt
from langgraph.types import Send

from app.config import (
    ADZUNA_CONFIGURED,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    LLM_PROVIDER,
    OPENAI_API_KEY,
    OPENAI_MODEL,
)
from app.briefing import analyze_posting_batch, create_structured_brief, is_llm_configured
from app.job_sources import deduplicate_postings, search_jobs_data
from app.reporting import analyze_postings
from app.state import AgentState
from app.tools import search_jobs

_GENERIC_ROLES = {
    "engineer", "developer", "analyst", "designer", "manager", "consultant",
    "recruiter", "sales", "marketing", "administrator", "scientist",
}
_BROAD_LOCATIONS = {"texas", "california", "florida", "new york state"}


def intake_node(state: AgentState) -> AgentState:
    role = state["role"].strip()
    location = state["location"].strip()
    fields = list(state["clarification_fields"])
    if role.casefold() in _GENERIC_ROLES and "role" not in fields:
        fields.insert(0, "role")
    if not location and "location" not in fields:
        fields.append("location")
    elif location.casefold() in _BROAD_LOCATIONS and "location" not in fields:
        fields.append("location")
    return {**state, "role": role, "location": location, "clarification_fields": fields}


def route_after_intake(state: AgentState) -> str:
    return "clarify" if state["clarification_fields"] else "plan"


def clarify_node(state: AgentState) -> AgentState:
    fields = list(state["clarification_fields"])
    questions = list(state["questions_asked"])
    answers = dict(state["user_answers"])
    assumptions = list(state["assumptions"])
    if not fields:
        return state
    field = fields.pop(0)
    question = (
        "What kind of engineer do you mean (software, civil, mechanical, or another specialty)?"
        if field == "role" and state["role"].casefold() == "engineer"
        else f"What kind of {state['role']} role do you mean?"
        if field == "role"
        else "Which city or metro area in that region should we focus on?"
        if state["location"].casefold() in _BROAD_LOCATIONS
        else "Which city, region, or remote market should we focus on?"
    )
    answer = interrupt({"kind": "clarification", "field": field, "question": question})
    answer_text = answer.get(field, "") if isinstance(answer, dict) else answer
    if not isinstance(answer_text, str) or not answer_text.strip():
        fields.insert(0, field)
        return {
            **state,
            "clarification_fields": fields,
            "clarification_needed": True,
            "clarification_question": question,
        }
    answer_text = answer_text.strip()
    questions.append(question)
    answers[field] = answer_text
    if field == "role":
        state = {**state, "role": answer_text}
        if answer_text.casefold() in _GENERIC_ROLES and len(questions) < 3:
            fields.insert(0, "role")
            assumptions.append(
                f"The role remains broad after clarification: {answer_text}."
            )
    else:
        state = {**state, "location": answer_text}
        if answer_text.casefold() in _BROAD_LOCATIONS and len(questions) < 3:
            fields.insert(0, "location")
            assumptions.append(
                f"The location remains a broad region after clarification: {answer_text}."
            )
    if fields and len(questions) >= 3:
        assumptions.append("Additional ambiguity remains after three clarification questions.")
        fields.clear()
    return {
        **state,
        "clarification_fields": fields,
        "questions_asked": questions,
        "user_answers": answers,
        "assumptions": assumptions,
        "clarification_needed": bool(fields),
        "clarification_question": "",
    }


def route_after_clarify(state: AgentState) -> str:
    return "clarify" if state["clarification_fields"] else "plan"


def search_plan_node(state: AgentState) -> AgentState:
    role = state["role"]
    variants = [role]
    if state["seniority"]:
        variants.append(f"{role} {state['seniority']}")
    plan = {
        "role": role,
        "location": state["location"],
        "country": state["country"],
        "seniority": state["seniority"],
        "workplace": state["workplace"],
        "currency": state["currency"],
        "title_variants": list(dict.fromkeys(variants)),
        "posted_within_days": 60,
        "target_count": 50,
        "results_per_page": 50,
    }
    while True:
        approval = interrupt({
            "kind": "search_plan_approval",
            "search_plan": plan,
            "question": "Approve this search plan before I gather job listings?",
        })
        approved = (
            approval.get("approved", False)
            if isinstance(approval, dict)
            else approval is True
        )
        if approved:
            edited_plan = approval.get("search_plan") if isinstance(approval, dict) else None
            if isinstance(edited_plan, dict):
                plan = {**plan, **edited_plan}
            break
    return {
        **state,
        "role": plan["role"],
        "location": plan["location"],
        "country": plan["country"],
        "seniority": plan["seniority"],
        "workplace": plan["workplace"],
        "currency": plan["currency"],
        "search_plan": plan,
    }


def broaden_search_node(state: AgentState) -> AgentState:
    retry = state["retries"] + 1
    plan = dict(state["search_plan"])
    variants = list(plan["title_variants"])
    role = str(plan["role"])
    seniority = str(plan.get("seniority", "")).strip()
    if retry == 1 and seniority:
        variants.append(role)
    if retry == 2:
        words = role.split()
        if len(words) > 1:
            variants.append(" ".join(words[:-1]))
        elif role.casefold() == "engineer":
            variants.extend(("software engineer", "civil engineer", "mechanical engineer"))
    plan["title_variants"] = list(dict.fromkeys(variants))
    plan["posted_within_days"] = None
    return {**state, "search_plan": plan, "retries": retry}


def _tool_selected_search(state: AgentState) -> list[dict[str, Any]]:
    plan = state["search_plan"]
    llm_configured = (
        bool(GEMINI_API_KEY)
        if LLM_PROVIDER == "gemini" and GEMINI_API_KEY
        else bool(OPENAI_API_KEY)
    )
    if llm_configured:
        try:
            if LLM_PROVIDER == "gemini" and GEMINI_API_KEY:
                from langchain_google_genai import ChatGoogleGenerativeAI

                model = ChatGoogleGenerativeAI(
                    model=GEMINI_MODEL,
                    google_api_key=GEMINI_API_KEY,
                    temperature=0,
                ).bind_tools([search_jobs])
            else:
                from langchain_openai import ChatOpenAI

                model = ChatOpenAI(model=OPENAI_MODEL, temperature=0).bind_tools([search_jobs])
            message = model.invoke(
                [
                    (
                        "system",
                        "Use the search_jobs tool to find real job listings. Search each useful "
                        "title variant at the specified location and country. Do not invent results.",
                    ),
                    (
                        "human",
                        f"Search plan: {plan!r}. Call the tool for the most relevant variants.",
                    ),
                ]
            )
            tool_calls = getattr(message, "tool_calls", [])
            def execute_tool_call(call: dict[str, Any]) -> list[dict[str, object]]:
                args = call.get("args", {})
                if not isinstance(args, dict):
                    return []
                return search_jobs.invoke(args)

            calls = tool_calls[:5]
            with ThreadPoolExecutor(max_workers=min(3, len(calls) or 1)) as executor:
                results = list(executor.map(execute_tool_call, calls))
            collected = [posting for result in results for posting in result]
            if collected:
                return deduplicate_postings(collected)
        except Exception:
            pass

    postings: list[dict[str, Any]] = []
    for variant in plan["title_variants"][:5]:
        postings.extend(
            search_jobs_data(
                role=variant,
                location=plan["location"],
                country=plan["country"],
                results_per_page=50,
                posted_within_days=plan["posted_within_days"],
                workplace=plan["workplace"],
            )
        )
    return deduplicate_postings(postings)


def fetch_jobs_node(state: AgentState) -> AgentState:
    postings = _tool_selected_search(state)
    return {**state, "postings": postings}


def route_after_fetch(state: AgentState) -> str:
    target = state["search_plan"]["target_count"]
    if len(state["postings"]) < target and state["retries"] < 2:
        return "broaden"
    return "analyze"


def analyze_node(state: AgentState) -> AgentState:
    source = "Adzuna" if ADZUNA_CONFIGURED else "Arbeitnow public API"
    country = state["country"]
    analysis = analyze_postings(
        state["postings"],
        country,
        state["currency"] or None,
    )
    analysis.update(
        {
            "source": source,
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
            "retried": state["retries"],
            "date_range_days": (
                state["search_plan"]["posted_within_days"]
                if state["retries"] == 0
                else None
            ),
            "target_count": state["search_plan"]["target_count"],
            "seniority": state["seniority"],
            "workplace": state["workplace"],
            "role": state["role"],
            "location": state["location"],
        }
    )
    return {
        **state,
        "analysis": analysis,
    }


def route_after_analyze(state: AgentState) -> str | list[Send]:
    postings = state["postings"]
    if not postings or not is_llm_configured():
        return "brief"
    return [
        Send(
            "analyze_batch",
            {
                **state,
                "batch_index": index,
                "batch_postings": postings[index : index + 200],
            },
        )
        for index in range(0, len(postings), 200)
    ]


def analyze_batch_node(state: AgentState) -> dict[str, list[dict[str, Any]]]:
    summary = analyze_posting_batch(
        state["role"],
        state["location"],
        state["analysis"],
        state["batch_postings"],
        state["batch_index"] // 200 + 1,
    )
    return {"batch_summaries": [summary]}


def generate_brief_node(state: AgentState) -> AgentState:
    brief = create_structured_brief(
        state["role"],
        state["location"],
        {
            **state["analysis"],
            "seniority": state["seniority"],
        },
        state["postings"],
        str(state["analysis"].get("source", "job API")),
        questions_asked=state["questions_asked"],
        answers_given=state["user_answers"],
        assumptions=state["assumptions"],
        retry_count=state["retries"],
        target_count=state["search_plan"]["target_count"],
        batch_summaries=state.get("batch_summaries") or None,
    )
    return {**state, "final_brief": brief}
