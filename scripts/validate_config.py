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
from knowledge.core.model_gateway import validate_model_config
from knowledge.core.origins import WAREHOUSE_CALLBACK_PATH, normalize_origin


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


RETIRED = {
    "warehouse_gateway_mode",
    "warehouse_webdav_prefix",
    "object_storage_endpoint",
    "object_storage_region",
    "warehouse_app_id",
    "warehouse_apps_prefix",
    "warehouse_mock_root",
    "identity_redirect_uri",
    "warehouse_api_base_url",
    "warehouse_public_base_url",
    "warehouse_oauth_client_id",
    "warehouse_authorization_redirect_uri",
    "s3_endpoint_url",
    "s3_region",
}


def flatten_settings(config: dict) -> dict:
    """Use the same flat key space as TomlSettingsSource and reject ambiguous migrations."""
    values = {}
    for name, value in config.items():
        fields = value if isinstance(value, dict) else {name: value}
        duplicates = fields.keys() & values.keys()
        if duplicates:
            raise ValueError(f"duplicate settings across TOML tables: {', '.join(sorted(duplicates))}")
        values.update(fields)
    return values


def upgrade_configuration(text: str, config: dict, values: dict) -> str:
    """Remove redundant settings only when the retained values are unambiguous."""
    removed = RETIRED.intersection(values)
    if not removed:
        return text
    for key in removed:
        if not isinstance(values[key], str):
            raise TypeError(f"expected a string for {key}")
    for key in ("warehouse_api_base_url", "warehouse_public_base_url"):
        if values.get(key) and normalize_origin(values[key]) != normalize_origin(values.get("warehouse_base_url", "")):
            raise ValueError(f"{key} conflicts with warehouse_base_url")
    client = values.get("warehouse_oauth_client_id")
    if client and client != values.get("identity_app_id"):
        raise ValueError("warehouse_oauth_client_id conflicts with identity_app_id")
    callback = values.get("warehouse_authorization_redirect_uri")
    if bool(client) != bool(callback):
        raise ValueError("incomplete Warehouse application ID and callback")
    if callback:
        origin = normalize_origin(callback.removesuffix(WAREHOUSE_CALLBACK_PATH))
        if callback != origin + WAREHOUSE_CALLBACK_PATH:
            raise ValueError("unexpected warehouse_authorization_redirect_uri")

    for table in [config, *(v for v in config.values() if isinstance(v, dict))]:
        for key in removed.intersection(table):
            del table[key]
    assignment = re.compile(r"^[ \t]*([A-Za-z_][A-Za-z0-9_-]*)[ \t]*=")
    migrated = "".join(
        line for line in text.splitlines(keepends=True)
        if not ((match := assignment.match(line)) and match[1] in removed)
    )
    # Refuse unusual layouts (e.g. multiline values) instead of changing other settings.
    if tomllib.loads(migrated) != config:
        raise ValueError("cannot safely migrate this TOML layout, update the legacy integration settings manually")
    return migrated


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
        values = flatten_settings(config)
        if "warehouse_base_url" in values:
            base = values["warehouse_base_url"]
            if not isinstance(base, str):
                raise TypeError("expected a string for warehouse_base_url")
            normalize_origin(base)
        validate_model_config(
            values.get("app_env", "development"),
            values.get("model_provider_mode", "mock"),
            values.get("model_gateway_base_url", ""),
        )
        if args.upgrade:
            text = upgrade_configuration(text, config, values)
        unknown = sorted(flatten_settings(config).keys() - settings_fields(args.settings))
        if unknown:
            raise ValueError(f"Unknown settings in {args.config}: {', '.join(unknown)}")
        if args.output:
            copy_config(args.output, text, args.config)
    except (OSError, SyntaxError, TypeError, ValueError) as exc:
        print(f"Invalid Knowledge configuration: {exc}", file=sys.stderr)
        return 1
    print(f"Knowledge configuration is valid: {args.output or args.config}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
