from __future__ import annotations

import pytest

from knowledge.core.settings import (
    DEFAULT_JWT_SECRET,
    ProductionConfigError,
    Settings,
    validate_runtime_settings,
)

SECURE_SECRET = "s" * 48


def _settings(**overrides) -> Settings:
    base = dict(
        app_env="production",
        debug=False,
        jwt_secret=SECURE_SECRET,
        model_provider_mode="openai_compatible",
        model_gateway_base_url="https://router.example",
        token_encryption_secret=SECURE_SECRET,
    )
    base.update(overrides)
    return Settings(**base)


def test_development_is_exempt() -> None:
    settings = _settings(
        app_env="development",
        debug=True,
        jwt_secret=DEFAULT_JWT_SECRET,
        model_provider_mode="mock",
    )
    validate_runtime_settings(settings, token_secret_explicit=False)


def test_secure_production_passes() -> None:
    validate_runtime_settings(_settings(), token_secret_explicit=True)


@pytest.mark.parametrize("mode", ["openai", "gateway", "", "OPENAI_COMPATIBLE"])
def test_unknown_provider_must_not_enable_mock_in_production(mode: str) -> None:
    with pytest.raises(ProductionConfigError, match="openai_compatible"):
        validate_runtime_settings(_settings(model_provider_mode=mode), token_secret_explicit=True)


def test_production_gateway_cannot_be_blank() -> None:
    with pytest.raises(ProductionConfigError, match="model_gateway_base_url"):
        validate_runtime_settings(_settings(model_gateway_base_url="   "), token_secret_explicit=True)


@pytest.mark.parametrize(("url", "expected"), [
    ("https://router.example", "https://router.example/v1"),
    ("https://router.example/v1/", "https://router.example/v1"),
    ("https://router.example/tenant/v1", "https://router.example/tenant/v1"),
])
def test_provider_api_base_is_shared(url: str, expected: str) -> None:
    assert _settings(model_gateway_base_url=url).model_gateway_base_url == expected


def test_default_jwt_secret_rejected() -> None:
    with pytest.raises(ProductionConfigError, match="jwt_secret"):
        validate_runtime_settings(_settings(jwt_secret=DEFAULT_JWT_SECRET), token_secret_explicit=True)


def test_placeholder_jwt_secret_rejected() -> None:
    with pytest.raises(ProductionConfigError, match="jwt_secret"):
        validate_runtime_settings(
            _settings(jwt_secret="replace-with-a-random-secret"), token_secret_explicit=True
        )


def test_debug_rejected() -> None:
    with pytest.raises(ProductionConfigError, match="debug"):
        validate_runtime_settings(_settings(debug=True), token_secret_explicit=True)


def test_mock_model_rejected() -> None:
    with pytest.raises(ProductionConfigError, match="model_provider_mode"):
        validate_runtime_settings(_settings(model_provider_mode="mock"), token_secret_explicit=True)


def test_derived_token_secret_rejected() -> None:
    with pytest.raises(ProductionConfigError, match="token_encryption_secret"):
        validate_runtime_settings(_settings(), token_secret_explicit=False)


def test_all_problems_reported_together() -> None:
    settings = _settings(
        debug=True,
        jwt_secret=DEFAULT_JWT_SECRET,
        model_provider_mode="mock",
    )
    with pytest.raises(ProductionConfigError) as excinfo:
        validate_runtime_settings(settings, token_secret_explicit=False)
    message = str(excinfo.value)
    for token in ("jwt_secret", "debug", "model_provider_mode", "token_encryption_secret"):
        assert token in message
