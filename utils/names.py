from __future__ import annotations

import re


def sanitize_folder_name(name: str) -> str:
    """Return a safe folder/file name by stripping characters that are
    invalid on Windows, macOS, Linux, and Google Drive.

    Rules applied:
    - Strip leading/trailing whitespace.
    - Replace characters invalid in Windows filenames (\\/:*?"<>|) and
      control characters with an underscore.
    - Collapse consecutive underscores/spaces into a single space.
    - Strip leading/trailing dots and spaces (Windows edge-case).
    - Fall back to 'unnamed' if the result is empty.
    """
    if not name:
        return "unnamed"

    # Remove control characters and characters invalid on Windows/Drive
    sanitized = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name.strip())

    # Collapse runs of whitespace/underscores to a single space
    sanitized = re.sub(r"[ _]{2,}", " ", sanitized)

    # Strip leading/trailing dots and spaces
    sanitized = sanitized.strip(". ")

    return sanitized or "unnamed"
