from __future__ import annotations

from googleapiclient.errors import HttpError

DOC_MIME_TYPE = "application/vnd.google-apps.document"


class GoogleDocService:
    def __init__(self, drive_api, docs_api):
        self.drive = drive_api
        self.docs = docs_api

    def valid_document(self, document_id: str, folder_id: str | None = None) -> bool:
        if not document_id:
            return False
        try:
            item = self.drive.files().get(
                fileId=document_id,
                fields="id,mimeType,trashed,parents",
                supportsAllDrives=True,
            ).execute()
        except HttpError as exc:
            if getattr(exc.resp, "status", None) == 404:
                return False
            raise RuntimeError(f"Google Drive validation failed: {exc}") from exc
        if item.get("trashed") or item.get("mimeType") != DOC_MIME_TYPE:
            return False
        return not folder_id or folder_id in item.get("parents", [])

    def create_formatted(self, blog: dict, folder_id: str) -> dict[str, str]:
        try:
            file = self.drive.files().create(
                body={"name": blog["title"], "mimeType": DOC_MIME_TYPE, "parents": [folder_id]},
                fields="id,name,parents",
                supportsAllDrives=True,
            ).execute()
            document_id = file["id"]
        except Exception as exc:
            raise RuntimeError(f"Google Docs document creation failed: {exc}") from exc
        try:
            text, styles, bullets, bolds = self._render(blog)
            requests = [{"insertText": {"location": {"index": 1}, "text": text}}]
            for start, end, named_style in styles:
                requests.append({"updateParagraphStyle": {
                    "range": {"startIndex": start, "endIndex": end},
                    "paragraphStyle": {"namedStyleType": named_style},
                    "fields": "namedStyleType",
                }})
            for start, end in bullets:
                requests.append({"createParagraphBullets": {
                    "range": {"startIndex": start, "endIndex": end},
                    "bulletPreset": "BULLET_DISC_CIRCLE_SQUARE",
                }})
            for start, end in bolds:
                requests.append({"updateTextStyle": {
                    "range": {"startIndex": start, "endIndex": end},
                    "textStyle": {"bold": True},
                    "fields": "bold",
                }})
            self.docs.documents().batchUpdate(
                documentId=document_id, body={"requests": requests}
            ).execute()
        except Exception as exc:
            try:
                self.drive.files().update(
                    fileId=document_id, body={"trashed": True}, supportsAllDrives=True
                ).execute()
            except Exception:
                pass
            raise RuntimeError(f"Google Docs formatting failed: {exc}") from exc
        return {
            "id": document_id,
            "url": f"https://docs.google.com/document/d/{document_id}/edit",
        }

    @staticmethod
    def _render(blog: dict):
        parts, styles, bullets, bolds = [], [], [], []
        index = 1

        def add(text: str, style: str | None = None, bold_prefix: str | None = None):
            nonlocal index
            value = str(text).strip() + "\n"
            start = index
            parts.append(value)
            index += len(value)
            if style:
                styles.append((start, index, style))
            if bold_prefix:
                bolds.append((start, start + len(bold_prefix)))

        add(blog["title"], "TITLE")
        add(f"Meta title: {blog['meta_title']}", bold_prefix="Meta title:")
        add(f"Meta description: {blog['meta_description']}", bold_prefix="Meta description:")
        add("Introduction", "HEADING_1")
        for paragraph in blog["introduction"]:
            add(paragraph)
        for section in blog["sections"]:
            add(section["heading"], "HEADING_2" if section["level"] == 2 else "HEADING_3")
            for paragraph in section["paragraphs"]:
                add(paragraph)
            if section.get("bullets"):
                bullet_start = index
                for item in section["bullets"]:
                    add(item)
                bullets.append((bullet_start, index))
        add("Frequently Asked Questions", "HEADING_1")
        for faq in blog["faqs"]:
            add(faq["question"], "HEADING_3")
            add(faq["answer"])
        add("Conclusion", "HEADING_1")
        for paragraph in blog["conclusion"]:
            add(paragraph)
        if blog["call_to_action"] not in blog["conclusion"]:
            add("Call to Action", "HEADING_1")
            add(blog["call_to_action"])
        return "".join(parts), styles, bullets, bolds
