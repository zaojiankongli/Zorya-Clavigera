"""CLI serve exit semantics, separate from migration command integration tests."""

from __future__ import annotations

import asyncio

import pytest

from sora import __main__ as cli


def test_serve_returns_zero_after_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    async def serve(**kwargs: object) -> None:
        assert kwargs["host"] == "127.0.0.1"
        assert kwargs["port"] == 0

    monkeypatch.setattr(cli, "run_forever", serve)
    assert cli.main([]) == 0


def test_serve_keyboard_interrupt_returns_zero_after_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleanup: list[str] = []

    async def background(started: asyncio.Event) -> None:
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cleanup.append("background")

    async def serve(**kwargs: object) -> None:
        started = asyncio.Event()
        task = asyncio.create_task(background(started))
        await started.wait()
        try:
            raise KeyboardInterrupt
        finally:
            await asyncio.sleep(0)
            cleanup.append("serve")
            assert not task.done()

    monkeypatch.setattr(cli, "run_forever", serve)
    try:
        result = cli.main([])
    except KeyboardInterrupt:
        pytest.fail(
            "normal serve interrupt escaped the CLI instead of returning zero", pytrace=False
        )
    assert result == 0
    assert cleanup == ["serve", "background"]


def test_serve_failure_is_not_converted_to_success(monkeypatch: pytest.MonkeyPatch) -> None:
    cleanup: list[str] = []
    failure = RuntimeError("serve failed")

    async def serve(**kwargs: object) -> None:
        try:
            raise failure
        finally:
            await asyncio.sleep(0)
            cleanup.append("serve")

    monkeypatch.setattr(cli, "run_forever", serve)
    with pytest.raises(RuntimeError) as caught:
        cli.main([])
    assert caught.value is failure
    assert cleanup == ["serve"]


def test_cleanup_failure_during_interrupt_is_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    failure = RuntimeError("cleanup failed")

    async def serve(**kwargs: object) -> None:
        try:
            raise KeyboardInterrupt
        finally:
            await asyncio.sleep(0)
            raise failure

    monkeypatch.setattr(cli, "run_forever", serve)
    with pytest.raises(RuntimeError) as caught:
        cli.main([])
    assert caught.value is failure
    assert isinstance(caught.value.__context__, KeyboardInterrupt)


def test_interrupted_migration_is_not_reported_as_success(monkeypatch: pytest.MonkeyPatch) -> None:
    async def migrate(args: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_migration", migrate)
    with pytest.raises(KeyboardInterrupt):
        cli.main(["--migrate-prepare", "interrupted"])


def test_invalid_cli_arguments_keep_failure_exit_code() -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main(["--not-a-real-option"])
    assert caught.value.code == 2
