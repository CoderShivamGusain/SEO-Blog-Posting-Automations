from __future__ import annotations
import re

REQUIRED_FIELDS = ("title", "meta_title", "meta_description", "slug", "word_count", "blog_markdown")
FAQ_SECTION = r"(?ims)^##\s+(?:frequently asked questions|faqs?|common questions|questions and answers)\b.*?(?=^##\s+|\Z)"
CONCLUSION_SECTION = r"(?ims)^##\s+(?:conclusion|final thoughts|key takeaways|wrapping up)\b(.*?)(?=^##\s+|\Z)"
FAQ_HEADINGS = {"frequently asked questions", "faqs", "common questions", "questions and answers"}

def _normalized_heading(value):
    return re.sub(r"\W+", " ", str(value or "")).strip().casefold()

def validate_brief(brief, row):
    if not isinstance(brief, dict): return ["Article brief must be a JSON object"]
    required = ("title", "meta_title", "meta_description", "slug", "search_intent", "target_reader",
                "approved_headings", "heading_plan", "keyword_plan", "brand_voice_notes", "geo_entities")
    errors = [f"brief missing field: {field}" for field in required if field not in brief]
    if errors: return errors
    if len(str(brief["title"])) > 60: errors.append("brief title must be at most 60 characters")
    if len(str(brief["meta_title"])) > 60: errors.append("brief meta_title must be at most 60 characters")
    if len(str(brief["meta_description"])) > 155: errors.append("brief meta_description must be at most 155 characters")
    headings = brief["approved_headings"]
    if not isinstance(headings, list): return errors + ["brief approved_headings must be a list"]
    normalized = [_normalized_heading(value) for value in headings]
    main = [value for value in normalized if value not in FAQ_HEADINGS and value != "conclusion"]
    if not 6 <= len(main) <= 8: errors.append("brief must contain 6-8 main H2 headings")
    if len(normalized) < 2 or normalized[-2] not in FAQ_HEADINGS or normalized[-1] != "conclusion":
        errors.append("brief final headings must be FAQs and Conclusion")
    if len(set(normalized)) != len(normalized): errors.append("brief headings must be unique")
    if not isinstance(brief["heading_plan"], list): errors.append("brief heading_plan is invalid")
    if not isinstance(brief["keyword_plan"], dict): errors.append("brief keyword_plan is invalid")
    if not isinstance(brief["geo_entities"], list): errors.append("brief geo_entities is invalid")
    if row.primary_keyword and row.primary_keyword.casefold() not in str(brief["keyword_plan"]).casefold():
        errors.append("brief keyword_plan must include the primary keyword")
    return errors

def has_country_relevance(markdown, country):
    normalize = lambda value: re.sub(r"[^\w]+", " ", str(value or '').casefold()).strip()
    target = normalize(country)
    if not target: return True
    groups = [
        {"india", "indian"},
        {"united states", "united states of america", "usa", "us", "u s", "u s a", "american"},
        {"united kingdom", "uk", "u k", "britain", "great britain", "british"},
        {"united arab emirates", "uae", "u a e", "emirati"},
    ]
    aliases = next((group for group in groups if target in group), {target})
    text = " " + normalize(markdown) + " "
    return any(bool(re.search(r"\bUS\b", str(markdown))) if alias == "us"
               else " " + alias + " " in text for alias in aliases)

def country_feedback(country):
    return (f"Explicitly name target country {str(country).strip()!r} in the introduction "
            "and explain its relevance to the intended reader. Keep the topic's destination "
            "market as well if different. Do not invent local facts.")

def validate_markdown_quality(markdown):
    errors = []
    text = str(markdown or "")
    if re.search(r"(?m)^\s*\|.*\|\s*$", text): errors.append("Markdown tables are not supported")
    if re.search(r"(?m)^\s*(?:---+|\*\*\*+)\s*$", text): errors.append("horizontal rules are not allowed")
    if re.search(r"(?im)^##\s+introduction\s*$", text): errors.append("do not add an H2 named Introduction")
    if re.search(r"(?i)\b(?:part\s*[12]|next part|next section of this series|this series)\b", text): errors.append("article must not refer to generation parts or a series")
    return errors

def blog_word_count(blog):
    plain = re.sub(r"[#*_>`\[\]()-]", " ", str(blog.get("blog_markdown") or ""))
    return len(re.findall(r"\b[\w’'-]+\b", plain, flags=re.UNICODE))

