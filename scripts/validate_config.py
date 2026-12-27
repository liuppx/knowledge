"""Validate a deployment TOML file against the packaged Settings class."""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from knowledge.core.origins import WAREHOUSE_CALLBACK_PATH, callback_origin, normalize_origin


def settings_fields(source_path: Path) -> set[str]:
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    settings_class = next(
        (
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "Settings"
        ),
        None,
    )
    if settings_class is None:
        raise ValueError(f"Settings class not found in {source_path}")

    return {
        node.target.id
        for node in settings_class.body
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
    }


def declared_keys(config: dict[str, object]) -> set[str]:
    keys: set[str] = set()
    for key, value in config.items():
        if isinstance(value, dict):
            keys.update(value)
        else:
            keys.add(key)
    return keys


def upgrade_warehouse(text: str, config: dict) -> str:
    """Remove duplicate Warehouse settings when their values agree."""
    warehouse = config.get("warehouse", {})
    if not isinstance(warehouse, dict):
        raise ValueError("expected [warehouse] to be a TOML table")
    old = {
        "warehouse_api_base_url",
        "warehouse_public_base_url",
        "warehouse_oauth_client_id",
        "warehouse_authorization_redirect_uri",
        "s3_endpoint_url",
        "s3_region",
    }
    removed = old.intersection(warehouse)
    if not removed:
        return text

    app = config.get("application", {})
    if not isinstance(app, dict):
        raise ValueError("expected [application] to be a TOML table")
    for key in removed:
        if not isinstance(warehouse[key], str):
            raise ValueError(f"expected a string for {key}")
    warehouse_base_url = warehouse.get("warehouse_base_url", "")
    if not isinstance(warehouse_base_url, str):
        raise ValueError("expected a string for warehouse_base_url")
    warehouse_origin = normalize_origin(warehouse_base_url)
    for key in ("warehouse_api_base_url", "warehouse_public_base_url"):
        if warehouse.get(key) and normalize_origin(warehouse[key]) != warehouse_origin:
            raise ValueError(f"{key} conflicts with warehouse_base_url")
    aliases = (
        ("s3_endpoint_url", "object_storage_endpoint"),
        ("s3_region", "object_storage_region"),
    )
    for alias, primary in aliases:
        alias_value = warehouse.get(alias)
        primary_value = warehouse.get(primary)
        if alias_value and not primary_value:
            raise ValueError(f"{alias} has a value but {primary} is empty; set {primary} before upgrading")
        if alias_value and alias_value != primary_value:
            raise ValueError(f"{alias} conflicts with {primary}")

    client = warehouse.get("warehouse_oauth_client_id")
    if client and client != app.get("identity_app_id"):
        raise ValueError("warehouse_oauth_client_id conflicts with identity_app_id")
    callback = warehouse.get("warehouse_authorization_redirect_uri")
    if bool(client) != bool(callback):
        raise ValueError("incomplete Warehouse application ID and callback")
    if callback:
        origin = normalize_origin(callback.removesuffix(WAREHOUSE_CALLBACK_PATH))
        if callback != origin + WAREHOUSE_CALLBACK_PATH:
            raise ValueError("unexpected warehouse_authorization_redirect_uri")

    for key in removed:
        del warehouse[key]
        lines = text.splitlines(keepends=True)
        lines = [line for line in lines if not re.match(rf"^[ \t]*{key}[ \t]*=", line)]
        text = "".join(lines)
    # Refuse unusual layouts (e.g. multiline strings) instead of changing other values.
    if tomllib.loads(text) != config:
        raise ValueError("cannot safely migrate this TOML layout, update the Warehouse settings manually")
    return text


def copy_config(target: Path, text: str, source: Path) -> None:
    if source.resolve() == target.resolve():
        raise ValueError("source and target must be different")
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        try:
            tmp.write(text.encode("utf-8"))
            tmp.flush()
            os.fchmod(tmp.fileno(), source.stat().st_mode & 0o777)
            os.replace(tmp.name, target)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("settings", type=Path)
    parser.add_argument("--upgrade", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        text = args.config.read_bytes().decode("utf-8")
        config = tomllib.loads(text)
        if args.upgrade:
            text = upgrade_warehouse(text, config)
        unknown = sorted(declared_keys(config) - settings_fields(args.settings))
        if unknown:
            raise ValueError(f"Unknown settings in {args.config}: {', '.join(unknown)}")
        for section in [config, *(v for v in config.values() if isinstance(v, dict))]:
            if "warehouse_base_url" in section and section["warehouse_base_url"] != "":
                if not isinstance(section["warehouse_base_url"], str):
                    raise ValueError("expected a string for warehouse_base_url")
                normalize_origin(section["warehouse_base_url"])
        application = config.get("application", {})
        if not isinstance(application, dict):
            raise ValueError("expected [application] to be a TOML table")
        identity_callback = application.get("identity_redirect_uri", "")
        if identity_callback:
            if not isinstance(identity_callback, str):
                raise ValueError("expected a string for identity_redirect_uri")
            callback_origin(identity_callback)
        if args.output:
            copy_config(args.output, text, args.config)
    except (OSError, SyntaxError, ValueError) as exc:
        print(f"Invalid Knowledge configuration: {exc}", file=sys.stderr)
        return 1
    print(f"Knowledge configuration is valid: {args.output or args.config}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
