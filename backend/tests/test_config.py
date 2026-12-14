import re
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from support_ops.config import DEVELOPMENT_SECRET, Settings
from support_ops.llm.pricing import Price

DATABASE_URL = "postgresql+asyncpg://app@localhost/unused"


def make(**values: object) -> Settings:
    return Settings(_env_file=None, database_url=DATABASE_URL, **values)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUPPORTOPS_ENVIRONMENT", raising=False)
    monkeypatch.delenv("SUPPORTOPS_SECRET_KEY", raising=False)


def test_development_may_use_the_default_secret() -> None:
    assert make(environment="development").secret_key.get_secret_value() == DEVELOPMENT_SECRET


@pytest.mark.parametrize("environment", ["test", "staging", "production"])
def test_default_secret_is_refused_outside_development(environment: str) -> None:
    with pytest.raises(ValidationError, match="SUPPORTOPS_SECRET_KEY"):
        make(environment=environment)


def test_unconfigured_environment_is_treated_as_production() -> None:
    with pytest.raises(ValidationError, match="SUPPORTOPS_SECRET_KEY"):
        make()


def test_short_secret_is_refused() -> None:
    with pytest.raises(ValidationError, match="at least 32 characters"):
        make(environment="production", secret_key="short")


def test_lease_must_outlive_the_slowest_call() -> None:
    with pytest.raises(ValidationError, match="lease_seconds"):
        make(environment="development", lease_seconds=30, model_timeout_seconds=30)


def test_the_example_file_lists_every_setting() -> None:
    example = (Path(__file__).parent.parent / ".env.example").read_text(encoding="utf-8")
    documented = set(re.findall(r"^(?:# )?SUPPORTOPS_(\w+)=", example, re.MULTILINE))

    expected = {name.upper() for name in Settings.model_fields} | {"MIGRATION_DATABASE_URL"}
    assert documented == expected


def test_a_model_price_is_read_from_one_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPPORTOPS_MODEL_PRICE", '{"input":"1.25","output":"5"}')
    settings = make(environment="development")
    assert settings.model_price == Price(input=Decimal("1.25"), output=Decimal(5))

    monkeypatch.setenv("SUPPORTOPS_MODEL_PRICE", '{"input":"-1","output":"5"}')
    with pytest.raises(ValidationError, match="model_price"):
        make(environment="development")
