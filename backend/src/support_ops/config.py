"""Application settings, read from the environment.

The environment defaults to ``production`` so that a deployment which forgets to
configure anything fails at start-up instead of running with development secrets.
"""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from support_ops.llm.pricing import Price

DEVELOPMENT_SECRET = "development-only-secret-do-not-deploy"  # noqa: S105
MIN_SECRET_LENGTH = 32

# Time left, after the slowest external call, to commit before the lease ends.
LEASE_MARGIN_SECONDS = 10.0


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SUPPORTOPS_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "staging", "production"] = "production"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_url: str
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=5, ge=0, le=50)
    database_statement_timeout_seconds: float = Field(default=10.0, gt=0)

    # Browser origins allowed to call the API and to open event streams, for example
    # ["https://support.example.com"].
    cors_origins: list[str] = []
    max_body_bytes: int = Field(default=64 * 1024, ge=1024)

    # Prometheus metrics, on a port of their own. Off unless the port is set.
    metrics_port: int | None = Field(default=None, ge=1, le=65535)
    metrics_host: str = "127.0.0.1"

    secret_key: SecretStr = SecretStr(DEVELOPMENT_SECRET)
    access_token_minutes: int = Field(default=15, ge=1, le=60)
    # How long an access token can be renewed before the operator has to log in again.
    session_hours: int = Field(default=12, ge=1, le=72)
    login_attempts_per_address: int = Field(default=30, ge=1)
    login_attempts_per_account: int = Field(default=5, ge=1)
    tickets_per_minute: int = Field(default=60, ge=1)
    runs_per_minute: int = Field(default=30, ge=1)

    # Model. The scripted provider needs no key and calls nothing.
    model_provider: Literal["scripted", "anthropic", "openai_compatible"] = "scripted"
    model_name: str | None = Field(default=None, max_length=100)
    # Anthropic only: how much the model thinks before it answers.
    model_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    # Replaces the built-in price. Without either, costs are recorded as unknown.
    model_price: Price | None = None
    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str = "https://api.anthropic.com"
    openai_api_key: SecretStr | None = None
    openai_base_url: str = "https://api.openai.com/v1"

    # Agent runtime
    embedded_worker: bool = True
    worker_concurrency: int = Field(default=2, ge=1, le=32)
    worker_poll_seconds: float = Field(default=2.0, gt=0)
    lease_seconds: float = Field(default=120.0, gt=0)
    max_recoveries: int = Field(default=3, ge=1)
    run_max_steps: int = Field(default=12, ge=1)
    run_max_tokens: int = Field(default=100_000, ge=1)
    # Includes what a reasoning model thinks before it answers.
    max_output_tokens: int = Field(default=4_000, ge=1)
    max_calls_per_step: int = Field(default=5, ge=1)
    # Characters, because the runtime has no tokenizer for an arbitrary provider.
    max_tool_result_chars: int = Field(default=4_000, ge=500)
    max_context_chars: int = Field(default=48_000, ge=4_000)
    max_consecutive_invalid_calls: int = Field(default=3, ge=1)
    model_timeout_seconds: float = Field(default=90.0, gt=0)
    gateway_timeout_seconds: float = Field(default=10.0, gt=0)
    max_retries: int = Field(default=4, ge=0)
    retry_base_seconds: float = Field(default=2.0, ge=0)
    shutdown_grace_seconds: float = Field(default=20.0, ge=0)

    # Event stream
    stream_auth_timeout_seconds: float = Field(default=5.0, gt=0)
    stream_poll_seconds: float = Field(default=5.0, gt=0)
    stream_send_timeout_seconds: float = Field(default=10.0, gt=0)
    max_streams: int = Field(default=100, ge=1)

    @model_validator(mode="after")
    def _require_real_secret(self) -> Self:
        if self.environment == "development":
            return self
        secret = self.secret_key.get_secret_value()
        if secret == DEVELOPMENT_SECRET or len(secret) < MIN_SECRET_LENGTH:
            raise ValueError(
                f"SUPPORTOPS_SECRET_KEY must be set to a private value of at least "
                f"{MIN_SECRET_LENGTH} characters when the environment is {self.environment!r}"
            )
        return self

    @model_validator(mode="after")
    def _lease_outlives_external_calls(self) -> Self:
        # Leases are renewed whenever the worker commits, not by a heartbeat, so a
        # lease has to be longer than the slowest call made between two commits.
        longest_call = max(self.model_timeout_seconds, self.gateway_timeout_seconds)
        if self.lease_seconds < longest_call + LEASE_MARGIN_SECONDS:
            raise ValueError(
                f"lease_seconds must be at least {LEASE_MARGIN_SECONDS:g}s longer than the model "
                "and gateway timeouts"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
