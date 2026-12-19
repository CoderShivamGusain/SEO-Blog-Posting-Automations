from __future__ import annotations

from dataclasses import dataclass

REQUIRED_HEADERS = [
    "projectClient",
    "ClientDetails",
    "workingStatus",
    "sheetURL",
    "googleDriveFolderURL",
    "lastRun",
    "lastError",
]


@dataclass
class MasterRow:
    row_number: int
    values: list[str]

    @property
    def project_client(self) -> str:
        return self.values[0].strip()

    @property
    def client_details(self) -> str:
        return self.values[1].strip()

    @property
    def working_status(self) -> str:
        return self.values[2].strip()

    @property
    def sheet_url(self) -> str:
        return self.values[3].strip()

    @property
    def google_drive_folder_url(self) -> str:
        return self.values[4].strip()

    @property
    def last_run(self) -> str:
        return self.values[5].strip()

    @property
    def last_error(self) -> str:
        return self.values[6].strip()


class MasterSheetService:
    def __init__(self, sheets_api, spreadsheet_id: str, tab_name: str):
        self.api = sheets_api
        self.spreadsheet_id = spreadsheet_id
        self.tab_name = tab_name

    @property
    def quoted_tab(self) -> str:
        return "'" + self.tab_name.replace("'", "''") + "'"

    def validate_access(self) -> None:
        try:
            metadata = self.api.spreadsheets().get(spreadsheetId=self.spreadsheet_id).execute()
        except Exception as exc:
            raise RuntimeError("SEO Automation Master spreadsheet is inaccessible") from exc
        tabs = [sheet.get("properties", {}).get("title") for sheet in metadata.get("sheets", [])]
        if self.tab_name not in tabs:
            raise RuntimeError(f'Master tab "{self.tab_name}" was not found')

    def ensure_headers(self) -> None:
        result = self.api.spreadsheets().values().get(
            spreadsheetId=self.spreadsheet_id,
            range=f"{self.quoted_tab}!A1:G1",
        ).execute()
        actual = result.get("values", [])
        actual_headers = actual[0] if actual else []
        if not actual_headers or not any(str(value).strip() for value in actual_headers):
            self.api.spreadsheets().values().update(
                spreadsheetId=self.spreadsheet_id,
                range=f"{self.quoted_tab}!A1:G1",
                valueInputOption="RAW",
                body={"values": [REQUIRED_HEADERS]},
            ).execute()
            self._format_headers()
            return
        if actual_headers == [
            "projectClient",
            "workingStatus",
            "sheetURL",
            "googleDriveFolderURL",
            "lastRun",
            "lastError",
        ]:
            self._insert_client_details_column()
            self.api.spreadsheets().values().update(
                spreadsheetId=self.spreadsheet_id,
                range=f"{self.quoted_tab}!A1:G1",
                valueInputOption="RAW",
                body={"values": [REQUIRED_HEADERS]},
            ).execute()
            self._format_headers()
            return
        if actual_headers != REQUIRED_HEADERS:
            raise RuntimeError(
                "Master sheet headers do not match. "
                f"Expected {REQUIRED_HEADERS}; actual {actual_headers}. Existing content was not changed."
            )

    def _sheet_id(self) -> int:
        metadata = self.api.spreadsheets().get(spreadsheetId=self.spreadsheet_id).execute()
        return next(
            sheet["properties"]["sheetId"]
            for sheet in metadata.get("sheets", [])
            if sheet.get("properties", {}).get("title") == self.tab_name
        )

    def _insert_client_details_column(self) -> None:
        self.api.spreadsheets().batchUpdate(
            spreadsheetId=self.spreadsheet_id,
            body={
                "requests": [{
                    "insertDimension": {
                        "range": {
                            "sheetId": self._sheet_id(),
                            "dimension": "COLUMNS",
                            "startIndex": 1,
                            "endIndex": 2,
                        },
                        "inheritFromBefore": False,
                    }
                }]
            },
        ).execute()

    def _format_headers(self) -> None:
        sheet_id = self._sheet_id()
        requests = [
            {
                "repeatCell": {
                    "range": {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": 7},
                    "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                    "fields": "userEnteredFormat.textFormat.bold",
                }
            },
            {"updateSheetProperties": {"properties": {"sheetId": sheet_id, "gridProperties": {"frozenRowCount": 1}}, "fields": "gridProperties.frozenRowCount"}},
        ]
        self.api.spreadsheets().batchUpdate(spreadsheetId=self.spreadsheet_id, body={"requests": requests}).execute()

    def read_rows(self) -> list[MasterRow]:
        result = self.api.spreadsheets().values().get(
            spreadsheetId=self.spreadsheet_id,
            range=f"{self.quoted_tab}!A2:G",
        ).execute()
        rows = []
        for index, raw in enumerate(result.get("values", []), start=2):
            values = [str(value) for value in raw[:7]] + [""] * max(0, 7 - len(raw))
            rows.append(MasterRow(index, values))
        return rows

    def append_row(self, values: list[str]) -> int:
        result = self.api.spreadsheets().values().append(
            spreadsheetId=self.spreadsheet_id,
            range=f"{self.quoted_tab}!A:G",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [values]},
        ).execute()
        updated_range = result.get("updates", {}).get("updatedRange", "")
        try:
            return int(updated_range.rsplit("!", 1)[-1].split(":", 1)[0][1:])
        except (ValueError, IndexError):
            return 0

    def update_row(self, row_number: int, values: list[str]) -> None:
        self.api.spreadsheets().values().update(
            spreadsheetId=self.spreadsheet_id,
            range=f"{self.quoted_tab}!A{row_number}:G{row_number}",
            valueInputOption="USER_ENTERED",
            body={"values": [values]},
        ).execute()

    def find_rows_by_names(self, rows: list[MasterRow], names: set[str]) -> list[MasterRow]:
        wanted = {name.strip().casefold() for name in names if name and name.strip()}
        return [row for row in rows if row.project_client.casefold() in wanted]