def validate_blog(blog, row, min_words=800, max_words=1800):
    min_words, max_words = max(800, min_words), min(1600, max_words)
    if not isinstance(blog, dict): return ["response must be a JSON object"]
    errors = [f"missing field: {field}" for field in REQUIRED_FIELDS if field not in blog]
    markdown = str(blog.get("blog_markdown") or "").strip(); count = blog_word_count(blog)
    errors.extend(validate_markdown_quality(markdown))
    if not min_words <= count <= max_words: errors.append(f"blog must contain {min_words}-{max_words} words; received {count}")
    if blog.get("word_count") != count: errors.append(f"word_count must equal local count {count}")
    headings = [(len(m.group(1)), m.group(2).strip()) for m in re.finditer(r"(?m)^(#{1,3})\s+(.+)$", markdown)]
    if sum(level == 1 for level, _ in headings) != 1: errors.append("blog must contain exactly one H1")
    seen_h2 = False
    for level, _ in headings:
        if level == 2: seen_h2 = True
        if level == 3 and not seen_h2: errors.append("H3 cannot appear before an H2"); break
    # Reusing a short H3 label such as "Benefits" under different H2 sections
    # is normal editorial structure. Only duplicate H2s, or duplicate H3s
    # within the same H2 parent, represent repeated sections.
    current_h2 = ""
    seen_h2, seen_h3 = set(), set()
    for level, text in headings:
        normalized = re.sub(r"\W+", " ", text).strip().casefold()
        if level == 2:
            if normalized in seen_h2:
                errors.append("blog contains repeated sections"); break
            seen_h2.add(normalized); current_h2 = normalized
        elif level == 3:
            key = (current_h2, normalized)
            if key in seen_h3:
                errors.append("blog contains repeated sections"); break
            seen_h3.add(key)
    if row.primary_keyword.strip() and row.primary_keyword.strip().casefold() not in markdown.casefold(): errors.append("primary keyword is missing")
    for keyword in row.secondary_keywords:
        if keyword.strip() and keyword.strip().casefold() not in markdown.casefold(): errors.append(f"secondary keyword is missing: {keyword.strip()}")
    if not has_country_relevance(markdown, row.country): errors.append(country_feedback(row.country))
    faq = re.search(FAQ_SECTION, markdown)
    faq_count = len(re.findall(r"(?m)^###\s+\S.+$", faq.group(0))) if faq else 0
    if faq_count != 5: errors.append("blog must contain exactly 5 FAQ questions")
    if faq:
        entries = re.split(r'(?m)^###\s+', faq.group(0))[1:]
        questions = []
        for entry in entries:
            question, _, answer = entry.partition('\n')
            questions.append(re.sub(r'\W+', ' ', question).strip().casefold())
            if not answer.strip(): errors.append('each FAQ must include an answer')
        if len(set(questions)) != len(questions): errors.append('FAQ questions must be unique')
    conclusion = re.search(CONCLUSION_SECTION, markdown)
    if not conclusion: errors.append("conclusion is missing")
    elif not re.search(r"\b(contact|consult|speak|help|support|discuss|reach out|schedule)\b", conclusion.group(1), re.I): errors.append("conclusion CTA is missing")
    return errors

def validate_part1(part, row, brief=None):
    if not isinstance(part, dict): return ["Part 1 response must be a JSON object"]
    errors = []
    required = ("title", "meta_title", "meta_description", "h1", "part1_headings", "covered_points", "keyword_usage", "markdown")
    for field in required:
        if field not in part: errors.append(f"missing field: {field}")
    markdown = str(part.get("markdown") or "")
    count = blog_word_count({"blog_markdown": markdown})
    if not 450 <= count <= 850: errors.append(f"Part 1 must contain usable content of 450-850 words; received {count}")
    errors.extend(validate_markdown_quality(markdown))
    if len(re.findall(r"(?m)^#\s+", markdown)) != 1: errors.append("Part 1 must contain exactly one H1")
    if re.search(r"(?im)^##\s+(frequently asked questions|conclusion)\b", markdown): errors.append("Part 1 must not contain FAQs or conclusion")
    if row.primary_keyword.strip().casefold() not in markdown.casefold(): errors.append("Part 1 must contain the primary keyword")
    if not has_country_relevance(markdown, row.country): errors.append(country_feedback(row.country))
    if not isinstance(part.get("part1_headings"), list) or not part.get("part1_headings"): errors.append("part1_headings is required")
    if not isinstance(part.get("covered_points"), list) or not part.get("covered_points"): errors.append("covered_points is required")
    if brief and isinstance(brief.get("approved_headings"), list):
        approved = {_normalized_heading(value) for value in brief["approved_headings"]}
        actual = {_normalized_heading(value) for value in part.get("part1_headings", [])}
        if not actual <= approved: errors.append("Part 1 contains headings not present in the brief")
    return errors

def validate_part2(part):
    if not isinstance(part, dict): return ["Part 2 response must be a JSON object"]
    errors = []
    required = ("covered_points", "remaining_markdown", "faqs", "conclusion", "cta")
    if any(field not in part for field in required): errors.append("Part 2 fields are missing")
    markdown = str(part.get("remaining_markdown") or "")
    errors.extend(validate_markdown_quality(markdown))
    if re.search(r"(?m)^#\s+", markdown): errors.append("Part 2 must not contain an H1")
    if re.search(r"(?im)^##\s+(?:frequently asked questions|faqs?|common questions|questions and answers|conclusion|final thoughts|key takeaways|wrapping up)\b", markdown):
        errors.append("Part 2 remaining_markdown must not contain FAQ or conclusion headings")
    faqs = part.get("faqs")
    if not isinstance(faqs, list) or len(faqs) != 5: errors.append("Part 2 must contain exactly 5 FAQs")
    elif any(not isinstance(item, dict) or not str(item.get("question") or "").strip() or not str(item.get("answer") or "").strip() for item in faqs): errors.append("Part 2 FAQ questions and answers are required")
    if not str(part.get("conclusion") or "").strip(): errors.append("Part 2 conclusion is missing")
    if not str(part.get("cta") or "").strip(): errors.append("Part 2 CTA is missing")
    if isinstance(faqs, list) and all(isinstance(item, dict) for item in faqs):
        text = ' '.join([markdown, str(part.get('conclusion') or ''), str(part.get('cta') or '')] + [str(item.get('question') or '') + ' ' + str(item.get('answer') or '') for item in faqs])
        count = blog_word_count({'blog_markdown': text})
        if not 250 <= count <= 900: errors.append(f"Part 2 must contain usable content of 250-900 words including FAQs, conclusion and CTA; received {count}")
    return errors
