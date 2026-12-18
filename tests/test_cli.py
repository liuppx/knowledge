from __future__ import annotations

from types import SimpleNamespace

from knowledge import cli


def test_cli_uses_toml_host_and_port_by_default(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(host="127.0.0.2", port=8123))
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    cli.main(["--no-reload"])

    assert calls[0][1] == {
        "host": "127.0.0.2",
        "port": 8123,
        "reload": False,
    }


def test_cli_arguments_explicitly_override_toml(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(host="127.0.0.2", port=8123))
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    cli.main(["--host", "127.0.0.3", "--port", "8124", "--no-reload"])

    assert calls[0][1] == {
        "host": "127.0.0.3",
        "port": 8124,
        "reload": False,
    }
