from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class Insight(BaseModel):
    title: str
    description: str
    confidence: Literal["High", "Medium", "Low"]
    evidence_count: int = Field(ge=0)


class MarketBrief(BaseModel):
    executive_summary: str
    insights: list[Insight]
    recommendations: list[str]
    hiring_outlook: Literal["Favourable", "Competitive", "Hard to fill"]
    hiring_outlook_reason: str
    run_notes: list[str]


class ResearchRequest(BaseModel):
    role: str = Field(min_length=1, max_length=100)
    location: str | None = Field(default=None, max_length=120)
    country: Literal["us", "gb", "ca", "au", "de", "fr", "in"] = "us"
    seniority: str | None = Field(default=None, max_length=60)
    workplace: Literal["any", "remote", "hybrid", "onsite"] = "any"
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    preference_id: UUID | None = None

    @field_validator("role")
    @classmethod
    def normalize_role(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Role must not be blank.")
        return normalized

    @field_validator("location", "seniority", mode="before")
    @classmethod
    def normalize_optional_text(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else value


class ResumeRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=100)
    answer: str = Field(min_length=1, max_length=120)
    search_plan: "SearchPlan | None" = None

    @field_validator("answer")
    @classmethod
    def normalize_answer(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Answer must not be blank.")
        return normalized


class SearchPlan(BaseModel):
    role: str = Field(min_length=1, max_length=100)
    location: str = Field(min_length=1, max_length=120)
    country: Literal["us", "gb", "ca", "au", "de", "fr", "in"]
    seniority: str = Field(default="", max_length=60)
    workplace: Literal["any", "remote", "hybrid", "onsite"]
    currency: str = Field(min_length=3, max_length=3)
    title_variants: list[str] = Field(min_length=1, max_length=5)
    posted_within_days: int | None = Field(default=60, ge=1, le=365)
    target_count: int = Field(default=50, ge=1, le=200)
    results_per_page: int = Field(default=50, ge=1, le=100)

    @field_validator("role", "location")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Search plan role and location must not be blank.")
        return normalized

    @field_validator("title_variants")
    @classmethod
    def normalize_title_variants(cls, values: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if not normalized:
            raise ValueError("At least one non-empty title variant is required.")
        return normalized

    @field_validator("currency")
    @classmethod
    def normalize_plan_currency(cls, value: str) -> str:
        return value.upper()


ResumeRequest.model_rebuild()
