from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "行伴 API"
    app_env: Literal["development", "test", "production"] = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"

    database_url: str = "postgresql+asyncpg://travel:travel@localhost:5432/travel_assistant"
    jwt_secret: str = "replace-with-a-long-random-secret"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440

    llm_use_fake: bool = True
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_timeout_seconds: float = 120.0

    amap_base_url: str = "https://restapi.amap.com"
    amap_api_key: str = ""
    amap_timeout_seconds: float = 10.0
    amap_min_interval_seconds: float = 1.1
    amap_route_min_interval_seconds: float = 0.42
    amap_route_max_concurrency: int = 8
    route_cache_ttl_seconds: float = 86400.0
    amap_poi_cache_ttl_seconds: float = 86400.0
    amap_rate_limit_retries: int = 3

    qweather_api_host: str = ""
    qweather_auth_type: Literal["api_key", "jwt"] = "api_key"
    qweather_api_key: str = ""
    qweather_jwt_token: str = ""
    qweather_timeout_seconds: float = 10.0
    qweather_retries: int = 2
    qweather_cache_ttl_seconds: float = 600.0

    baidu_ocr_base_url: str = "https://aip.baidubce.com"
    baidu_ocr_api_key: str = ""
    baidu_ocr_secret_key: str = ""
    baidu_ocr_timeout_seconds: float = 20.0

    upload_dir: str = "uploads"

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    cors_origin_regex: str = (
        r"^https?://(?:localhost|127\.0\.0\.1|10(?:\.\d{1,3}){3}|"
        r"192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|"
        r"100(?:\.\d{1,3}){3})(?::\d+)?$"
    )

    @field_validator("debug", mode="before")
    @classmethod
    def normalize_debug_value(cls, value: object) -> object:
        """Accept common deployment labels without crashing settings loading.

        Some hosting shells expose ``DEBUG=release`` globally.  The project
        uses a boolean switch, so treat release/production labels as false
        instead of failing before the application or test suite starts.
        """
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "production", "prod", "off", "false", "0"}:
                return False
            if normalized in {"debug", "development", "dev", "on", "true", "1"}:
                return True
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
