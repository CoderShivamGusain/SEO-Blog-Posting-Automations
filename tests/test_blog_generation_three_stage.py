from dataclasses import dataclass

from prompts.blog_generation import build_brief_prompt, build_part1_prompt, build_part2_prompt
from services.blog_validation import validate_brief, validate_part2
from services.groq_client import BRIEF_SCHEMA, FINAL_BLOG_SCHEMA, GroqClient, PART2_SCHEMA


@dataclass
class Row:
    practice_area: str = "Business advisory"
    topic: str = "Business setup in India"
    explanation: str = "A practical guide for foreign companies."
    primary_keyword: str = "business setup in India"
    secondary_keywords: list[str] = None
    service: str = "Business setup advisory"
    country: str = "India"
    client_details: str = "We help foreign companies with setup, compliance, tax coordination, and advisory services."

    def __post_init__(self):
        if self.secondary_keywords is None:
            self.secondary_keywords = ["company registration India"]


def brief_payload():
    headings = [
        "What is business setup in India?",
        "Which structure should a foreign company consider?",
        "What preparation is needed before registration?",
        "How should compliance be planned after setup?",
        "What mistakes should businesses avoid?",
        "How can businesses evaluate advisory support?",
        "Frequently Asked Questions",
        "Conclusion",
    ]
    return {
        "title": "Business Setup in India Guide",
        "meta_title": "Business Setup in India Guide",
        "meta_description": "Practical guidance for companies planning business setup in India.",
        "slug": "business-setup-in-india",
        "search_intent": "informational",
        "target_reader": "A foreign company evaluating expansion into India.",
        "approved_headings": headings,
        "heading_plan": [{"h2": heading, "h3s": [], "key_points": ["Useful guidance"], "answer_first": "A direct answer for the reader."} for heading in headings[:-2]],
        "keyword_plan": {"business setup in India": {"total_uses": 3, "placements": ["H1", "introduction", "body"]}},
        "brand_voice_notes": "Practical and professional.",
        "geo_entities": ["company registration"],
    }


def test_all_three_prompts_include_client_context_and_resolve_placeholders():
    row = Row()
    brief = brief_payload()
    monthly_row = Row(client_details="")
    client_context = "Master-sheet client context: foreign-company setup and compliance advisory."
    prompts = [
        build_brief_prompt(monthly_row, client_context),
        build_part1_prompt(monthly_row, brief, client_context),
        build_part2_prompt(monthly_row, brief, "# Article\n\nIndia is relevant to the reader.", client_context),
    ]
    for prompt in prompts:
        assert client_context in prompt
        assert "{{" not in prompt
    assert "Return STRICT JSON ONLY" not in prompts[0]
    assert "Return STRICT JSON ONLY" not in prompts[1]
    assert "Return STRICT JSON ONLY" in prompts[2]


def test_brief_schema_requires_new_structured_fields():
    assert set(BRIEF_SCHEMA["required"]) == {
        "title", "meta_title", "meta_description", "slug", "search_intent", "target_reader",
        "approved_headings", "heading_plan", "keyword_plan", "brand_voice_notes", "geo_entities",
    }


def test_brief_validator_accepts_six_main_sections_and_rejects_wrong_layout():
    row = Row()
    assert validate_brief(brief_payload(), row) == []
    invalid = dict(brief_payload(), approved_headings=brief_payload()["approved_headings"][:-1])
    assert "brief final headings must be FAQs and Conclusion" in validate_brief(invalid, row)


def test_part2_schema_and_validator_require_exactly_five_faqs():
    assert PART2_SCHEMA["properties"]["faqs"]["minItems"] == 5
    assert PART2_SCHEMA["properties"]["faqs"]["maxItems"] == 5
    base = {
        "covered_points": ["new point"], "keyword_usage": {"primary": 1},
        "remaining_markdown": "## A useful section\n\nIndia guidance for businesses.",
        "conclusion": "Contact an adviser to discuss practical next steps.",
        "cta": "Contact our advisory team for practical next steps.",
    }
    three = dict(base, faqs=[{"question": f"Question {i}?", "answer": "Useful answer."} for i in range(3)])
    five = dict(base, faqs=[{"question": f"Question {i}?", "answer": "Useful answer."} for i in range(5)])
    assert any("exactly 5 FAQs" in error for error in validate_part2(three))
    assert not any("exactly 5 FAQs" in error for error in validate_part2(five))


def test_text_stages_do_not_send_response_format_but_final_stage_does():
    class Response:
        status_code = 200
        text = ""
        headers = {}

        def __init__(self, structured): self.structured = structured

        def json(self):
            content = '{"title":"T","meta_title":"M","meta_description":"D","slug":"t","word_count":1,"blog_markdown":"# T"}' if self.structured else "plain article chunk"
            return {"choices": [{"message": {"content": content}}], "usage": {}}

    class Session:
        def __init__(self): self.requests = []

        def post(self, *args, **kwargs):
            self.requests.append(kwargs["json"])
            return Response("response_format" in kwargs["json"])

    session = Session()
    client = GroqClient("key", "primary", "secondary", session=session, sleep_fn=lambda _: None)
    client.generate_text("write a chunk", "chunk")
    assert "response_format" not in session.requests[-1]
    client.generate('{"final": true}', FINAL_BLOG_SCHEMA, "blog_final")
    assert session.requests[-1]["response_format"] == {"type": "json_object"}
