from __future__ import annotations


def normalize_warehouse_path(path: str | None, default: str = "/") -> str:
    raw = str(path if path is not None else default).strip() or default
    normalized = "/" + raw.lstrip("/")
    if normalized != "/":
        normalized = normalized.rstrip("/")
    return normalized or "/"


def normalize_authorized_path(path: str) -> str:
    """Validate a complete asset path before any path cleanup can change its scope."""
    if not isinstance(path, str) or not path.startswith(("/personal/", "/apps/", "/services/")):
        raise ValueError("Warehouse path must start with /personal/, /apps/ or /services/")
    normalized = path.removesuffix("/")
    if (
        "\\" in path or "\x00" in path or "//" in path
        or normalized != normalized.strip()
        or len(normalized.split("/")) < 3
        or any(part in {".", ".."} for part in normalized.split("/"))
    ):
        raise ValueError("Warehouse path must name a specific asset below a space root")
    return normalized


def authorized_path_root(path: str, prefixes: list[str]) -> str | None:
    """Match full directory segments, including for multi-space grants."""
    try:
        normalized = normalize_authorized_path(path)
        roots = [normalize_authorized_path(prefix) for prefix in prefixes]
    except ValueError:
        return None
    return max(
        (root for root in roots if normalized == root or normalized.startswith(root + "/")),
        key=len,
        default=None,
    )
