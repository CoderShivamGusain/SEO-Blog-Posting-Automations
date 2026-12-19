from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    project_root: Path
    se_ranking_api_key: str
    google_credentials_file: Path
    google_token_file: Path
    master_sheet_id: str
    master_sheet_tab: str
    blogger_docs_root_folder_id: str
    registry_file: Path
    blogger_accounts_dir: Path
    groq_api_key: str
    groq_api_base: str
    groq_primary_model: str
    groq_secondary_model: str
    groq_timeout: int
    groq_max_completion_tokens: int
    groq_daily_blog_limit: int
    groq_usage_file: Path
    blog_min_words: int
    blog_max_words: int
    devto_api_key: str
    tumblr_consumer_key: str
    tumblr_consumer_secret: str
    tumblr_oauth_token: str
    tumblr_oauth_token_secret: str
    substack_auth_state_path: Path
    substack_state_file: Path
    substack_publication_subdomain: str
    substack_auth_mode: str
    substack_cdp_url: str
    substack_chrome_executable: str
    substack_chrome_profile_path: Path
    substack_headless: bool
    substack_api_timeout: int
    substack_request_min_delay: float
    substack_request_max_delay: float
    substack_publish_min_delay: float
    substack_publish_max_delay: float
    substack_max_retries: int
    substack_send_email: bool

    @classmethod
    def load(cls, project_root: Path | None = None) -> "Settings":
        root = (project_root or Path(__file__).resolve().parents[1]).resolve()
        env_file = root / ".env"
        if not env_file.exists():
            raise SettingsError(f'.env was not found at {env_file}. Copy .env.example to .env and fill it in.')
        load_dotenv(env_file, override=False)

        def resolve_path(name: str, default: str) -> Path:
            configured = Path(os.getenv(name, default))
            return configured if configured.is_absolute() else root / configured

        def integer(name: str, default: int) -> int:
            raw = os.getenv(name, str(default)).strip()
            try:
                return int(raw)
            except ValueError as exc:
                raise SettingsError(f"{name} must be an integer, got {raw!r}") from exc

        def decimal(name: str, default: float) -> float:
            raw = os.getenv(name, str(default)).strip()
            try:
                return float(raw)
            except ValueError as exc:
                raise SettingsError(f"{name} must be a number, got {raw!r}") from exc

        return cls(
            project_root=root,
            se_ranking_api_key=os.getenv("SE_RANKING_API_KEY", "").strip(),
            google_credentials_file=resolve_path("GOOGLE_CREDENTIALS_FILE", "credentials/credentials.json"),
            google_token_file=resolve_path("GOOGLE_TOKEN_FILE", "credentials/token.json"),
            master_sheet_id=os.getenv("MASTER_SHEET_ID", "").strip(),
            master_sheet_tab=os.getenv("MASTER_SHEET_TAB", "").strip(),
            blogger_docs_root_folder_id=os.getenv("BLOGGER_DOCS_ROOT_FOLDER_ID", "").strip(),
            registry_file=root / "data" / "client_registry.json",
            blogger_accounts_dir=root / "credentials" / "blogger_accounts",
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            groq_api_base=os.getenv("GROQ_API_BASE", "https://api.groq.com/openai/v1").strip().rstrip("/"),
            groq_primary_model=os.getenv("GROQ_PRIMARY_MODEL", "openai/gpt-oss-120b").strip(),
            groq_secondary_model=os.getenv("GROQ_SECONDARY_MODEL", "openai/gpt-oss-20b").strip(),
            groq_timeout=integer("GROQ_TIMEOUT", 180),
            groq_max_completion_tokens=integer("GROQ_MAX_COMPLETION_TOKENS", 3500),
            groq_daily_blog_limit=integer("GROQ_DAILY_BLOG_LIMIT", 25),
            groq_usage_file=root / "data" / "groq_daily_usage.json",
            blog_min_words=integer("BLOG_MIN_WORDS", 800),
            blog_max_words=integer("BLOG_MAX_WORDS", 1600),
            devto_api_key=os.getenv("DEVTO_API_KEY", "").strip(),
            tumblr_consumer_key=os.getenv("TUMBLR_CONSUMER_KEY", "").strip(),
            tumblr_consumer_secret=os.getenv("TUMBLR_CONSUMER_SECRET", "").strip(),
            tumblr_oauth_token=os.getenv("TUMBLR_OAUTH_TOKEN", "").strip(),
            tumblr_oauth_token_secret=os.getenv("TUMBLR_OAUTH_TOKEN_SECRET", "").strip(),
            substack_auth_state_path=resolve_path("SUBSTACK_AUTH_STATE_PATH", "substack_auth/storage_state.json"),
            substack_state_file=resolve_path("SUBSTACK_STATE_FILE", "data/substack_publish_state.json"),
            substack_publication_subdomain=os.getenv("SUBSTACK_PUBLICATION_SUBDOMAIN", "").strip().removesuffix(".substack.com"),
            substack_auth_mode=os.getenv("SUBSTACK_AUTH_MODE", "dedicated_chrome").strip().casefold(),
            substack_cdp_url=os.getenv("SUBSTACK_CDP_URL", "http://127.0.0.1:9222").strip().rstrip("/"),
            substack_chrome_executable=os.getenv("SUBSTACK_CHROME_EXECUTABLE", "").strip(),
            substack_chrome_profile_path=resolve_path("SUBSTACK_CHROME_PROFILE_PATH", "substack_auth/chrome_profile"),
            substack_headless=os.getenv("SUBSTACK_HEADLESS", "false").strip().lower() in {"1", "true", "yes", "on"},
            substack_api_timeout=integer("SUBSTACK_API_TIMEOUT", 30),
            substack_request_min_delay=decimal("SUBSTACK_REQUEST_MIN_DELAY", 1.5),
            substack_request_max_delay=decimal("SUBSTACK_REQUEST_MAX_DELAY", 3.0),
            substack_publish_min_delay=decimal("SUBSTACK_PUBLISH_MIN_DELAY", 20.0),
            substack_publish_max_delay=decimal("SUBSTACK_PUBLISH_MAX_DELAY", 60.0),
            substack_max_retries=integer("SUBSTACK_MAX_RETRIES", 3),
            substack_send_email=os.getenv("SUBSTACK_SEND_EMAIL", "false").strip().lower() in {"1", "true", "yes", "on"},
        )

    def validate_for_sync(self) -> None:
        checks = (
            (self.se_ranking_api_key, "SE_RANKING_API_KEY is missing from .env"),
            (self.master_sheet_id, "MASTER_SHEET_ID is missing from .env"),
            (self.master_sheet_tab, "MASTER_SHEET_TAB is missing from .env"),
            (self.blogger_docs_root_folder_id, "BLOGGER_DOCS_ROOT_FOLDER_ID is missing from .env"),
        )
        for value, message in checks:
            if not value:
                raise SettingsError(message)
        if not self.google_credentials_file.is_file():
            relative = self.google_credentials_file.relative_to(self.project_root) if self.google_credentials_file.is_relative_to(self.project_root) else self.google_credentials_file
            raise SettingsError(f"Google OAuth credentials were not found at {relative}")

    def validate_for_blogs(self) -> None:
        self.validate_for_sync()
        if not self.groq_api_key: raise SettingsError("GROQ_API_KEY is missing from .env")
        if not self.groq_primary_model: raise SettingsError("GROQ_PRIMARY_MODEL is missing from .env")
        if not self.groq_secondary_model: raise SettingsError("GROQ_SECONDARY_MODEL is missing from .env")
        if not 1 <= self.groq_timeout <= 600: raise SettingsError("GROQ_TIMEOUT must be between 1 and 600")
        if not 2000 <= self.groq_max_completion_tokens <= 4000: raise SettingsError("GROQ_MAX_COMPLETION_TOKENS must be between 2000 and 4000")
        if self.groq_daily_blog_limit != 25: raise SettingsError("GROQ_DAILY_BLOG_LIMIT must be 25")
        if self.blog_min_words > self.blog_max_words:
            raise SettingsError("BLOG_MIN_WORDS cannot exceed BLOG_MAX_WORDS")
        if not 800 <= self.blog_min_words <= 1800: raise SettingsError("BLOG_MIN_WORDS must be between 800 and 1800")
        if not 800 <= self.blog_max_words <= 1600: raise SettingsError("BLOG_MAX_WORDS must be between 800 and 1600")

    def validate_for_sheet_layout(self) -> None:
        if not self.master_sheet_id:
            raise SettingsError("MASTER_SHEET_ID is missing from .env")
        if not self.master_sheet_tab:
            raise SettingsError("MASTER_SHEET_TAB is missing from .env")
        if not self.google_credentials_file.is_file():
            raise SettingsError(f"Google OAuth credentials were not found at {self.google_credentials_file}")

    def validate_for_publishing(self) -> None:
        if not self.master_sheet_id:
            raise SettingsError("MASTER_SHEET_ID is missing from .env")
        if not self.google_credentials_file.is_file():
            raise SettingsError(f"Google OAuth credentials were not found at {self.google_credentials_file}")
        if self.substack_api_timeout < 5:
            raise SettingsError("SUBSTACK_API_TIMEOUT must be at least 5 seconds")
        if self.substack_auth_mode not in {"existing_chrome", "saved_state", "dedicated_chrome"}:
            raise SettingsError("SUBSTACK_AUTH_MODE must be existing_chrome, saved_state, or dedicated_chrome")
        if not self.substack_cdp_url.startswith(("http://127.0.0.1:", "http://localhost:")):
            raise SettingsError("SUBSTACK_CDP_URL must use a local HTTP CDP endpoint")
        if self.substack_max_retries < 1:
            raise SettingsError("SUBSTACK_MAX_RETRIES must be at least 1")
        if self.substack_request_min_delay < 0 or self.substack_request_max_delay < self.substack_request_min_delay:
            raise SettingsError("Substack request delay values are invalid")
        if self.substack_publish_min_delay < 0 or self.substack_publish_max_delay < self.substack_publish_min_delay:
            raise SettingsError("Substack publication delay values are invalid")
