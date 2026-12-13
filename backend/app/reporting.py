import re
from datetime import datetime, timezone
from statistics import median
from typing import Any

from app.schemas import Insight, MarketBrief

_CURRENCIES = {
    "us": "USD",
    "gb": "GBP",
    "ca": "CAD",
    "au": "AUD",
    "de": "EUR",
    "fr": "EUR",
    "in": "INR",
}
_SKILL_ALIASES = {
    "postgresql": ("postgresql", "postgres"),
    "javascript": ("javascript", "js"),
    "typescript": ("typescript", "ts"),
    "amazon web services": ("amazon web services", "aws"),
    "google cloud platform": ("google cloud platform", "gcp"),
    "machine learning": ("machine learning", "ml"),
    "ci/cd": ("ci/cd", "continuous integration", "continuous delivery"),
}
_SKILL_TERMS = sorted(
    {
        "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Go",
        "Rust", "Ruby", "PHP", "SQL", "PostgreSQL", "MySQL", "MongoDB",
        "Redis", "AWS", "Azure", "GCP", "Docker", "Kubernetes", "Terraform",
        "React", "Angular", "Vue", "Node.js", "FastAPI", "Django", "Flask",
        "LangChain", "LangGraph", "Machine Learning", "Data Analysis",
        "Communication", "Project Management", "Salesforce", "Excel",
    },
    key=len,
    reverse=True,
)


def _skill_present(text: str, canonical: str) -> bool:
    aliases = _SKILL_ALIASES.get(canonical.casefold(), (canonical.casefold(),))
    return any(
        re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text, re.IGNORECASE)
        for alias in aliases
    )


def _salary_value(posting: dict[str, Any], currency: str) -> float | None:
    minimum = posting.get("salary_min")
    maximum = posting.get("salary_max")
    period = str(posting.get("salary_period") or "").casefold()
    if period not in {"year", "yearly", "annual", "annually", "per year"}:
        return None
    if str(posting.get("salary_currency") or currency).upper() != currency:
        return None
    values = [
        float(value)
        for value in (minimum, maximum)
        if isinstance(value, (int, float)) and value >= 0
    ]
    return sum(values) / len(values) if values else None


def _quantile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _created_at(posting: dict[str, Any]) -> datetime | None:
    value = posting.get("created") or posting.get("created_at")
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
        except ValueError:
            return None
    return None


def analyze_postings(
    postings: list[dict[str, Any]],
    country: str,
    requested_currency: str | None = None,
) -> dict[str, Any]:
    currency = (requested_currency or _CURRENCIES.get(country, "USD")).upper()
    companies: dict[str, int] = {}
    salaries: list[float] = []
    skill_counts: dict[str, int] = {}
    dated: list[datetime] = []
    now = datetime.now(timezone.utc)
    recent_count = 0
    for posting in postings:
        company = posting.get("company")
        name = company.get("display_name", "") if isinstance(company, dict) else ""
        if isinstance(name, str) and name.strip():
            companies[name.strip()] = companies.get(name.strip(), 0) + 1

        salary = _salary_value(posting, currency)
        if salary is not None:
            salaries.append(salary)

        text = " ".join(
            str(posting.get(key, ""))
            for key in ("title", "description", "tags")
        )
        for skill in _SKILL_TERMS:
            canonical = next(
                (
                    alias
                    for alias in _SKILL_ALIASES
                    if skill.casefold() in _SKILL_ALIASES[alias]
                ),
                skill.casefold(),
            )
            if _skill_present(text, canonical):
                skill_counts[skill] = skill_counts.get(skill, 0) + 1

        created = _created_at(posting)
        if created:
            dated.append(created)
            age_days = (now - created).days
            if 0 <= age_days <= 30:
                recent_count += 1

    q1 = _quantile(salaries, 0.25)
    q3 = _quantile(salaries, 0.75)
    return {
        "posting_count": len(postings),
        "company_count": len(companies),
        "top_employers": sorted(companies.items(), key=lambda item: (-item[1], item[0]))[:5],
        "salary_count": len(salaries),
        "salary_disclosure_share": len(salaries) / len(postings) if postings else 0,
        "median_salary": median(salaries) if salaries else None,
        "salary_middle_50": {"lower": q1, "upper": q3},
        "salary_currency": currency,
        "currency": currency,
        "salary_period": "annual",
        "top_skills": sorted(skill_counts.items(), key=lambda item: (-item[1], item[0]))[:10],
        "dated_posting_count": len(dated),
        "postings_created_last_30_days": recent_count,
        "latest_posting_date": max(dated).date().isoformat() if dated else None,
    }


def _confidence(count: int, total: int) -> str:
    if total >= 30 and count >= 20:
        return "High"
    if total >= 10 and count >= 5:
        return "Medium"
    return "Low"


