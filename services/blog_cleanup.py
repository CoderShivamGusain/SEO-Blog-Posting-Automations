"""Conservative article repairs: never invent facts or reconstruct cut-off JSON."""
import re
from services.blog_validation import blog_word_count, has_country_relevance


def count(text):
    return blog_word_count({"blog_markdown": text})


def _merge_sections(text, level):
    """Merge equal headings within one parent, keeping distinct content."""
    marker = '#' * level
    pattern = rf'(?m)(?=^{marker}[ \t]+)'
    sections, order = {}, []
    for chunk in re.split(pattern, text):
        match = re.match(rf'^{marker}[ \t]+([^\n]+)\n?', chunk)
        key = re.sub(r'\W+', ' ', match[1]).strip().casefold() if match else ''
        if key not in sections:
            sections[key] = chunk.rstrip()
            order.append(key)
        else:
            body = chunk[match.end():].strip() if match else chunk.strip()
            if body and body not in sections[key]: sections[key] += '\n\n' + body
    # H3 labels may repeat under different H2 parents; merge only inside a parent.
    if level == 2:
        for key in order:
            sections[key] = _merge_sections(sections[key], 3)
    return '\n\n'.join(sections[key] for key in order if sections[key])


def clean_markdown(text):
    text = str(text or "").strip()
    text = re.sub(r"(?im)^##\s+introduction\s*\n?", "", text)
    text = re.sub(r"(?m)^\s*(?:---+|\*\*\*+)\s*$", "", text)
    text = re.sub(r"(?i)\b(?:part\s*[12]|next\s+part|next\s+section\s+of\s+this\s+series|this\s+series)\b", "this article", text)
    text = _merge_sections(text, 2)
    # Deduplicate paragraphs within each section, never empty a different section.
    seen, blocks = set(), []
    terminal = False
    for block in text.split("\n\n"):
        if block.lstrip().startswith('#'): seen.clear()
        if re.match(r'^##\s+(?:Frequently Asked Questions|Conclusion)\b', block, re.I): terminal = True
        key = re.sub(r"\s+", " ", block).strip().casefold()
        if key and (terminal or block.lstrip().startswith("#") or key not in seen): blocks.append(block)
        seen.add(key)
    return "\n\n".join(blocks)


def ensure_country(text, row):
    if has_country_relevance(text, row.country): return text
    sentence = (f"For readers in {row.country.strip()}, evaluating {row.topic.rstrip('.')} "
                "starts with checking how the guidance applies to their own circumstances "
                "and confirming relevant local requirements with a qualified adviser.")
    heading = re.match(r"^#\s+[^\n]+", text)
    if heading: return text[:heading.end()] + "\n\n" + sentence + "\n\n" + text[heading.end():].strip()
    return sentence + "\n\n" + text


def ensure_keywords(text, row):
    keywords = [row.primary_keyword, *row.secondary_keywords]
    missing = list(dict.fromkeys(k.strip() for k in keywords if k.strip() and k.strip().casefold() not in text.casefold()))
    if not missing: return text
    addition = "When reviewing the available options, consider how " + ", ".join(missing) + " relate to your objectives and practical constraints."
    pos = text.find("## Conclusion")
    return text[:pos] + addition + "\n\n" + text[pos:] if pos >= 0 else text + "\n\n" + addition


def compact(text, maximum, protected=()):
    """Remove complete sentences only; keep punctuation, links, headings and keywords."""
    blocks = text.split("\n\n")
    for index in sorted(range(len(blocks)), key=lambda i: count(blocks[i]), reverse=True):
        if count("\n\n".join(blocks)) <= maximum: break
        if blocks[index].lstrip().startswith(("#", "-", "*")): continue
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", blocks[index])
        for pos in range(len(sentences) - 1, 0, -1):
            sentence = sentences[pos]
            if any(k and k.casefold() in sentence.casefold() for k in protected): continue
            if count(" ".join(sentences[:pos] + sentences[pos+1:])) < 30: continue
            candidate = " ".join(sentences[:pos] + sentences[pos+1:])
            blocks[index] = candidate
            sentences.pop(pos)
            if count("\n\n".join(blocks)) <= maximum: break
    return "\n\n".join(blocks)


def expand_short(text, minimum, row):
    """One practical paragraph for a small shortfall; larger gaps need model revision."""
    paragraph = (f"Before acting on {row.primary_keyword or row.topic}, define the outcome you want "
                 "and list the information you still need. Compare the available options against "
                 "your budget, available time, and ability to maintain the chosen approach. "
                 "Record assumptions separately from verified facts, and seek clarification where "
                 "a decision depends on uncertain information. Review the results after implementation "
                 "so you can adjust the approach when your circumstances change.")
    if 0 < minimum - count(text) <= count(paragraph) and paragraph not in text:
        pos = text.find("## Conclusion")
        return text[:pos] + paragraph + "\n\n" + text[pos:] if pos >= 0 else text + "\n\n" + paragraph
    return text


def normalize_part1(value, row):
    if not isinstance(value, dict): return value
    value = dict(value)
    text = ensure_country(clean_markdown(value.get("markdown")), row)
    approved = {re.sub(r"\W+", " ", str(item)).strip().casefold(): str(item).strip() for item in value.get("part1_headings", []) if str(item).strip()}
    def fix_heading(match):
        title = match.group(1).strip()
        normalized = re.sub(r"\W+", " ", title).strip().casefold()
        stripped = re.sub(r"\s+(?:first|second)\s+half$|\s+part\s+(?:one|two)$", "", normalized).strip()
        return "## " + approved.get(stripped, title)
    text = re.sub(r"(?m)^##\s+(.+?)\s*$", fix_heading, text)
    if row.primary_keyword.strip() and row.primary_keyword.strip().casefold() not in text.casefold():
        text += f"\n\nA useful starting point for {row.primary_keyword.strip()} is to define your objectives and evaluate the available options."
    text = compact(text, 600, [row.primary_keyword, row.country])
    value["markdown"] = expand_short(text, 450, row)
    return value
