from __future__ import annotations

import re

from knowledge.api.openapi import SPEC_PATH, OPENAPI_VERSION, build_openapi_schema, dump_openapi_yaml


HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
CATEGORIES = {"public", "admin", "internal"}
ERROR_REF = {"$ref": "#/components/schemas/ErrorResponse"}
ERROR_STATUSES = {"400", "401", "403", "404", "405", "409", "410", "413", "422", "429", "500", "502", "503", "504"}
PATH_SEGMENT = re.compile(r"(?:[a-z]+|\{[a-z]+\})(?::[a-z]+)?$")


def test_committed_openapi_is_current() -> None:
    assert dump_openapi_yaml() == SPEC_PATH.read_text(encoding="utf-8"), (
        "docs/openapi/knowledge.openapi.yaml is out of date. "
        "Run `uv run python scripts/export_openapi.py` and commit the generated contract."
    )


def test_contract_version_and_route_surface_are_v2() -> None:
    schema = build_openapi_schema()
    paths = schema["paths"]
    assert schema["info"]["version"] == OPENAPI_VERSION == "2.0.0"
    assert "/health" in paths

    for path in paths:
        if path == "/health":
            continue
        assert path.startswith("/api/v2/"), path
        parts = path.strip("/").split("/")
        assert parts[:2] == ["api", "v2"], path
        assert len(parts) >= 4 and parts[2] in CATEGORIES, path
        assert all(PATH_SEGMENT.fullmatch(part) for part in parts[3:]), path
        assert not any(char in path for char in "-_")

        path_parameters = {
            parameter["name"]
            for operation in paths[path].values()
            if isinstance(operation, dict)
            for parameter in operation.get("parameters", [])
            if parameter.get("in") == "path"
        }
        template_parameters = set(re.findall(r"\{([a-z]+)\}", path))
        assert path_parameters == template_parameters, path

    assert not any(path.startswith("/api/v1/") for path in paths)
    assert not any(path == "/kbs" or path.startswith("/kbs/") for path in paths)
    assert not any(path.startswith(("/service/", "/ops/", "/memories/", "/analysis-runs")) for path in paths)


def test_versioned_operations_declare_category_auth_and_standard_errors() -> None:
    schema = build_openapi_schema()
    for path, path_operations in schema["paths"].items():
        if not path.startswith("/api/v2/"):
            continue
        category = path.split("/", 4)[3]
        for method, operation in path_operations.items():
            if method not in HTTP_METHODS:
                continue
            assert operation.get("x-api-category") == category, f"{method.upper()} {path}"
            assert operation.get("x-authentication", {}).get("description"), f"{method.upper()} {path}"
            assert not operation.get("deprecated"), f"deprecated route remains registered: {method.upper()} {path}"
            for status_code in ERROR_STATUSES:
                response = operation.get("responses", {}).get(status_code, {})
                actual = response.get("content", {}).get("application/json", {}).get("schema")
                assert actual == ERROR_REF, f"{method.upper()} {path} omits standard {status_code} error"

            if category == "public":
                assert operation.get("x-rate-limit", {}).get("window_seconds") == 60, path
            elif category == "admin":
                assert {"HTTPBearer": []} in operation.get("security", []), path
            elif category == "internal":
                assert {"ServiceApiKey": []} in operation.get("security", []), path


def test_core_knowledge_and_service_contract_paths_are_registered() -> None:
    paths = build_openapi_schema()["paths"]
    expected = {
        "/api/v2/public/knowledge": {"get", "post"},
        "/api/v2/public/knowledge/{kbid}": {"get", "patch", "delete"},
        "/api/v2/public/knowledge/{kbid}/tasks:import": {"post"},
        "/api/v2/public/knowledge/{kbid}/search:compare": {"post"},
        "/api/v2/public/auth/identity/login/sessions": {"post"},
        "/api/v2/public/auth/identity/login/sessions:verify": {"post"},
        "/api/v2/internal/search": {"post"},
        "/api/v2/internal/agents/runs": {"post"},
        "/api/v2/admin/ops/overview": {"get"},
    }
    for path, expected_methods in expected.items():
        assert path in paths, path
        methods = set(paths[path]) & HTTP_METHODS
        assert expected_methods <= methods, f"{path} missing {expected_methods - methods}"
