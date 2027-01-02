"""Validate a deployment TOML file against the packaged Settings class."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import sys
import tempfile
import tomllib
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from knowledge.core.model_gateway import enabled_models, endpoint_url, model_routes, provider_endpoint, validate_model_config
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


def fetch_model_catalog(values: dict) -> list[dict]:
    """Read the configured Router's metadata only. Never follow a credentialed redirect."""
    base = values.get("model_gateway_base_url")
    if not isinstance(base, str):
        raise ValueError("model_gateway_base_url must be a string")
    url = urlsplit(endpoint_url(base, "/v1/models"))
    if url.scheme != "https":
        raise ValueError("Router model discovery requires HTTPS. Set model_provider_mode explicitly")
    key = values.get("model_gateway_api_key", "")
    if not isinstance(key, str):
        raise ValueError("model_gateway_api_key must be a string")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    connection = HTTPSConnection(url.hostname, url.port, timeout=6)
    try:
        connection.request("GET", url.path, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            raise HTTPException()
        payload = json.loads(response.read(4 * 1024 * 1024))
    except (OSError, HTTPException, ValueError):
        raise ValueError("Cannot read Router model catalog. Check /v1/models or set model_provider_mode explicitly") from None
    finally:
        connection.close()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Invalid Router model catalog")
    return payload["data"]


def catalog_provider(catalog: list[dict], model: str, capability: str) -> str:
    matches = [row for row in catalog if isinstance(row, dict) and row.get("id") == model]
    if len(matches) != 1:
        raise ValueError(f"Cannot identify a unique {capability} model in /v1/models")
    provider = matches[0].get("owned_by")
    endpoint = provider_endpoint(provider, capability)
    supported = matches[0].get("supported_endpoints")
    if not isinstance(supported, list) or endpoint not in supported:
        raise ValueError(f"Router does not advertise {endpoint} for the configured {capability} model")
    return provider


def migrate_model_provider(text: str, config: dict, provider: str) -> str:
    provider_endpoint(provider, "chat")
    for table in [config, *(v for v in config.values() if isinstance(v, dict))]:
        if "model_provider_mode" in table:
            table["model_provider_mode"] = provider
    migrated = re.sub(
        r"""(?m)^([ \t]*model_provider_mode[ \t]*=[ \t]*)(["'])openai_compatible\2""",
        lambda match: match[1] + json.dumps(provider),
        text,
    )
    if tomllib.loads(migrated) != config:
        raise ValueError("Cannot safely migrate this TOML layout. Set model_provider_mode explicitly")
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--upgrade", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--upgrade-dir", type=Path)
    mode.add_argument("--check-models", action="store_true", help="Check enabled model endpoints against Router")
    args = parser.parse_args()
    check = args.upgrade_dir / ".upgrade-model-provider" if args.upgrade_dir else None
    try:
        text = args.config.read_bytes().decode("utf-8")
        config = tomllib.loads(text)
        values = flatten_settings(config)
        if "warehouse_base_url" in values:
            base = values["warehouse_base_url"]
            if not isinstance(base, str):
                raise TypeError("expected a string for warehouse_base_url")
            normalize_origin(base)
        migrate = args.upgrade and values.get("model_provider_mode") == "openai_compatible"
        catalog = None
        if check and not args.output and args.upgrade:
            check.unlink(missing_ok=True)
        if migrate:
            # The deployer stops the service between prepare and copy-config. Bind
            # the discovery result to the unchanged source and never retry it at copy.
            digest = hashlib.sha256(text.encode()).hexdigest()
            if args.output:
                if not check or not check.is_file():
                    raise ValueError("Run upgrade prepare before copying model settings")
                checked, provider = check.read_text().split()
                if checked != digest:
                    raise ValueError("Model configuration changed after prepare. Repeat the upgrade")
            else:
                catalog = fetch_model_catalog(values)
                provider = catalog_provider(catalog, enabled_models(values)["chat"], "chat")
            text = migrate_model_provider(text, config, provider)
            values = flatten_settings(config)
        validate_model_config(values)
        if args.check_models:
            if not model_routes(values):
                raise ValueError("Model discovery requires a real provider")
            catalog = fetch_model_catalog(values)
        if catalog is not None:
            for capability, route in model_routes(values).items():
                provider = catalog_provider(catalog, route["model"], capability)
                if provider != route["provider"]:
                    raise ValueError(f"Configured {capability} provider differs from Router owned_by")
                print(f"{capability}: {provider} {route['endpoint']}")
        if args.upgrade:
            text = upgrade_configuration(text, config, values)
        unknown = sorted(flatten_settings(config).keys() - settings_fields(args.settings))
        if unknown:
            raise ValueError(f"Unknown settings in {args.config}: {', '.join(unknown)}")
        if args.output:
            copy_config(args.output, text, args.config)
            if migrate:
                check.unlink(missing_ok=True)
        elif migrate and check:
            copy_config(check, f"{digest} {values['model_provider_mode']}\n", args.config)
    except (OSError, SyntaxError, TypeError, ValueError) as exc:
        print(f"Invalid Knowledge configuration: {exc}", file=sys.stderr)
        return 1
    print(f"Knowledge configuration is valid: {args.output or args.config}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
