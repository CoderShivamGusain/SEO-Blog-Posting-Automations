from pathlib import Path

BRIEF_PROMPT_FILE = Path(__file__).with_name("blog_brief_prompt.txt")
PART1_PROMPT_FILE = Path(__file__).with_name("groq_part1_prompt.txt")
PART2_PROMPT_FILE = Path(__file__).with_name("groq_part2_prompt.txt")

def _inputs(row, brand_context=None):
    return {
        "{{SERVICE_PRACTICE_AREA}}": row.practice_area, "{{BLOG_TOPIC}}": row.topic,
        "{{EXPLANATION}}": row.explanation, "{{PRIMARY_KEYWORD}}": row.primary_keyword,
        "{{SECONDARY_KEYWORDS}}": ", ".join(row.secondary_keywords), "{{SERVICE}}": row.service,
        "{{TARGET_COUNTRY}}": row.country or "not supplied",
        "{{BRAND_CONTEXT}}": brand_context or getattr(row, "client_details", "") or "No client-specific brand context was supplied. Do not infer brand facts.",
    }

def _render(path, replacements):
    value = path.read_text(encoding="utf-8")
    for key, replacement in replacements.items(): value = value.replace(key, str(replacement))
    return value.strip()

def build_brief_prompt(row, brand_context=None):
    return _render(BRIEF_PROMPT_FILE, _inputs(row, brand_context))

def build_part1_prompt(row, brief, brand_context=None):
    return _render(PART1_PROMPT_FILE, {
        **_inputs(row, brand_context), "{{APPROVED_BRIEF}}": str(brief),
    })

def build_part2_prompt(row, brief, part1_content, brand_context=None):
    return _render(PART2_PROMPT_FILE, {
        **_inputs(row, brand_context), "{{APPROVED_BRIEF}}": str(brief),
        "{{PART1_CONTENT}}": str(part1_content),
    })
