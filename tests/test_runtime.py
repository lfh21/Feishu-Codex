import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bridge import codex, runtime, server
from bridge.codex import Rpc
from bridge.server import Desk


def package(root):
    exe = root / "app" / "resources" / "codex.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    return str(exe)


def test_latest_registered_desktop_first(tmp_path, monkeypatch):
    old = package(tmp_path / "old")
    new = package(tmp_path / "new")
    packages = [
        ((26, 9, 1, 0), tmp_path / "old"),
        ((26, 10, 1, 0), tmp_path / "new"),
        ((26, 11, 1, 0), tmp_path / "bad"),
    ]
    monkeypatch.setattr(runtime, "_windows_packages", lambda: packages)
    monkeypatch.setenv("CODEX_APP_RUNTIME_CLI_PATH", old)
    monkeypatch.setattr(runtime.shutil, "which", lambda _: "codex.cmd")
    assert list(runtime.candidates()) == [
        (new, "桌面版"),
        (old, "桌面版"),
        ("codex.cmd", "命令行版"),
    ]


def test_desktop_hint_then_path(tmp_path, monkeypatch):
    def unavailable():
        raise OSError

    monkeypatch.setattr(runtime, "_windows_packages", unavailable)
    monkeypatch.setattr(runtime.shutil, "which", lambda _: "codex.cmd")
    exe = package(tmp_path / "app")
    monkeypatch.setenv("CODEX_APP_RUNTIME_CLI_PATH", exe)
    assert next(runtime.candidates()) == (exe, "桌面版")
    monkeypatch.setenv("CODEX_APP_RUNTIME_CLI_PATH", "relative/codex.exe")
    assert next(runtime.candidates()) == ("codex.cmd", "命令行版")
    monkeypatch.delenv("CODEX_APP_RUNTIME_CLI_PATH")
    monkeypatch.setattr(runtime.shutil, "which", lambda _: None)
    assert list(runtime.candidates()) == []


def test_launch_fallback_and_actual_version(tmp_path, monkeypatch):
    async def flow():
        rpc = Rpc(tmp_path)
        child = SimpleNamespace(
            stdin=SimpleNamespace(close=lambda: None), wait=AsyncMock()
        )
        launch = AsyncMock(side_effect=[FileNotFoundError(), child])
        monkeypatch.setattr(
            codex,
            "candidates",
            lambda: iter([("gone.exe", "桌面版"), ("fallback.cmd", "命令行版")]),
        )
        monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
        monkeypatch.setattr(rpc, "_read", AsyncMock())
        monkeypatch.setattr(rpc, "_send", AsyncMock())
        monkeypatch.setattr(
            rpc,
            "call",
            AsyncMock(
                return_value={
                    "userAgent": "Codex Desktop/0.167.0-alpha.4.1 (local details)"
                }
            ),
        )
        async with rpc:
            assert rpc.runtime == "Codex 命令行版 0.167.0-alpha.4.1"
            assert [call.args[0] for call in launch.await_args_list] == [
                "gone.exe",
                "fallback.cmd",
            ]

    asyncio.run(flow())


def test_upgrade_refreshes_only_idle_catalog(tmp_path, monkeypatch):
    async def flow():
        desk = Desk(tmp_path, None)
        old = desk.rpc = Rpc(tmp_path)
        old.preferred = ("old.exe", "桌面版")
        old.reader = SimpleNamespace(done=lambda: False)
        old.close = AsyncMock()
        replacement = SimpleNamespace()
        connect = AsyncMock(return_value=replacement)
        monkeypatch.setattr(codex, "candidates", lambda: iter([("new.exe", "桌面版")]))
        monkeypatch.setattr(
            server, "Rpc", lambda _: SimpleNamespace(__aenter__=connect)
        )
        monkeypatch.setattr(server, "library", AsyncMock(return_value=([], [])))
        desk.job = object()
        await desk.catalog()
        desk.job = None
        old.pending[1] = object()
        await desk.catalog()
        connect.assert_not_awaited()
        old.pending.clear()
        await desk.catalog()
        assert desk.rpc is replacement
        old.close.assert_awaited_once()

    asyncio.run(flow())
