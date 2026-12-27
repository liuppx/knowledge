"""Origin rules shared by the service and deployment configuration migration."""

from urllib.parse import urlsplit

WAREHOUSE_CALLBACK_PATH = "/warehouse/authorize/callback"
PASSPORT_CALLBACK_PATH = "/api/v2/public/auth/passport/callback"


def normalize_origin(value: str) -> str:
    """Accept an HTTPS origin, or HTTP on a local development host."""
    value = value.strip().removesuffix("/")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("invalid public origin") from None
    if (
        not parsed.hostname
        or port == 0
        or parsed.username is not None
        or parsed.path
        or parsed.netloc.endswith(":")
        or any(c in value for c in ",?#\\")
        or any(c.isspace() or ord(c) < 32 for c in value)
        or not (
            parsed.scheme == "https"
            or (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"})
        )
    ):
        raise ValueError("expected an HTTPS origin without a path, credentials, query or fragment")
    return value


def request_origin(scheme: str, host: str) -> str:
    """Validate the public origin supplied by the trusted HTTP ingress."""
    if not host or host != host.strip() or "/" in host:
        raise ValueError("request host is invalid")
    return normalize_origin(f"{scheme}://{host}")
