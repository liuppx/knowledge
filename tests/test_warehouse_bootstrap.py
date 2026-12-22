from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from knowledge.services.warehouse_bootstrap import WarehouseBootstrapError, WarehouseBootstrapService


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_bootstrap_reports_https_redirect_as_configuration_error(monkeypatch, status: int) -> None:
    service = object.__new__(WarehouseBootstrapService)
    service.settings = SimpleNamespace(warehouse_base_url="http://api/v2/public/warehouse.example.test")

    def redirect_response(*_args, **_kwargs):
        return httpx.Response(
            status,
            headers={"Location": "https://warehouse.example.test/api/v2/public/auth:challenge"},
            text="<html>redirect</html>",
        )

    monkeypatch.setattr(httpx, "request", redirect_response)

    with pytest.raises(WarehouseBootstrapError) as raised:
        service._request_json("POST", "/api/v2/public/auth:challenge", json_body={"address": "0xabc"})

    assert raised.value.status == status
    assert "warehouse_base_url" in str(raised.value)
    assert "HTTPS" in str(raised.value)
    assert "<html>" not in str(raised.value)
