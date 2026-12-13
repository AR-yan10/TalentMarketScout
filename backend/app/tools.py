from langchain.tools import tool

from app.job_sources import search_jobs_data


@tool
def search_jobs(
    role: str,
    location: str,
    country: str = "us",
    page: int = 1,
    posted_within_days: int | None = 60,
    workplace: str = "any",
) -> list[dict[str, object]]:
    """Fetch a page of real job postings from Adzuna or the public fallback."""
    return search_jobs_data(
        role=role,
        location=location,
        country=country,
        page=page,
        results_per_page=50,
        posted_within_days=posted_within_days,
        workplace=workplace,
    )
