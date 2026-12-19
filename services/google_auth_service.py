from __future__ import annotations

import json
from pathlib import Path

from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/blogger",
]


class GoogleAuthService:
    def __init__(self, credentials_file: Path, token_file: Path, scopes: list[str] | None = None):
        self.credentials_file = credentials_file
        self.token_file = token_file
        self.scopes = scopes or SCOPES

    def authenticate(self, force_reauth: bool = False) -> Credentials:
        credentials = None
        if self.token_file.exists() and not force_reauth:
            try:
                credentials = Credentials.from_authorized_user_file(str(self.token_file), self.scopes)
            except (ValueError, json.JSONDecodeError) as exc:
                raise RuntimeError(f"Google OAuth token is invalid at {self.token_file}; remove it and authorize again") from exc
        if credentials and credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(Request())
            except RefreshError:
                credentials = None
        if credentials and not credentials.has_scopes(self.scopes):
            credentials = None
        if not credentials or not credentials.valid:
            flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_file), self.scopes)
            credentials = flow.run_local_server(port=0, open_browser=True)
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        self.token_file.write_text(credentials.to_json(), encoding="utf-8")
        return credentials
