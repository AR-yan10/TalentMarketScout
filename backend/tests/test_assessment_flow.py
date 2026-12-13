import time
import unittest
from unittest.mock import patch

from app.reporting import analyze_postings, create_market_brief
from app.schemas import MarketBrief, ResearchRequest, ResumeRequest, SearchPlan
import app.briefing as briefing
import main


def _postings(count: int = 50) -> list[dict[str, object]]:
    return [
        {
            "id": f"job-{index}",
            "title": "Software Engineer",
            "company": {"display_name": f"Company {index % 8}"},
            "location": {"display_name": "Seattle"},
            "redirect_url": f"https://jobs.example/{index}",
            "salary_min": 120000,
            "salary_max": 160000,
            "salary_currency": "USD",
            "salary_period": "year",
            "created": time.time(),
            "description": "Python PostgreSQL AWS",
        }
        for index in range(count)
    ]


class ReportingTests(unittest.TestCase):
    def test_only_explicit_annual_pay_in_selected_currency_is_counted(self) -> None:
        postings = _postings(1)
        postings.extend(
            [
                {**_postings(1)[0], "id": "hourly", "salary_period": "hour"},
                {**_postings(1)[0], "id": "unknown", "salary_period": None},
                {**_postings(1)[0], "id": "other-currency", "salary_currency": "CAD"},
            ]
        )

        result = analyze_postings(postings, "us", "USD")

        self.assertEqual(result["posting_count"], 4)
        self.assertEqual(result["salary_count"], 1)
        self.assertEqual(result["salary_disclosure_share"], 0.25)
        self.assertEqual(result["median_salary"], 140000)

    def test_brief_has_assessment_fields_and_evidence_counts(self) -> None:
        analysis = analyze_postings(_postings(), "us", "USD")

        brief = create_market_brief("Software Engineer", "Seattle", analysis, "Adzuna")

        self.assertIn(brief["hiring_outlook"], {"Favourable", "Competitive", "Hard to fill"})
        self.assertTrue(brief["hiring_outlook_reason"])
        self.assertTrue(brief["run_notes"])
        self.assertTrue(all(insight["evidence_count"] >= 0 for insight in brief["insights"]))
        skills_insight = next(item for item in brief["insights"] if item["title"] == "Requested skills")
        self.assertEqual(skills_insight["evidence_count"], 50)

    def test_outlook_uses_posting_and_employer_evidence_with_limits(self) -> None:
        listings = _postings(120)
        for index, listing in enumerate(listings):
            listing["company"] = {"display_name": f"Company {index}"}
        analysis = analyze_postings(listings, "us", "USD")

        brief = create_market_brief("Software Engineer", "Seattle", analysis, "Adzuna")

        self.assertEqual(brief["hiring_outlook"], "Favourable")
        self.assertIn("candidate supply", brief["hiring_outlook_reason"])

    def test_llm_postings_are_analyzed_in_batches_of_at_most_200(self) -> None:
        listings = _postings(201)
        analysis = analyze_postings(listings, "us", "USD")
        baseline = MarketBrief.model_validate(
            create_market_brief("Software Engineer", "Seattle", analysis, "Adzuna")
        )

        class FakeChatModel:
            invocations = 0

            def __init__(self, **_: object) -> None:
                pass

            def with_structured_output(self, _: object) -> "FakeChatModel":
                return self

            def invoke(self, _: object) -> MarketBrief:
                type(self).invocations += 1
                return baseline

        with patch.object(briefing, "LLM_PROVIDER", "openai"):
            with patch.object(briefing, "OPENAI_API_KEY", "configured"):
                with patch("langchain_openai.ChatOpenAI", FakeChatModel):
                    result = briefing.create_structured_brief(
                        "Software Engineer",
                        "Seattle",
                        analysis,
                        listings,
                        "Adzuna",
                    )

        self.assertEqual(FakeChatModel.invocations, 3)
        self.assertEqual(result["insights"][0]["evidence_count"], 201)

    def test_single_llm_batch_skips_the_extra_synthesis_call(self) -> None:
        listings = _postings(50)
        analysis = analyze_postings(listings, "us", "USD")
        baseline = MarketBrief.model_validate(
            create_market_brief("Software Engineer", "Seattle", analysis, "Adzuna")
        )

        class FakeChatModel:
            invocations = 0

            def __init__(self, **_: object) -> None:
                pass

            def with_structured_output(self, _: object) -> "FakeChatModel":
                return self

            def invoke(self, _: object) -> MarketBrief:
                type(self).invocations += 1
                return baseline

        with patch.object(briefing, "LLM_PROVIDER", "openai"):
            with patch.object(briefing, "OPENAI_API_KEY", "configured"):
                with patch("langchain_openai.ChatOpenAI", FakeChatModel):
                    briefing.create_structured_brief(
                        "Software Engineer",
                        "Seattle",
                        analysis,
                        listings,
                        "Adzuna",
                    )

        self.assertEqual(FakeChatModel.invocations, 1)

    def test_openai_failure_returns_deterministic_brief(self) -> None:
        listings = _postings(5)
        analysis = analyze_postings(listings, "us", "USD")

        class UnavailableChatModel:
            def __init__(self, **_: object) -> None:
                pass

            def with_structured_output(self, _: object) -> "UnavailableChatModel":
                return self

            def invoke(self, _: object) -> object:
                raise RuntimeError("OpenAI unavailable")

        with patch.object(briefing, "LLM_PROVIDER", "openai"):
            with patch.object(briefing, "OPENAI_API_KEY", "configured"):
                with patch("langchain_openai.ChatOpenAI", UnavailableChatModel):
                    result = briefing.create_structured_brief(
                        "Software Engineer",
                        "Seattle",
                        analysis,
                        listings,
                        "Adzuna",
                    )

        self.assertTrue(result["run_notes"])
        self.assertTrue(
            any("deterministic evidence-based brief" in note for note in result["run_notes"])
        )


