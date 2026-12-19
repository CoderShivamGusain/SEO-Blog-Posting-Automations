from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from config.settings import Settings
from services.client_registry_service import ClientRegistryService
from services.client_spreadsheet_service import ClientSpreadsheetService
from services.google_auth_service import GoogleAuthService
from services.google_drive_service import GoogleDriveService
from services.master_sheet_service import MasterRow, MasterSheetService
from services.se_ranking_service import SERankingService

logger = logging.getLogger(__name__)


@dataclass
class SyncSummary:
    projects_found: int = 0
    new_clients: int = 0
    existing_updated: int = 0
    unchanged: int = 0
    failed: int = 0
    missing_registered: int = 0
    spreadsheets_created: int = 0
    spreadsheets_reused: int = 0
    permission_changes: int = 0

    def __str__(self) -> str:
        return (
            "Client synchronization completed\n\n"
            f"SE Ranking projects found: {self.projects_found}\n"
            f"New clients added: {self.new_clients}\n"
            f"Existing clients updated: {self.existing_updated}\n"
            f"Clients unchanged: {self.unchanged}\n"
            f"Failed clients: {self.failed}\n"
            f"Missing registered clients: {self.missing_registered}"
            f"\nClient spreadsheets created: {self.spreadsheets_created}"
            f"\nClient spreadsheets reused: {self.spreadsheets_reused}"
            f"\nClient-sheet permission changes: {self.permission_changes}"
        )


class ClientSyncService:
    def __init__(self, se_ranking, master_sheet, drive, spreadsheets, registry):
        self.se_ranking = se_ranking
        self.master_sheet = master_sheet
        self.drive = drive
        self.spreadsheets = spreadsheets
        self.registry = registry

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    def sync_clients(self) -> SyncSummary:
        self.master_sheet.validate_access()
        self.master_sheet.ensure_headers()
        self.drive.validate_root()
        registry_data = self.registry.load()
        projects = self.se_ranking.list_projects()
        summary = SyncSummary(projects_found=len(projects))
        rows = self.master_sheet.read_rows()
        current_ids = {project.site_id for project in projects}

        for project in projects:
            previous = registry_data.get(project.site_id, {})
            names = {project.project_client, previous.get("projectClient", "")}
            matches = self.master_sheet.find_rows_by_names(rows, names)
            unique_rows = {row.row_number: row for row in matches}
            if len(unique_rows) > 1:
                summary.failed += 1
                logger.error("Ambiguous master rows for SE Ranking site %s", project.site_id)
                continue
            row = next(iter(unique_rows.values()), None)
            try:
                folder = self.drive.ensure_client_folder(project.project_client, previous.get("googleDriveFolderId"))
                spreadsheet = self.spreadsheets.ensure_client_spreadsheet(
                    project.project_client,
                    folder["id"],
                    assigned_url=row.sheet_url if row else "",
                    known_file_id=previous.get("googleSpreadsheetId"),
                )
                if spreadsheet["created"]:
                    summary.spreadsheets_created += 1
                else:
                    summary.spreadsheets_reused += 1
                permission_sync = self.drive.mirror_file_permissions(
                    self.master_sheet.spreadsheet_id,
                    spreadsheet["id"],
                    previous.get("mirroredPermissionIds", []),
                )
                summary.permission_changes += permission_sync["changes"]
                timestamp = f"Sync Clients | Success | {self._timestamp()}"
                if row:
                    values = list(row.values)
                    values[0] = project.project_client
                    values[3] = spreadsheet["url"]
                    values[4] = folder["url"]
                    values[5] = timestamp
                    values[6] = ""
                    self.master_sheet.update_row(row.row_number, values)
                    row.values = values
                    summary.existing_updated += 1
                else:
                    values = [project.project_client, "", "false", spreadsheet["url"], folder["url"], timestamp, ""]
                    row_number = self.master_sheet.append_row(values)
                    row = MasterRow(row_number, values)
                    rows.append(row)
                    summary.new_clients += 1
                registry_data[project.site_id] = {
                    **previous,
                    "projectClient": project.project_client,
                    "domain": project.domain,
                    "isActive": project.is_active,
                    "googleDriveFolderId": folder["id"],
                    "googleDriveFolderURL": folder["url"],
                    "googleSpreadsheetId": spreadsheet["id"],
                    "sheetURL": spreadsheet["url"],
                    "mirroredPermissionIds": permission_sync["managedPermissionIds"],
                }
                self.registry.save(registry_data)
            except Exception as exc:
                summary.failed += 1
                logger.exception("Client sync failed for SE Ranking site %s", project.site_id)
                if row:
                    failed_values = list(row.values)
                    failed_values[6] = str(exc)[:500]
                    try:
                        self.master_sheet.update_row(row.row_number, failed_values)
                    except Exception:
                        logger.exception("Unable to record client error for row %s", row.row_number)

        missing = sorted(set(registry_data) - current_ids)
        summary.missing_registered = len(missing)
        for site_id in missing:
            logger.warning("Registered client site %s was absent from the current SE Ranking response", site_id)
        return summary


def build_client_sync_service(settings: Settings) -> ClientSyncService:
    from services.google_retry import build

    credentials = GoogleAuthService(settings.google_credentials_file, settings.google_token_file).authenticate()
    sheets_api = build("sheets", "v4", credentials=credentials, cache_discovery=False)
    drive_api = build("drive", "v3", credentials=credentials, cache_discovery=False)
    return ClientSyncService(
        SERankingService(settings.se_ranking_api_key),
        MasterSheetService(sheets_api, settings.master_sheet_id, settings.master_sheet_tab),
        GoogleDriveService(drive_api, settings.blogger_docs_root_folder_id),
        ClientSpreadsheetService(drive_api),
        ClientRegistryService(settings.registry_file),
    )
