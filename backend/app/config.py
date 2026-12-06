from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
BackendMode = Literal["demo", "synthetic", "live"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        secrets_dir="/run/secrets" if Path("/run/secrets").is_dir() else None,
        extra="ignore",
    )

    database_url: str = "sqlite:///./mihenk.db"
    synthetic_database_url: str = "sqlite:///./mihenk-synthetic.db"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    model_provider: Literal["fake", "muse", "openrouter"] = "fake"
    local_model_access: bool = False
    invoice_mode: Literal["private", "synthetic"] = "private"
    fake_step_delay_ms: int = Field(default=350, ge=0, le=5000)
    glimmer_base_url: str = "http://127.0.0.1:8080/v1"
    glimmer_model: str = "muse-glimmer"
    glimmer_api_key: SecretStr = SecretStr("")
    voice_base_url: str = "https://api.meta.ai/v1"
    voice_model: str = "muse-voice-transcribe-1.0"
    meta_model_api_key: SecretStr = SecretStr("")
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_app_title: str = "Pusula"
    muse_text_model: str = "meta/muse-glimmer-30b"
    model_reasoning_effort: str | None = None
    model_timeout_seconds: float = Field(default=90, gt=0, le=600)
    model_max_tokens: int = Field(default=4096, ge=128, le=32768)
    industrial_database_url: SecretStr = SecretStr("")
    industrial_live: bool = False
    industrial_model_review: bool = False
    industrial_model_daily_usd: Decimal = Field(default=Decimal("0.25"), ge=0, le=100, decimal_places=6)
    industrial_erp_tenant: UUID | None = None
    industrial_erp_url: str | None = None
    industrial_erp_token: SecretStr = SecretStr("")
    industrial_mail_tenant: UUID | None = None
    industrial_mail_mode: Literal["disabled", "test", "live"] = "disabled"
    industrial_mailbox: str = ""
    industrial_smtp_host: str = ""
    industrial_smtp_port: Literal[465, 587] = 587
    industrial_imap_host: str = ""
    industrial_mail_allowlist: frozenset[str] = frozenset()
    industrial_mail_oauth_url: str = ""
    industrial_mail_oauth_client_id: str = ""
    industrial_mail_oauth_client_secret: SecretStr = SecretStr("")
    industrial_mail_oauth_refresh_token: SecretStr = SecretStr("")
    industrial_demo_auth: bool = False
    industrial_secure_cookie: bool = False
    industrial_feed_path: Path = BACKEND_DIR / "app/industrial/data/synthetic_erp.json"
    industrial_login_rate: int = Field(default=10, ge=1, le=100)
    industrial_read_rate: int = Field(default=180, ge=1, le=2000)
    industrial_write_rate: int = Field(default=20, ge=1, le=200)

    @property
    def mode(self) -> BackendMode:
        if self.model_provider == "fake":
            return "demo"
        return "synthetic" if self.invoice_mode == "synthetic" else "live"

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname or "*" in parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("CORS_ORIGINS must contain exact HTTP(S) origins")
        return origins

    @model_validator(mode="after")
    def industrial_security(self):
        if self.industrial_live:
            if (not self.industrial_database_url.get_secret_value() or self.industrial_demo_auth
                or not self.industrial_secure_cookie or not self.cors_origins
                or any(urlsplit(origin).scheme != "https" for origin in self.cors_origins)):
                raise ValueError("Live industrial mode requires PostgreSQL, HTTPS origins and secure cookies")
        elif any(
            (urlsplit(origin).hostname not in {"localhost", "127.0.0.1", "::1"} or not urlsplit(origin).port)
            for origin in self.cors_origins
        ):
            raise ValueError("Non-live CORS origins must be explicit localhost origins with ports")
        if self.industrial_mail_mode != "disabled" and not all((
            self.industrial_live, self.industrial_mail_tenant, self.industrial_mailbox,
            self.industrial_smtp_host, self.industrial_imap_host, self.industrial_mail_oauth_url,
            self.industrial_mail_oauth_client_id, self.industrial_mail_oauth_client_secret.get_secret_value(),
            self.industrial_mail_oauth_refresh_token.get_secret_value(),
        )):
            raise ValueError("Mail requires a tenant-bound live connector and OAuth credentials")
        if self.industrial_mail_mode == "test" and not self.industrial_mail_allowlist:
            raise ValueError("Test mail requires exact allowlisted addresses")
        return self

    @field_validator("database_url", "synthetic_database_url")
    @classmethod
    def resolve_database_file(cls, value: str) -> str:
        url = make_url(value)
        if url.drivername not in {"sqlite", "sqlite+pysqlite"}:
            raise ValueError("DATABASE_URL must use SQLite")
        if url.database and url.database != ":memory:":
            url = url.set(database=str(BACKEND_DIR / url.database))
        return url.render_as_string(hide_password=False)
