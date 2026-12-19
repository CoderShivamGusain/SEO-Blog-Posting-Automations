from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


class RegistryError(RuntimeError):
    pass


class ClientRegistryService:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RegistryError(f"Client registry contains malformed JSON at {self.path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise RegistryError(f"Client registry must contain a JSON object at {self.path}")
        return {str(key): value for key, value in payload.items()}

    def save(self, registry: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="client_registry_", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(registry, stream, indent=2, ensure_ascii=False, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
