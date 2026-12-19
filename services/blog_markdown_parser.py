from __future__ import annotations

import re


def _clean_inline(value: str) -> str:
    value = re.sub(r"!\[([^]]*)\]\([^)]+\)", r"\1", value)
    value = re.sub(r"\[([^]]+)\]\(([^)]+)\)", r"\1 (\2)", value)
    value = re.sub(r"(\*\*|__|\*|_|~~|`)", "", value)
    return value.strip()


def parse_blog_markdown(markdown: str) -> dict:
    if not isinstance(markdown, str) or not markdown.strip():
        raise ValueError("Local LLM returned an empty Markdown article")
    text = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", markdown.strip(), flags=re.I)
    lines = text.splitlines()
    title = ""
    introduction: list[str] = []
    sections: list[dict] = []
    faqs: list[dict] = []
    conclusion: list[str] = []
    current_section = None
    current_faq = None
    mode = "introduction"
    paragraph: list[str] = []

    def flush_paragraph():
        nonlocal paragraph
        value = _clean_inline(" ".join(item.strip() for item in paragraph if item.strip()))
        paragraph = []
        if not value:
            return
        if mode == "faq" and current_faq is not None:
            current_faq["answer"] = (current_faq.get("answer", "") + " " + value).strip()
        elif mode == "conclusion":
            conclusion.append(value)
        elif current_section is not None:
            current_section["paragraphs"].append(value)
        else:
            introduction.append(value)

    for raw in lines:
        line = raw.strip()
        heading = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
        if heading:
            flush_paragraph()
            level, value = len(heading.group(1)), _clean_inline(heading.group(2))
            if level == 1:
                if title:
                    raise ValueError("Markdown article contains more than one H1")
                title = value
                mode = "introduction"
            elif level == 2 and ("frequently asked" in value.casefold() or "faq" in value.casefold()):
                mode, current_section, current_faq = "faq", None, None
            elif level == 2 and "conclusion" in value.casefold():
                mode, current_section, current_faq = "conclusion", None, None
            elif mode == "faq" and level == 3:
                current_faq = {"question": value, "answer": ""}
                faqs.append(current_faq)
            else:
                mode = "section"
                current_section = {"heading": value, "level": level, "paragraphs": [], "bullets": []}
                sections.append(current_section)
            continue
        bullet = re.match(r"^(?:[-*+] |\d+[.)] )(.*)$", line)
        if bullet and current_section is not None and mode == "section":
            flush_paragraph()
            current_section["bullets"].append(_clean_inline(bullet.group(1)))
        elif not line:
            flush_paragraph()
        else:
            paragraph.append(line)
    flush_paragraph()

    if not title:
        raise ValueError("Markdown article must begin with one H1 title")
    if not introduction:
        raise ValueError("Markdown article has no introduction before its first H2")
    meta_description = " ".join(introduction)
    if len(meta_description) > 160:
        meta_description = meta_description[:157].rsplit(" ", 1)[0] + "..."
    return {
        "title": title,
        "meta_title": title[:60],
        "meta_description": meta_description,
        "introduction": introduction,
        "sections": sections,
        "faqs": faqs,
        "conclusion": conclusion,
        "call_to_action": conclusion[-1] if conclusion else "",
    }
