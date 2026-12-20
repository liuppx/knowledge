from __future__ import annotations

import json
import re

import pytest

from knowledge.api.openapi import SPEC_PATH, dump_openapi_yaml, build_openapi_schema


# The consumer-facing runtime contract used by Chat / Agent / Project. These
# paths and methods are frozen: removing or renaming any of them is a breaking
# change and must go through an OPENAPI_VERSION bump and consumer coordination.
FROZEN_SERVICE_SURFACE: dict[str, set[str]] = {
    "/service/search": {"post"},
    "/service/search/formal": {"post"},
    "/service/search/evidence": {"post"},
    "/service/kbs": {"get"},
    "/service/grants": {"get"},
    "/service/releases/current": {"get"},
    "/service/runs": {"post"},
    "/service/runs/{run_id}": {"get"},
    "/service/runs/{run_id}/inputs": {"get"},
    "/service/runs/{run_id}/steps": {"get"},
    "/service/runs/{run_id}/events": {"get"},
    "/service/runs/{run_id}/artifacts": {"get", "post"},
    "/service/runs/{run_id}/context": {"put"},
    "/service/runs/{run_id}/complete": {"post"},
    "/service/runs/{run_id}/fail": {"post"},
    "/service/runs/{run_id}/cancel": {"post"},
}


def test_committed_openapi_is_current() -> None:
    """The committed spec must match what the app generates.

    Freezes the published contract: any endpoint or schema change is only
    accepted once `python scripts/export_openapi.py` is re-run and the result
    committed, making contract changes explicit and reviewable.
    """
    generated = dump_openapi_yaml()
    committed = SPEC_PATH.read_text(encoding="utf-8")
    assert generated == committed, (
        "docs/openapi/knowledge.openapi.yaml is out of date. "
        "Run `python scripts/export_openapi.py` and commit the result."
    )


@pytest.mark.parametrize("path, methods", sorted(FROZEN_SERVICE_SURFACE.items()))
def test_service_contract_surface_present(path: str, methods: set[str]) -> None:
    """Every frozen consumer endpoint must exist with its expected methods."""
    schema = build_openapi_schema()
    paths = schema.get("paths", {})
    assert path in paths, f"missing frozen service endpoint: {path}"
    present = {method.lower() for method in paths[path]} & {"get", "post", "put", "patch", "delete"}
    missing = methods - present
    assert not missing, f"{path} is missing frozen methods: {sorted(missing)}"


def test_legacy_api_paths_remain_available_during_migration() -> None:
    baseline_path = SPEC_PATH.parents[2] / "tests" / "contracts" / "legacy_api_surface.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    paths = build_openapi_schema().get("paths", {})
    for path, methods in baseline["paths"].items():
        assert path in paths, f"legacy compatibility route was removed: {path}"
        present = {method.lower() for method in paths[path]} & {"get", "post", "put", "patch", "delete"}
        assert set(methods).issubset(present), f"legacy methods were removed from {path}"


def test_versioned_api_paths_follow_category_naming_and_contract_rules() -> None:
    schema = build_openapi_schema()
    paths = schema.get("paths", {})
    categories = {"public", "admin", "internal"}
    error_ref = {"$ref": "#/components/schemas/ErrorResponse"}
    for path, operations in paths.items():
        if not path.startswith("/api/v1/"):
            continue
        parts = path.strip("/").split("/")
        assert parts[:2] == ["api", "v1"], path
        assert len(parts) >= 4 and parts[2] in categories, path
        migration_paths = {
            "/api/v1/internal/migrations/kbs/{kb_id}/sessions/upload",
            "/api/v1/internal/migrations/kbs/{kb_id}/bindings",
            "/api/v1/internal/migrations/kbs/{kb_id}/tasks/import-from-bindings",
            "/api/v1/internal/migrations/tasks/{task_id}",
        }
        assert path in migration_paths or re.fullmatch(r"/api/v1/[a-z]+(?:/[a-z]+|/\{[a-z]+\}|:[a-z]+)*", path), path
        category = parts[2]
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            assert operation.get("x-api-category") == category, f"missing category on {method.upper()} {path}"
            assert operation.get("x-authentication", {}).get("description"), f"missing auth policy on {method.upper()} {path}"
            for status_code in ("400", "401", "403", "404", "405", "409", "422", "429", "500", "503"):
                response = operation.get("responses", {}).get(status_code, {})
                assert response.get("content", {}).get("application/json", {}).get("schema") == error_ref, (
                    f"{method.upper()} {path} does not declare standard {status_code} errors"
                )
            if category == "public":
                assert operation.get("x-rate-limit", {}).get("window_seconds") == 60, path
            elif category == "admin":
                assert {"HTTPBearer": []} in operation.get("security", []), path
            elif category == "internal":
                assert {"ServiceApiKey": []} in operation.get("security", []), path


def test_analysis_and_warehouse_tool_apis_use_versioned_public_paths() -> None:
    paths = build_openapi_schema().get("paths", {})
    expected = {
        "/api/v1/public/analyses": {"get", "post"},
        "/api/v1/public/analyses/{runid}": {"get"},
        "/api/v1/public/analyses/{runid}:cancel": {"post"},
        "/api/v1/public/analyses/{runid}:retry": {"post"},
        "/api/v1/public/analyses/{runid}/events": {"get"},
        "/api/v1/public/analyses/{runid}/events:stream": {"get"},
        "/api/v1/public/analyses/{runid}/artifacts": {"get"},
        "/api/v1/public/analyses/{runid}/artifacts/{artifactid}:download": {"get"},
        "/api/v1/public/warehouse/tool/credentials:connect": {"post"},
        "/api/v1/public/warehouse/tool/credentials": {"get", "delete"},
    }
    for path, methods in expected.items():
        assert path in paths, f"missing versioned public API: {path}"
        present = {method.lower() for method in paths[path]} & {"get", "post", "put", "patch", "delete"}
        assert methods <= present, f"{path} is missing methods {sorted(methods - present)}"

    legacy_paths = {
        "/analysis-runs",
        "/analysis-runs/{run_id}",
        "/analysis-runs/{run_id}/events",
        "/analysis-runs/{run_id}/events/stream",
        "/analysis-runs/{run_id}/artifacts",
        "/analysis-runs/{run_id}/artifacts/{artifact_id}/download",
        "/analysis-runs/{run_id}/cancel",
        "/analysis-runs/{run_id}/retry",
        "/warehouse/tool-credential",
        "/warehouse/tool-credential/connect",
    }
    assert not (legacy_paths & paths.keys())
