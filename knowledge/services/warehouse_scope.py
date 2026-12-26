from __future__ import annotations

from knowledge.core.settings import Settings, get_settings


WAREHOUSE_APP_SUBDIRECTORIES = ("uploads", "staging", "library", "exports", "system")


def _settings(settings: Settings | None = None) -> Settings:
    return settings or get_settings()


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


def warehouse_apps_prefix(settings: Settings | None = None) -> str:
    current = _settings(settings)
    return normalize_warehouse_path(current.warehouse_apps_prefix, "/apps")


def warehouse_app_id(settings: Settings | None = None) -> str:
    current = _settings(settings)
    candidate = str(current.warehouse_app_id or current.app_name).strip()
    if not candidate:
        raise ValueError("warehouse app id is required")
    return candidate


def warehouse_app_root(settings: Settings | None = None) -> str:
    return f"{warehouse_apps_prefix(settings)}/{warehouse_app_id(settings)}"


def warehouse_app_path(relative_path: str = "", settings: Settings | None = None) -> str:
    root = warehouse_app_root(settings)
    suffix = str(relative_path or "").strip().strip("/")
    return root if not suffix else f"{root}/{suffix}"


def warehouse_default_upload_dir(settings: Settings | None = None) -> str:
    return warehouse_app_path("uploads", settings)


def warehouse_app_directories(settings: Settings | None = None) -> list[str]:
    current = _settings(settings)
    return [warehouse_app_root(current), *(warehouse_app_path(name, current) for name in WAREHOUSE_APP_SUBDIRECTORIES)]


def warehouse_path_chain(
    target_path: str | None,
    settings: Settings | None = None,
    *,
    base_path: str | None = None,
) -> list[str]:
    current = _settings(settings)
    normalized_target = ensure_current_app_path(target_path, "target_path", current)
    normalized_base = ensure_current_app_path(base_path or warehouse_app_root(current), "base_path", current)
    if normalized_target != normalized_base and not normalized_target.startswith(f"{normalized_base}/"):
        raise ValueError(f"target_path must be under {normalized_base}")
    if normalized_target == normalized_base:
        return [normalized_base]

    base_parts = normalized_base.strip("/").split("/")
    target_parts = normalized_target.strip("/").split("/")
    chain = [normalized_base]
    for index in range(len(base_parts), len(target_parts)):
        chain.append("/" + "/".join(target_parts[: index + 1]))
    return chain


def is_current_app_path(path: str | None, settings: Settings | None = None) -> bool:
    current = _settings(settings)
    normalized = normalize_warehouse_path(path, warehouse_app_root(current))
    root = warehouse_app_root(current)
    return normalized == root or normalized.startswith(f"{root}/")


def ensure_current_app_path(path: str | None, label: str = "path", settings: Settings | None = None) -> str:
    current = _settings(settings)
    normalized = normalize_warehouse_path(path, warehouse_app_root(current))
    if not is_current_app_path(normalized, current):
        raise ValueError(f"{label} must be under {warehouse_app_root(current)}")
    return normalized


def extract_app_id_from_path(path: str | None, settings: Settings | None = None) -> str | None:
    current = _settings(settings)
    normalized = normalize_warehouse_path(path)
    prefix = warehouse_apps_prefix(current)
    if normalized == prefix or not normalized.startswith(f"{prefix}/"):
        return None
    return normalized.removeprefix(f"{prefix}/").split("/", 1)[0] or None
