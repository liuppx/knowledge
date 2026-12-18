"""Validate a deployment TOML file against the packaged Settings class."""

from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path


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


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: validate_config.py <knowledge.toml> <settings.py>", file=sys.stderr)
        return 2

    config_path = Path(sys.argv[1])
    settings_path = Path(sys.argv[2])
    try:
        with config_path.open("rb") as handle:
            config = tomllib.load(handle)
        unknown = sorted(declared_keys(config) - settings_fields(settings_path))
    except (OSError, tomllib.TOMLDecodeError, SyntaxError, ValueError) as exc:
        print(f"Invalid Knowledge configuration: {exc}", file=sys.stderr)
        return 1

    if unknown:
        print(
            f"Unknown settings in {config_path}: {', '.join(unknown)}",
            file=sys.stderr,
        )
        return 1

    print(f"Knowledge configuration is valid: {config_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
