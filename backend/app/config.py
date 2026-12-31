from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_secret_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    reassessment_delay_hours: int = 72
    ai_timeout_seconds: float = 30.0
    ai_rpm_limit: int = 10
    ai_daily_limit: int = 30

    @property
    def ai_configured(self) -> bool:
        val = self.gemini_api_key.strip()
        return bool(val) and "REPLACE_ME" not in val

    @property
    def supabase_configured(self) -> bool:
        url = self.supabase_url.strip()
        pub = self.supabase_publishable_key.strip()
        sec = self.supabase_secret_key.strip()
        return (
            bool(url)
            and "YOUR_PROJECT_REF" not in url
            and bool(pub)
            and "REPLACE_ME" not in pub
            and bool(sec)
            and "REPLACE_ME" not in sec
        )

    @property
    def jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"

    @property
    def jwt_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"


@lru_cache
def get_settings() -> Settings:
    return Settings()