class ClarificationTests(unittest.TestCase):
    def test_role_and_location_answers_resume_into_a_live_search(self) -> None:
        request = ResearchRequest(role="engineer", country="us")
        listings = _postings()

        with patch.object(main, "_try_graph_research", return_value=None):
            with patch.object(main, "search_jobs_data", return_value=listings):
                first = main.research(request)
                self.assertEqual(first["status"], "needs_clarification")
                self.assertEqual(first["field"], "role")

                second = main.resume_research(
                    ResumeRequest(session_id=first["session_id"], answer="software engineer")
                )
                self.assertEqual(second["status"], "needs_clarification")
                self.assertEqual(second["field"], "location")

                result = main.resume_research(
                    ResumeRequest(session_id=first["session_id"], answer="Seattle")
                )
                self.assertEqual(result["status"], "needs_search_plan_approval")
                result = main.resume_research(
                    ResumeRequest(session_id=first["session_id"], answer="approve")
                )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["metrics"]["posting_count"], 50)
        notes = result["brief"]["run_notes"]
        self.assertTrue(any("Question: " in note for note in notes))
        self.assertTrue(any("Answer (role): software engineer" in note for note in notes))
        self.assertTrue(any("Answer (location): Seattle" in note for note in notes))

    def test_direct_search_deduplicates_and_stops_after_two_broadened_retries(self) -> None:
        request = ResearchRequest(role="software engineer", location="Seattle", country="us")
        listings = _postings(5)

        with patch.object(main, "_try_graph_research", return_value=None):
            with patch.object(main, "search_jobs_data", return_value=listings) as search:
                approval = main.research(request)
                self.assertEqual(approval["status"], "needs_search_plan_approval")
                result = main.resume_research(
                    ResumeRequest(session_id=approval["session_id"], answer="approve")
                )

        self.assertEqual(search.call_count, 4)
        self.assertEqual(result["metrics"]["posting_count"], 5)
        self.assertEqual(result["metrics"]["retried"], 2)
        self.assertTrue(
            any("after two broadened retries" in note for note in result["brief"]["run_notes"])
        )

    def test_user_can_edit_search_plan_before_direct_search(self) -> None:
        request = ResearchRequest(role="software engineer", location="Seattle", country="us")
        listings = _postings(5)

        with patch.object(main, "_try_graph_research", return_value=None):
            with patch.object(main, "search_jobs_data", return_value=listings) as search:
                approval = main.research(request)
                plan = SearchPlan.model_validate(approval["search_plan"]).model_copy(
                    update={
                        "role": "Data Engineer",
                        "location": "Portland",
                        "title_variants": ["Data Engineer"],
                        "target_count": 1,
                    }
                )
                result = main.resume_research(
                    ResumeRequest(
                        session_id=approval["session_id"],
                        answer="approve",
                        search_plan=plan,
                    )
                )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(search.call_args.kwargs["role"], "Data Engineer")
        self.assertEqual(search.call_args.kwargs["location"], "Portland")

    def test_currency_preference_is_saved_to_langgraph_store(self) -> None:
        request = ResearchRequest(
            role="software engineer",
            location="Seattle",
            country="us",
            currency="CAD",
            preference_id="4dc7b115-38b1-4e27-aaf8-33a39cae7136",
        )

        with patch.object(main, "_try_graph_research", return_value=None):
            approval = main.research(request)

        self.assertEqual(approval["search_plan"]["currency"], "CAD")
        self.assertEqual(
            main.read_preferences("4dc7b115-38b1-4e27-aaf8-33a39cae7136")["currency"],
            "CAD",
        )

if __name__ == "__main__":
    unittest.main()
