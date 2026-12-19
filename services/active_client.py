from __future__ import annotations

from dataclasses import dataclass

from services.master_sheet_service import MasterRow


@dataclass
class ActiveClient:
    site_id: str
    project_client: str
    domain: str
    row: MasterRow
    registry: dict
    mapping_error: str = ""
