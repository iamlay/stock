from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, overridable via STOCKLAB_* env vars."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="STOCKLAB_",
        extra="ignore",
    )

    app_name: str = "StockLab API"
    version: str = "0.1.0"
    env: str = "local"
    cors_origins: str = (
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://localhost:3100,http://127.0.0.1:3100"
    )
    cors_origin_regex: str = ""
    database_url: str = "postgresql+psycopg://stocklab:stocklab@127.0.0.1:5432/stocklab"
    data_start_date: str = "2016-01-01"
    jwt_secret: str = "dev-only-change-me-please-32-bytes-min"
    jwt_ttl_minutes: int = 720
    refresh_token_ttl_days: int = 60
    refresh_token_grace_seconds: int = 30
    ios_min_version: str = "1.0.0"
    ios_latest_version: str = "1.0.0"
    ios_maintenance_notice: str = ""
    ios_show_redeem_entry: bool = False
    ios_bundle_id: str = "com.iamlay.stocklab"
    ios_subscription_mode: str = "auto_renewable"
    ios_member_product_id: str = "com.stocklab.sub.monthly"
    ios_member_price_cny: float = 10.0
    ios_member_legacy_product_id: str = "com.stocklab.member.30d"
    ios_member_monthly_product_id: str = "com.stocklab.sub.monthly"
    ios_member_monthly_price_cny: float = 10.0
    ios_member_quarterly_product_id: str = "com.stocklab.sub.quarterly"
    ios_member_quarterly_price_cny: float = 25.0
    ios_member_yearly_product_id: str = "com.stocklab.sub.yearly"
    ios_member_yearly_price_cny: float = 90.0
    apple_iap_verify_jws: bool = False
    apple_signin_verify_jwt: bool | None = None
    apns_team_id: str = ""
    apns_key_id: str = ""
    apns_private_key_pem: str = ""
    otp_secret: str = "dev-only-change-me-please-32-bytes-min"
    auth_dev_mode: bool = True
    sms_provider: str = "none"
    spug_sms_url: str = ""
    registration_invite_code: str = ""
    registration_invite_required: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    email_provider: str = "smtp"
    email_from: str = ""
    resend_api_key: str = ""
    brevo_api_key: str = ""
    frontend_url: str = "http://localhost:3000"
    guest_daily_limit: int = 20
    free_daily_limit: int = 50
    portfolio_enabled: bool = True
    portfolio_user_ids: str = ""
    advanced_samples_enabled: bool = True
    stock_preview_enabled: bool = False
    stock_preview_percent: int = Field(default=0, ge=0, le=100)
    stock_preview_user_ids: str = ""
    ezfpy_base_url: str = "https://www.ezfpy.cn"
    ezfpy_pid: str = ""
    ezfpy_key: str = ""
    ezfpy_notify_url: str = ""
    ezfpy_return_url: str = ""
    supported_markets: str = "CN"
    finmind_token: str = ""

    @property
    def from_address(self) -> str:
        return self.email_from or self.smtp_from

    @property
    def email_configured(self) -> bool:
        provider = self.email_provider.strip().lower()
        if provider == "smtp":
            return bool(self.smtp_host and self.from_address)
        if provider == "resend":
            return bool(self.resend_api_key and self.from_address)
        if provider == "brevo":
            return bool(self.brevo_api_key and self.from_address)
        return False

    @property
    def sms_configured(self) -> bool:
        provider = self.sms_provider.strip().lower()
        if provider == "spug":
            return bool(self.spug_sms_url.strip())
        return False

    @property
    def apns_configured(self) -> bool:
        return bool(
            self.apns_team_id.strip()
            and self.apns_key_id.strip()
            and self.apns_private_key_pem.strip()
            and self.ios_bundle_id.strip()
        )

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        """Accept Railway/Heroku URLs and reject unresolved reference strings."""
        if not isinstance(value, str):
            return value
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1].strip()
        if "${{" in value or value == "":
            raise ValueError(
                "STOCKLAB_DATABASE_URL is empty or contains an unresolved "
                "Railway reference; use Add Reference or a literal URL"
            )
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value[len("postgres://") :]
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value[len("postgresql://") :]
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
