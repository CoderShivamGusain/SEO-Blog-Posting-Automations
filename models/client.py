from dataclasses import dataclass


@dataclass(frozen=True)
class ClientProject:
    site_id: str
    project_client: str
    domain: str = ""
    is_active: bool = True
