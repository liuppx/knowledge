from __future__ import annotations

import argparse
from collections.abc import Sequence

import uvicorn

from knowledge.core.settings import get_settings


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the Knowledge development server.")
    parser.add_argument("--host", help="override the interface configured in knowledge.toml")
    parser.add_argument("--port", type=int, help="override the port configured in knowledge.toml")
    parser.add_argument(
        "--reload",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="enable or disable automatic reload (enabled by default)",
    )
    args = parser.parse_args(argv)
    settings = get_settings()

    uvicorn.run(
        "knowledge.main:app",
        host=args.host or settings.host,
        port=args.port or settings.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
