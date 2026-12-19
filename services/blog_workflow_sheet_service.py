from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

WORKFLOW_TAB = "Blog Workflow"
WORKFLOW_HEADERS = [
    "Publish Status", "Service / Practice Area", "Blog Topic", "Explanation",
    "Primary Keyword", "Secondary Keywords", "Service", "ApproveKeyword",
    "publishSite", "GeneratedBlog", "ApprovedBlog", "Posted", "Country", "Last Status", "Last Updated",
    "Blogger Post ID", "Published URL", "Published At", "Published By", "Publish Mode",
]
PRE_SITES_WORKFLOW_HEADERS = [header for header in WORKFLOW_HEADERS if header != "publishSite"]
OLD_SITES_WORKFLOW_HEADERS = ["Sites" if header == "publishSite" else header for header in WORKFLOW_HEADERS]
LEGACY_WORKFLOW_HEADERS = PRE_SITES_WORKFLOW_HEADERS[:11]
COUNTRY_WORKFLOW_HEADERS = PRE_SITES_WORKFLOW_HEADERS[:12]
STATUS_WORKFLOW_HEADERS = PRE_SITES_WORKFLOW_HEADERS[:14]


@dataclass
class ExistingWorkflowData:
    topics: list[str]
    primary_keywords: list[str]


@dataclass
class ApprovedBlogRow:
    row_number: int
    practice_area: str
    topic: str
    explanation: str
    primary_keyword: str
    secondary_keywords: list[str]
    service: str
    approve_keyword: str
    generated_blog: str
    country: str


@dataclass
class PublishableBlogRow:
    row_number: int
    topic: str
    generated_blog: str
    approved_blog: str
    posted: str
    publish_site: str
    blogger_post_id: str


