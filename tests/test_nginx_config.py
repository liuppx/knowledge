from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NGINX_CONFIG = ROOT / "deploy/nginx/knowledge.conf"


def _location_block(config: str, location: str) -> str:
    start = config.index(f"location {location} {{")
    opening_brace = config.index("{", start)
    depth = 0
    for index in range(opening_brace, len(config)):
        if config[index] == "{":
            depth += 1
        elif config[index] == "}":
            depth -= 1
            if depth == 0:
                return config[start : index + 1]
    raise AssertionError(f"Unclosed Nginx location block: {location}")


def test_versioned_api_requests_use_an_explicit_http_upstream_location():
    config = NGINX_CONFIG.read_text(encoding="utf-8")

    api_location = _location_block(config, "^~ /api/")

    assert "proxy_pass http://127.0.0.1:8002;" in api_location
    assert "proxy_http_version 1.1;" in api_location
    assert "proxy_set_header Host" not in api_location


def test_proxy_headers_pin_public_origin_to_the_configured_virtual_host():
    config = NGINX_CONFIG.read_text(encoding="utf-8")

    fallback_location = _location_block(config, "@knowledge_api")

    assert "proxy_set_header Host $server_name;" in config
    assert "proxy_set_header X-Forwarded-Host $server_name;" in config
    assert "proxy_set_header X-Forwarded-Proto $scheme;" in config
    assert "include /etc/nginx/proxy_params;" not in config
    assert "proxy_set_header Host" not in fallback_location
    assert "proxy_set_header X-Forwarded-Proto" not in fallback_location
    assert "proxy_set_header X-Forwarded-For" not in fallback_location
