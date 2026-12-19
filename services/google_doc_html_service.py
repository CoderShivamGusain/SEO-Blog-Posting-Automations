from __future__ import annotations

import html
from urllib.parse import urlparse


class GoogleDocHtmlService:
    def __init__(self, docs_api):
        self.api = docs_api

    def convert(self, document_id: str, fallback_title: str) -> tuple[str, str]:
        document = self.api.documents().get(documentId=document_id).execute()
        title = fallback_title
        output, open_list = [], None
        for element in document.get("body", {}).get("content", []):
            paragraph = element.get("paragraph")
            if not paragraph:
                continue
            style = paragraph.get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
            text = self._runs(paragraph.get("elements", []))
            plain = "".join(item.get("textRun", {}).get("content", "") for item in paragraph.get("elements", [])).strip()
            if not plain:
                continue
            if style == "TITLE":
                title = plain
                continue
            if plain.casefold().startswith(("meta title:", "meta description:")):
                continue
            bullet = paragraph.get("bullet")
            if bullet:
                if open_list != "ul":
                    if open_list: output.append(f"</{open_list}>")
                    output.append("<ul>")
                    open_list = "ul"
                output.append(f"<li>{text}</li>")
                continue
            if open_list:
                output.append(f"</{open_list}>")
                open_list = None
            tag = {"HEADING_1": "h1", "HEADING_2": "h2", "HEADING_3": "h3"}.get(style, "p")
            output.append(f"<{tag}>{text}</{tag}>")
        if open_list: output.append(f"</{open_list}>")
        if not output:
            raise RuntimeError("Google Doc contains no publishable content")
        return title, "\n".join(output)

    @staticmethod
    def _runs(elements: list[dict]) -> str:
        output = []
        for element in elements:
            run = element.get("textRun", {})
            value = html.escape(str(run.get("content", "")).rstrip("\n"))
            if not value: continue
            style = run.get("textStyle", {})
            link = style.get("link", {}).get("url", "")
            if link and urlparse(link).scheme in {"http", "https", "mailto"}:
                value = f'<a href="{html.escape(link, quote=True)}">{value}</a>'
            if style.get("italic"): value = f"<em>{value}</em>"
            if style.get("bold"): value = f"<strong>{value}</strong>"
            output.append(value)
        return "".join(output)
