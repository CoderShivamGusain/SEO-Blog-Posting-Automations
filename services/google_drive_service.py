from __future__ import annotations

from googleapiclient.errors import HttpError

from utils.names import sanitize_folder_name

FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"


class GoogleDriveService:
    def __init__(self, drive_api, root_folder_id: str):
        self.api = drive_api
        self.root_folder_id = root_folder_id

    def validate_root(self) -> None:
        try:
            folder = self.api.files().get(
                fileId=self.root_folder_id,
                fields="id,name,mimeType,trashed,capabilities(canAddChildren)",
                supportsAllDrives=True,
            ).execute()
        except Exception as exc:
            raise RuntimeError("BloggerDocs root folder is inaccessible or not writable") from exc
        writable = folder.get("capabilities", {}).get("canAddChildren", True)
        if folder.get("trashed") or folder.get("mimeType") != FOLDER_MIME_TYPE or not writable:
            raise RuntimeError("BloggerDocs root folder is inaccessible or not writable")

    def _get_existing(self, folder_id: str):
        try:
            folder = self.api.files().get(
                fileId=folder_id,
                fields="id,name,parents,trashed,mimeType",
                supportsAllDrives=True,
            ).execute()
        except HttpError as exc:
            if getattr(exc.resp, "status", None) == 404:
                return None
            raise
        if folder.get("trashed") or folder.get("mimeType") != FOLDER_MIME_TYPE:
            return None
        if self.root_folder_id not in folder.get("parents", []):
            return None
        return folder

    def _find_by_name(self, name: str):
        escaped = name.replace("\\", "\\\\").replace("'", "\\'")
        query = (
            f"'{self.root_folder_id}' in parents and name = '{escaped}' and "
            f"mimeType = '{FOLDER_MIME_TYPE}' and trashed = false"
        )
        result = self.api.files().list(
            q=query,
            fields="files(id,name,parents)",
            spaces="drive",
            pageSize=100,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        files = result.get("files", [])
        return sorted(files, key=lambda item: item["id"])[0] if files else None

    def ensure_client_folder(self, client_name: str, known_folder_id: str | None = None) -> dict[str, str]:
        name = sanitize_folder_name(client_name)
        folder = self._get_existing(known_folder_id) if known_folder_id else None
        if folder:
            if folder.get("name") != name:
                folder = self.api.files().update(
                    fileId=folder["id"], body={"name": name}, fields="id,name,parents", supportsAllDrives=True
                ).execute()
        else:
            folder = self._find_by_name(name)
        if not folder:
            folder = self.api.files().create(
                body={"name": name, "mimeType": FOLDER_MIME_TYPE, "parents": [self.root_folder_id]},
                fields="id,name,parents",
                supportsAllDrives=True,
            ).execute()
        folder_id = folder["id"]
        return {"id": folder_id, "url": f"https://drive.google.com/drive/folders/{folder_id}"}

    def mirror_file_permissions(self, source_file_id: str, target_file_id: str, managed_permission_ids=None) -> dict:
        """Mirror Master Sheet collaborators without touching unrelated target collaborators."""
        managed = set(managed_permission_ids or [])
        source = self._list_permissions(source_file_id)
        target = self._list_permissions(target_file_id)
        desired = {self._permission_key(item): item for item in source if self._shareable(item)}
        existing = {self._permission_key(item): item for item in target if self._shareable(item)}
        active_managed, changes = set(), 0

        for key, permission in desired.items():
            current = existing.get(key)
            role = self._file_role(str(permission.get("role", "reader")))
            if current:
                if str(current.get("role")) != role and not self._inherited(current):
                    self.api.permissions().update(
                        fileId=target_file_id, permissionId=current["id"], body={"role": role},
                        supportsAllDrives=True,
                    ).execute()
                    changes += 1
                if current.get("id") in managed:
                    active_managed.add(current["id"])
                continue
            body = {"type": permission["type"], "role": role}
            if permission.get("emailAddress"):
                body["emailAddress"] = permission["emailAddress"]
            if permission.get("domain"):
                body["domain"] = permission["domain"]
            if permission.get("allowFileDiscovery") is not None:
                body["allowFileDiscovery"] = permission["allowFileDiscovery"]
            created = self.api.permissions().create(
                fileId=target_file_id, body=body, fields="id", supportsAllDrives=True,
                sendNotificationEmail=False,
            ).execute()
            active_managed.add(str(created["id"]))
            changes += 1

        desired_keys = set(desired)
        for permission in target:
            permission_id = str(permission.get("id", ""))
            if permission_id in managed and self._permission_key(permission) not in desired_keys and not self._inherited(permission):
                self.api.permissions().delete(
                    fileId=target_file_id, permissionId=permission_id, supportsAllDrives=True,
                ).execute()
                changes += 1
        return {"managedPermissionIds": sorted(active_managed), "changes": changes}

    def _list_permissions(self, file_id: str) -> list[dict]:
        permissions, page_token = [], None
        while True:
            response = self.api.permissions().list(
                fileId=file_id,
                fields="nextPageToken,permissions(id,type,role,emailAddress,domain,allowFileDiscovery,deleted,permissionDetails(inherited))",
                supportsAllDrives=True,
                pageToken=page_token,
            ).execute()
            permissions.extend(response.get("permissions", []))
            page_token = response.get("nextPageToken")
            if not page_token:
                return permissions

    @staticmethod
    def _shareable(permission: dict) -> bool:
        return not permission.get("deleted") and permission.get("type") in {"user", "group", "domain", "anyone"} and permission.get("role") != "owner"

    @staticmethod
    def _permission_key(permission: dict) -> tuple[str, str]:
        kind = str(permission.get("type", ""))
        identity = permission.get("emailAddress") or permission.get("domain") or ("anyone" if kind == "anyone" else permission.get("id", ""))
        return kind, str(identity).strip().casefold()

    @staticmethod
    def _file_role(role: str) -> str:
        return "writer" if role in {"organizer", "fileOrganizer", "writer"} else role

    @staticmethod
    def _inherited(permission: dict) -> bool:
        return any(item.get("inherited") for item in permission.get("permissionDetails", []))
