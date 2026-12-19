from __future__ import annotations

import re

from googleapiclient.errors import HttpError

from utils.names import sanitize_folder_name

SPREADSHEET_MIME_TYPE = "application/vnd.google-apps.spreadsheet"
SHEET_URL_PREFIX = "https://docs.google.com/spreadsheets/d/"


def extract_spreadsheet_id(value: str | None) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    match = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", text)
    if match:
        return match.group(1)
    if re.fullmatch(r"[a-zA-Z0-9_-]{15,}", text):
        return text
    return None


class ClientSpreadsheetService:
    def __init__(self, drive_api):
        self.api = drive_api

    @staticmethod
    def spreadsheet_url(file_id: str) -> str:
        return f"{SHEET_URL_PREFIX}{file_id}/edit"

    def _get_valid_spreadsheet(self, file_id: str | None):
        if not file_id:
            return None
        try:
            file = self.api.files().get(
                fileId=file_id,
                fields="id,name,mimeType,parents,trashed",
                supportsAllDrives=True,
            ).execute()
        except HttpError as exc:
            if getattr(exc.resp, "status", None) in {404, 410}:
                return None
            raise
        if file.get("trashed") or file.get("mimeType") != SPREADSHEET_MIME_TYPE:
            return None
        return file

    def require_editable_spreadsheet(self, assigned_url: str) -> dict[str, str]:
        file_id = extract_spreadsheet_id(assigned_url)
        if not file_id:
            raise RuntimeError("sheetURL is not a valid Google Spreadsheet URL")
        try:
            file = self.api.files().get(
                fileId=file_id,
                fields="id,name,mimeType,trashed,capabilities(canEdit)",
                supportsAllDrives=True,
            ).execute()
        except HttpError as exc:
            if getattr(exc.resp, "status", None) in {403, 404, 410}:
                raise RuntimeError("Configured client spreadsheet is inaccessible or deleted") from exc
            raise
        if file.get("trashed") or file.get("mimeType") != SPREADSHEET_MIME_TYPE:
            raise RuntimeError("Configured client spreadsheet is inaccessible or deleted")
        if not file.get("capabilities", {}).get("canEdit", True):
            raise RuntimeError("Configured client spreadsheet is not editable by the authenticated Google account")
        return {"id": file_id, "url": self.spreadsheet_url(file_id)}

    def ensure_client_spreadsheet(
        self,
        client_name: str,
        folder_id: str,
        assigned_url: str | None = None,
        known_file_id: str | None = None,
    ) -> dict[str, str | bool]:
        assigned_id = extract_spreadsheet_id(assigned_url)
        file = self._get_valid_spreadsheet(assigned_id)
        if not file and known_file_id and known_file_id != assigned_id:
            file = self._get_valid_spreadsheet(known_file_id)
        if file:
            file_id = file["id"]
            return {"id": file_id, "url": self.spreadsheet_url(file_id), "created": False}

        safe_name = sanitize_folder_name(client_name)
        file = self.api.files().create(
            body={
                "name": f"{safe_name} - Blog Automation",
                "mimeType": SPREADSHEET_MIME_TYPE,
                "parents": [folder_id],
            },
            fields="id,name,mimeType,parents",
            supportsAllDrives=True,
        ).execute()
        file_id = file["id"]
        return {"id": file_id, "url": self.spreadsheet_url(file_id), "created": True}
