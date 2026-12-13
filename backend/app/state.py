import operator
from typing import Annotated, Any, Literal, TypedDict


class AgentState(TypedDict):
    role: str
    location: str
    country: str
    seniority: str
    workplace: str
    currency: str

    clarification_fields: list[str]
    questions_asked: list[str]
    user_answers: dict[str, Any]
    assumptions: list[str]

    search_plan: dict[str, Any]
    postings: list[dict[str, Any]]
    retries: int
    analysis: dict[str, Any]
    final_brief: dict[str, Any]
    batch_summaries: Annotated[list[dict[str, Any]], operator.add]
    batch_index: int
    batch_postings: list[dict[str, Any]]


Confidence = Literal["High", "Medium", "Low"]
