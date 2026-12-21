"""Application configuration loaded from the environment or Secret Manager."""

from __future__ import annotations

import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["local", "production", "test"] = "local"
    log_level: str = "INFO"

    session_store: Literal["memory", "postgres"] = "memory"
    gemini_provider: Literal["mock", "vertex"] = "mock"
    pubsub_enabled: bool = False

    host: str = "0.0.0.0"
    port: int = 8080

    database_url: str = ""
    database_url_secret: str = ""

    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    gemini_model: str = "gemini-2.5-flash"
    pubsub_topic: str = "media-buying-negotiation-turns"

    negotiation_signing_key: str = ""
    negotiation_signing_key_secret: str = ""
    negotiation_api_token: str = ""
    negotiation_api_token_secret: str = ""

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        return value.upper()

    @property
    def gemini_name(self) -> str:
        return "vertex-gemini" if self.gemini_provider == "vertex" else "mock-gemini"


@lru_cache
def get_settings() -> Settings:
    return resolve_secrets(Settings())


def clear_settings_cache() -> None:
    get_settings.cache_clear()


def resolve_secrets(settings: Settings) -> Settings:
    updates: dict[str, str] = {}
    if not settings.database_url and settings.database_url_secret:
        updates["database_url"] = read_secret(settings.database_url_secret)
    if not settings.negotiation_signing_key and settings.negotiation_signing_key_secret:
        updates["negotiation_signing_key"] = read_secret(settings.negotiation_signing_key_secret)
    if not settings.negotiation_api_token and settings.negotiation_api_token_secret:
        updates["negotiation_api_token"] = read_secret(settings.negotiation_api_token_secret)
    if updates:
        settings = settings.model_copy(update=updates)

    if settings.negotiation_signing_key:
        return settings
    if settings.app_env == "production":
        raise RuntimeError("NEGOTIATION_SIGNING_KEY is required in production")
    return settings.model_copy(update={"negotiation_signing_key": secrets.token_hex(32)})


def read_secret(resource_name: str) -> str:
    from google.cloud import secretmanager

    client = secretmanager.SecretManagerServiceClient()
    response = client.access_secret_version(request={"name": resource_name})
    return response.payload.data.decode("utf-8")
