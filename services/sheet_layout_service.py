from __future__ import annotations

from dataclasses import dataclass, field

from services.google_retry import build

from config.settings import Settings
from services.blog_workflow_sheet_service import BlogWorkflowSheetService
from services.client_spreadsheet_service import ClientSpreadsheetService
from services.google_auth_service import GoogleAuthService
from services.master_sheet_service import MasterRow, MasterSheetService


@dataclass
class LayoutClient:
    project_client: str
    row: MasterRow


@dataclass
class SheetLayoutSummary:
    refreshed: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        lines = ["Monthly sheet layout refresh finished", "", f"Refreshed: {len(self.refreshed)}", f"Failed: {len(self.failures)}"]
        if self.refreshed:
            lines.append("Clients: " + ", ".join(self.refreshed))
        if self.failures:
            lines.append("Errors: " + "; ".join(self.failures[:5]))
        return "\n".join(lines)


class SheetLayoutService:
    def __init__(self, master, spreadsheets, workflow_sheet):
        self.master = master
        self.spreadsheets = spreadsheets
        self.workflow_sheet = workflow_sheet

    def list_active_clients(self) -> list[LayoutClient]:
        self.master.validate_access()
        self.master.ensure_headers()
        return [
            LayoutClient(row.project_client, row)
            for row in self.master.read_rows()
            if row.working_status.casefold() in {"true", "yes", "1"}
        ]

    def run(self, clients: list[LayoutClient]) -> SheetLayoutSummary:
        summary = SheetLayoutSummary()
        for client in clients:
            try:
                sheet_url = client.row.sheet_url
                if not sheet_url:
                    raise RuntimeError("sheetURL is empty; run Sync clients first")
                sheet_id = self.spreadsheets.require_editable_spreadsheet(sheet_url)["id"]
                self.workflow_sheet.ensure_workflow_tab(sheet_id)
                summary.refreshed.append(client.project_client)
            except Exception as exc:
                summary.failures.append(f"{client.project_client}: {exc}")
        return summary


def build_sheet_layout_service(settings: Settings) -> SheetLayoutService:
    credentials = GoogleAuthService(settings.google_credentials_file, settings.google_token_file).authenticate()
    sheets = build("sheets", "v4", credentials=credentials, cache_discovery=False)
    drive = build("drive", "v3", credentials=credentials, cache_discovery=False)
    return SheetLayoutService(
        MasterSheetService(sheets, settings.master_sheet_id, settings.master_sheet_tab),
        ClientSpreadsheetService(drive),
        BlogWorkflowSheetService(sheets),
    )