class BlogWorkflowSheetService:
    def __init__(self, sheets_api):
        self.api = sheets_api
        self.tab_name = WORKFLOW_TAB

    def ensure_workflow_tab(self, spreadsheet_id: str) -> None:
        self.tab_name = datetime.now().strftime("%B %Y")
        metadata = self.api.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        sheets = metadata.get("sheets", [])
        target = next((s for s in sheets if s.get("properties", {}).get("title") == self.tab_name), None)
        if not target:
            if len(sheets) == 1:
                props = sheets[0].get("properties", {})
                values = self.api.spreadsheets().values().get(
                    spreadsheetId=spreadsheet_id, range=f"'{props.get('title')}'!A1:T2"
                ).execute().get("values", [])
                if not values:
                    self.api.spreadsheets().batchUpdate(
                        spreadsheetId=spreadsheet_id,
                        body={"requests": [{"updateSheetProperties": {"properties": {"sheetId": props["sheetId"], "title": self.tab_name}, "fields": "title"}}]},
                    ).execute()
                    target = {"properties": {**props, "title": self.tab_name}}
            if not target:
                result = self.api.spreadsheets().batchUpdate(
                    spreadsheetId=spreadsheet_id,
                    body={"requests": [{"addSheet": {"properties": {"title": self.tab_name}}}]},
                ).execute()
                target = result["replies"][0]["addSheet"]
        sheet_id = target["properties"]["sheetId"]
        response = self.api.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!A1:T1"
        ).execute()
        actual = response.get("values", [])
        actual_headers = actual[0] if actual else []
        if not actual_headers:
            self.api.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"'{self.tab_name}'!A1:T1",
                valueInputOption="RAW",
                body={"values": [WORKFLOW_HEADERS]},
            ).execute()
        elif tuple(actual_headers) in {tuple(OLD_SITES_WORKFLOW_HEADERS), tuple(WORKFLOW_HEADERS[:11]), tuple(WORKFLOW_HEADERS[:12]), tuple(WORKFLOW_HEADERS[:14])}:
            self.api.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!A1:T1",
                valueInputOption="RAW", body={"values": [WORKFLOW_HEADERS]},
            ).execute()
        elif tuple(actual_headers) in {tuple(LEGACY_WORKFLOW_HEADERS), tuple(COUNTRY_WORKFLOW_HEADERS), tuple(STATUS_WORKFLOW_HEADERS), tuple(PRE_SITES_WORKFLOW_HEADERS)}:
            self._insert_sites_column(spreadsheet_id, sheet_id)
        elif actual_headers != WORKFLOW_HEADERS:
            raise RuntimeError(f"Blog Workflow headers do not match. Expected {WORKFLOW_HEADERS}; actual {actual_headers}")
        self._format(spreadsheet_id, sheet_id)

    def _insert_sites_column(self, spreadsheet_id: str, sheet_id: int) -> None:
        self.api.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [{"insertDimension": {"range": {
                "sheetId": sheet_id, "dimension": "COLUMNS", "startIndex": 8, "endIndex": 9,
            }, "inheritFromBefore": True}}]},
        ).execute()
        self.api.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!A1:T1",
            valueInputOption="RAW", body={"values": [WORKFLOW_HEADERS]},
        ).execute()
        rows = self.api.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!A2:T"
        ).execute().get("values", [])
        if rows:
            self.api.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!I2:I{len(rows) + 1}",
                valueInputOption="RAW", body={"values": [["none"] for _ in rows]},
            ).execute()
            # Existing values need an explicit validation update: inserting a
            # column can preserve the neighbouring cell format but not its
            # dropdown UI on rows that already contain data.
            self.api.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"requests": [{"setDataValidation": {"range": {
                    "sheetId": sheet_id, "startRowIndex": 1, "endRowIndex": len(rows) + 1,
                    "startColumnIndex": 8, "endColumnIndex": 9,
                }, "rule": self._sites_dropdown()}}]},
            ).execute()

    def _format(self, spreadsheet_id: str, sheet_id: int) -> None:
        dropdown = {
            "condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": "no"}, {"userEnteredValue": "yes"}]},
            "strict": True,
            "showCustomUi": True,
        }
        requests = [
            {"repeatCell": {"range": {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": 20}, "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}}, "fields": "userEnteredFormat.textFormat.bold"}},
            {"updateSheetProperties": {"properties": {"sheetId": sheet_id, "gridProperties": {"frozenRowCount": 1}}, "fields": "gridProperties.frozenRowCount"}},
            {"setBasicFilter": {"filter": {"range": {"sheetId": sheet_id, "startRowIndex": 0, "startColumnIndex": 0, "endColumnIndex": 20}}}},
            {"repeatCell": {"range": {"sheetId": sheet_id, "startRowIndex": 1, "startColumnIndex": 2, "endColumnIndex": 4}, "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP"}}, "fields": "userEnteredFormat.wrapStrategy"}},
            {"repeatCell": {"range": {"sheetId": sheet_id, "startRowIndex": 1, "startColumnIndex": 5, "endColumnIndex": 6}, "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP"}}, "fields": "userEnteredFormat.wrapStrategy"}},
        ]
        # ApproveKeyword=H, ApprovedBlog=K and Posted=L. GeneratedBlog=J is a
        # Google Doc URL and must never receive a yes/no dropdown.
        for column in (7, 10, 11):
            requests.append({"setDataValidation": {"range": {"sheetId": sheet_id, "startRowIndex": 1, "endRowIndex": 10000, "startColumnIndex": column, "endColumnIndex": column + 1}, "rule": dropdown}})
        requests.append({"setDataValidation": {"range": {"sheetId": sheet_id, "startRowIndex": 1, "endRowIndex": 10000, "startColumnIndex": 9, "endColumnIndex": 10}, "rule": None}})
        requests.append({"setDataValidation": {"range": {"sheetId": sheet_id, "startRowIndex": 1, "endRowIndex": 10000, "startColumnIndex": 8, "endColumnIndex": 9}, "rule": self._sites_dropdown()}})
        self.api.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": requests}).execute()

    @staticmethod
    def _sites_dropdown() -> dict:
        return {
            "condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": value} for value in ("none", "blogger", "dev.to", "tumblr", "substack")]},
            "strict": True, "showCustomUi": True,
        }

    def read_existing(self, spreadsheet_id: str) -> ExistingWorkflowData:
        values = self.api.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!A2:L"
        ).execute().get("values", [])
        topics, primaries = [], []
        for row in values:
            padded = list(row) + [""] * (12 - len(row))
            if str(padded[2]).strip(): topics.append(str(padded[2]).strip())
            if str(padded[4]).strip(): primaries.append(str(padded[4]).strip())
        return ExistingWorkflowData(topics, primaries)

    def read_all_proposal_history(self, spreadsheet_id: str) -> list[dict[str, str]]:
        """Read keyword/topic pairs from every monthly workflow tab for one-time history backfill."""
        metadata = self.api.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
        history = []
        for sheet in metadata.get("sheets", []):
            title = str(sheet.get("properties", {}).get("title") or "").strip()
            if not title:
                continue
            quoted_title = title.replace("'", "''")
            values = self.api.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id, range=f"'{quoted_title}'!C2:E"
            ).execute().get("values", [])
            for row in values:
                padded = list(row) + [""] * (3 - len(row))
                topic = str(padded[0]).strip()
                primary = str(padded[2]).strip()
                if topic:
                    history.append({"primaryKeyword": primary, "topic": topic})
        return history

    def append_proposals(self, spreadsheet_id: str, proposals: list[dict]) -> int:
        if not proposals:
            return 0
        updated_at = self._timestamp()
        rows = [[
            "", p["practice_area"], p["title"], p["explanation"], p["primary_keyword"],
            ", ".join(p["secondary_keywords"]), p["service"], "no", "none", "", "no", "no",
            str(p.get("country") or "").strip(),
            "Proposal Added", updated_at,
        ] for p in proposals]
        self.api.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=f"'{self.tab_name}'!A:O",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": rows},
        ).execute()
        return len(rows)

    def read_blog_rows(self, spreadsheet_id: str) -> list[ApprovedBlogRow]:
        try:
            values = self.api.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!A2:M"
            ).execute().get("values", [])
        except Exception as exc:
            raise RuntimeError(f"Google Sheets row reading failed: {exc}") from exc
        rows = []
        for row_number, row in enumerate(values, start=2):
            padded = list(row) + [""] * (13 - len(row))
            rows.append(ApprovedBlogRow(
                row_number=row_number,
                practice_area=str(padded[1]).strip(),
                topic=str(padded[2]).strip(),
                explanation=str(padded[3]).strip(),
                primary_keyword=str(padded[4]).strip(),
                secondary_keywords=[item.strip() for item in str(padded[5]).split(",") if item.strip()],
                service=str(padded[6]).strip(),
                approve_keyword=str(padded[7]).strip(),
                generated_blog=str(padded[9]).strip(),
                country=str(padded[12]).strip(),
            ))
        return rows

    def update_generated_blog(self, spreadsheet_id: str, row_number: int, url: str) -> None:
        try:
            self.api.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"'{self.tab_name}'!J{row_number}",
                valueInputOption="RAW",
                body={"values": [[url]]},
            ).execute()
            self.update_row_status(spreadsheet_id, row_number, "Blog Generated")
        except Exception as exc:
            raise RuntimeError(f"Google Sheets GeneratedBlog update failed for row {row_number}: {exc}") from exc

    def sync_countries(self, spreadsheet_id: str, country_by_keyword: dict[str, str]) -> int:
        values = self.api.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!E2:M"
        ).execute().get("values", [])
        updates = []
        normalized = {" ".join(key.casefold().split()): value for key, value in country_by_keyword.items() if key and value}
        for row_number, row in enumerate(values, start=2):
            padded = list(row) + [""] * (9 - len(row))
            expected = normalized.get(" ".join(str(padded[0]).casefold().split()), "")
            current = str(padded[8]).strip()
            if expected and expected != current:
                updates.append({"range": f"'{self.tab_name}'!M{row_number}", "values": [[expected]]})
        if updates:
            self.api.spreadsheets().values().batchUpdate(
                spreadsheetId=spreadsheet_id, body={"valueInputOption": "RAW", "data": updates}
            ).execute()
        return len(updates)

    def update_row_status(self, spreadsheet_id: str, row_number: int, status: str) -> None:
        self.api.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"'{self.tab_name}'!N{row_number}:O{row_number}",
            valueInputOption="RAW",
            body={"values": [[status, self._timestamp()]]},
        ).execute()

    def read_publish_rows(self, spreadsheet_id: str) -> list[PublishableBlogRow]:
        values = self.api.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id, range=f"'{self.tab_name}'!A2:T"
        ).execute().get("values", [])
        result = []
        for row_number, row in enumerate(values, start=2):
            padded = list(row) + [""] * (20 - len(row))
            result.append(PublishableBlogRow(
                row_number, str(padded[2]).strip(), str(padded[9]).strip(),
                str(padded[10]).strip(), str(padded[11]).strip(), str(padded[8]).strip().casefold(), str(padded[15]).strip(),
            ))
        return result

    def update_publish_result(self, spreadsheet_id: str, row_number: int, post: dict, publisher_label: str, mode: str) -> None:
        timestamp = self._timestamp()
        status = "Draft Created" if mode == "draft" else "Published"
        destination = str(post.get("site") or "Blog").title()
        last_status = f"{destination} Draft Created" if mode == "draft" else f"Published to {destination}"
        published_at = "" if mode == "draft" else str(post.get("published") or timestamp)
        posted_value = "draft" if mode == "draft" and str(post.get("site") or "").casefold() == "substack" else "yes"
        body = {"valueInputOption": "RAW", "data": [
            {"range": f"'{self.tab_name}'!A{row_number}", "values": [[status]]},
            {"range": f"'{self.tab_name}'!L{row_number}", "values": [[posted_value]]},
            {"range": f"'{self.tab_name}'!N{row_number}:T{row_number}", "values": [[
                last_status, timestamp, str(post.get("id") or ""), str(post.get("url") or ""),
                published_at, publisher_label, mode.title(),
            ]]},
        ]}
        self.api.spreadsheets().values().batchUpdate(spreadsheetId=spreadsheet_id, body=body).execute()

    @staticmethod
    def _timestamp() -> str:
        return datetime.now().astimezone().isoformat(timespec="seconds")

