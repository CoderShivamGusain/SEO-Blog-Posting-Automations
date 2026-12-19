from __future__ import annotations

import logging
import logging.handlers
import os


def configure_logging(log_file: str = "logs/automation.log", level: int = logging.INFO) -> None:
    """Configure the root logger with a rotating file handler and a
    console handler.

    The log directory is created automatically if it does not exist.
    Calling this function more than once is safe; duplicate handlers are
    not added.
    """
    root = logging.getLogger()

    # Avoid adding duplicate handlers on repeated calls (e.g. in tests).
    if root.handlers:
        return

    root.setLevel(level)

    formatter = logging.Formatter(
        fmt="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # --- File handler (rotating, max 5 MB, keep 3 backups) ---
    log_dir = os.path.dirname(log_file)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    file_handler = logging.handlers.RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # --- Console handler ---
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)  # Only warnings+ to terminal
    console_handler.setFormatter(formatter)
    root.addHandler(console_handler)
