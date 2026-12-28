"""Model configuration shared by startup and the dependency-free upgrade check."""

from urllib.parse import urlsplit


def normalize_gateway_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.port == 0
            or parsed.username is not None or any(c in value for c in "?#\\")
            or any(c.isspace() for c in value)
        ):
            raise ValueError
    except ValueError:
        raise ValueError("model_gateway_base_url must be an HTTP(S) API base without credentials, query or fragment") from None
    # Preserve explicit API prefixes, including tenant paths.
    return value if parsed.path else value + "/v1"


def validate_model_config(app_env: str, mode: str, base_url: str) -> None:
    if not isinstance(base_url, str):
        raise ValueError("model_gateway_base_url must be a string")
    if mode == "mock" and app_env == "development":
        normalize_gateway_url(base_url)
        return
    if mode != "openai_compatible":
        raise ValueError('model_provider_mode must be "openai_compatible" (mock is for development only)')
    if not normalize_gateway_url(base_url):
        raise ValueError("model_gateway_base_url is required for openai_compatible")
