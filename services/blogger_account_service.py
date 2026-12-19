from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from services.google_retry import build

from services.blogger_service import BloggerService
from services.google_auth_service import GoogleAuthService

BLOGGER_SCOPES = ["https://www.googleapis.com/auth/blogger"]


class BloggerAccountService:
    def __init__(self, credentials_file: Path, accounts_dir: Path):
        self.credentials_file = credentials_file
        self.directory = accounts_dir
        self.metadata_file = accounts_dir / "accounts.json"

    def list_accounts(self) -> list[dict]:
        if not self.metadata_file.exists():
            return []
        try:
            payload = json.loads(self.metadata_file.read_text(encoding="utf-8"))
        except (ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Blogger account list is invalid: {exc}") from exc
        return list(payload.get("accounts", []))

    def connect(self, label: str, account_id: str | None = None, force: bool = False) -> dict:
        account_id = account_id or uuid.uuid4().hex[:12]
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", account_id)
        token = self.directory / f"{safe_id}.json"
        GoogleAuthService(self.credentials_file, token, BLOGGER_SCOPES).authenticate(force_reauth=force)
        accounts = [item for item in self.list_accounts() if item.get("id") != safe_id]
        account = {"id": safe_id, "label": label, "tokenFile": token.name}
        accounts.append(account)
        self._save(accounts)
        return account

    def remove(self, account_id: str) -> None:
        accounts = self.list_accounts()
        target = next((item for item in accounts if item.get("id") == account_id), None)
        if target:
            token = self.directory / str(target.get("tokenFile", ""))
            if token.is_file() and token.parent.resolve() == self.directory.resolve():
                token.unlink()
        self._save([item for item in accounts if item.get("id") != account_id])

    def reconnect(self, account: dict) -> dict:
        return self.connect(str(account["label"]), str(account["id"]), force=True)

    def service_for(self, account: dict) -> BloggerService:
        token = self.directory / str(account["tokenFile"])
        credentials = GoogleAuthService(self.credentials_file, token, BLOGGER_SCOPES).authenticate()
        return BloggerService(build("blogger", "v3", credentials=credentials, cache_discovery=False))

    def _save(self, accounts: list[dict]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        temporary = self.metadata_file.with_suffix(".tmp")
        temporary.write_text(json.dumps({"accounts": accounts}, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.metadata_file)