def create_market_brief(
    role: str,
    location: str,
    analysis: dict[str, Any],
    source: str,
    questions_asked: list[str] | None = None,
    answers_given: dict[str, Any] | None = None,
    assumptions: list[str] | None = None,
    retry_count: int = 0,
    target_count: int = 50,
) -> dict[str, Any]:
    count = int(analysis["posting_count"])
    salary_count = int(analysis["salary_count"])
    skills = analysis["top_skills"]
    skill_names = [name for name, _ in skills[:5]]
    salary = analysis["median_salary"]
    salary_band = analysis["salary_middle_50"]
    if salary is not None:
        salary_text = (
            f"{analysis['salary_currency']} {salary_band['lower']:,.0f}–"
            f"{salary_band['upper']:,.0f} per year (middle 50% of "
            f"{salary_count} listings with compatible annual salary data)"
        )
    else:
        salary_text = (
            f"No comparable annual salary band was available in {count} postings."
        )
    employer_count = int(analysis["company_count"])
    if count >= 100 and employer_count >= 20:
        outlook = "Favourable"
        outlook_reason = (
            f"{count} matching postings across {employer_count} employers show broad "
            "hiring activity; candidate supply and pay competitiveness are not measured."
        )
    elif count >= 25 and employer_count >= 5:
        outlook = "Competitive"
        outlook_reason = (
            f"{count} matching postings across {employer_count} employers suggest an "
            "active hiring market; direct employer competition is not measured."
        )
    else:
        outlook = "Hard to fill"
        outlook_reason = (
            f"Only {count} postings across {employer_count} employers were visible; "
            "this thin sample is not proof of candidate scarcity."
        )

    insights = [
        Insight(
            title="Demand and volume",
            description=(
                f"{count} unique postings were analyzed; "
                f"{analysis['postings_created_last_30_days']} dated postings "
                "were published in the last 30 days."
            ),
            confidence=_confidence(count, count),
            evidence_count=count,
        ),
        Insight(
            title="Employer concentration",
            description="Top employers by unique matching postings: "
            + (
                ", ".join(f"{name} ({total})" for name, total in analysis["top_employers"])
                if analysis["top_employers"]
                else "no employer names were available"
            )
            + ".",
            confidence=_confidence(count, count),
            evidence_count=count,
        ),
        Insight(
            title="Compensation disclosure",
            description=(
                f"{salary_count} of {count} postings "
                f"({analysis['salary_disclosure_share']:.0%}) disclosed comparable "
                f"annual salary information in {analysis['salary_currency']}."
            ),
            confidence=_confidence(salary_count, count),
            evidence_count=salary_count,
        ),
        Insight(
            title="Requested skills",
            description=(
                ", ".join(f"{name} ({total}/{count})" for name, total in skills[:5])
                if skills
                else "No skills from the supported normalized skill list were detected."
            ),
            confidence=_confidence(skills[0][1], count) if skills else "Low",
            evidence_count=skills[0][1] if skills else 0,
        ),
    ]
    executive_summary = (
        f"We found {count} unique {role} postings in {location} from {source}. "
        f"{salary_count} postings ({analysis['salary_disclosure_share']:.0%}) "
        f"disclosed comparable annual pay; market evidence is limited to the "
        "returned listings and date range."
    )
    recommendations = [
        f"Suggested title: {role}{' (' + str(analysis.get('seniority')) + ')' if analysis.get('seniority') else ''}.",
        f"Suggested salary band: {salary_text}",
        "Lead with these observed skills: "
        + (", ".join(skill_names) if skill_names else "collect more postings before choosing skills."),
    ]
    run_notes = [
        f"Source: {source}; {count} unique postings analyzed.",
        f"Search retried {retry_count} time(s); target was {target_count} postings.",
        f"Questions asked: {len(questions_asked or [])}; answers recorded: {len(answers_given or {})}.",
        "Annual salary statistics exclude missing, non-annual, or mismatched-currency salary data.",
        "Skills use a fixed normalized vocabulary and count at most once per posting.",
        "Confidence thresholds: High requires at least 30 postings and 20 supporting records; "
        "Medium requires at least 10 postings and 5 supporting records; otherwise Low.",
    ]
    run_notes.extend(f"Question: {question}" for question in (questions_asked or []))
    run_notes.extend(
        f"Answer ({field}): {answer}"
        for field, answer in (answers_given or {}).items()
    )
    run_notes.extend(f"Assumption: {item}" for item in (assumptions or []))
    if count < target_count and retry_count >= 2:
        run_notes.append(
            "The target was not reached after two broadened retries; the brief uses available postings."
        )

    return MarketBrief(
        executive_summary=executive_summary,
        insights=insights,
        recommendations=recommendations,
        hiring_outlook=outlook,
        hiring_outlook_reason=outlook_reason,
        run_notes=run_notes,
    ).model_dump()
