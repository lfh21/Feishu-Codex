"""Exercise Feishu commands, card actions and the shared desktop sandbox."""

import asyncio
import time
from itertools import count
from unittest.mock import AsyncMock, MagicMock

import pytest

from bridge.codex import Problem, Task
from bridge.mobile import LocalPanel
from bridge.server import Desk


def setup_desk(path, *, allow_full_access=False):
    desk = Desk(path, "one", allow_full_access=allow_full_access)
    desk.entries = [
        {"id": name, "title": name, "cwd": str(path), "archived": name == "old"}
        for name in ("one", "two", "old")
    ]
    desk.select("one")
    desk.controls.quota = AsyncMock(return_value=[])
    frames = []
    bot = desk.bot
    bot.state = "online"
    bot.write = lambda **frame: frames.append(frame)
    seq = count()

    async def send(text="", sender="owner", **event):
        await bot.incoming(
            dict(
                mid=str(next(seq)),
                sender=sender,
                text=text,
                at=int(time.time() * 1000),
                **event,
            )
        )

    return desk, frames, send


@pytest.mark.parametrize("returned", ["dangerFullAccess", "workspaceWrite", "readOnly"])
def test_full_access_rpc_policy(tmp_path, monkeypatch, returned):
    # No unrestricted process or model invocation. Simulate the negotiated policy.
    async def flow():
        mock = MagicMock()
        rpc = mock.return_value.__aenter__.return_value
        monkeypatch.setattr("bridge.codex.Rpc", mock)
        requests = []

        async def call(method, **params):
            requests.append(method)
            thread = {"id": "one", "cwd": str(tmp_path)}
            if method == "thread/read":
                return {"thread": thread}
            if method == "thread/turns/list":
                return {"data": []}
            if method == "thread/resume":
                assert params["sandbox"] == "danger-full-access"
                assert params["approvalPolicy"] == "on-request"
                return {
                    "thread": thread,
                    "cwd": str(tmp_path),
                    "sandbox": {"type": returned},
                    "approvalPolicy": "on-request",
                }
            assert method == "turn/start"
            raise Problem("test turn")

        rpc.call = call
        task = Task("one", "sample", "飞书", full_access=True)
        with pytest.raises(
            Problem, match="test turn" if returned == "dangerFullAccess" else "权限策略"
        ):
            await task.run(tmp_path)
        assert ("turn/start" in requests) == (returned == "dangerFullAccess")

    asyncio.run(flow())


def test_full_access_default_denied(tmp_path):
    async def flow():
        desk, frames, send = setup_desk(tmp_path)
        await send("/bind " + desk.bot.pair())
        await send("/权限")
        assert "full" not in desk.bot.mobile.options
        await send("/完整权限")
        assert "未授权" in frames[-1]["text"]
        await send("/确认完整权限")
        assert not desk.full_owner
        with pytest.raises(Problem):
            Task("one", "test", "工作台", full_access=True)

    asyncio.run(flow())


def test_full_access_first_pair_only(tmp_path, monkeypatch):
    async def flow():
        desk, frames, send = setup_desk(tmp_path, allow_full_access=True)
        bot = desk.bot
        desk.rpc = object()
        calls = []

        async def run(self, cwd):
            calls.append((self.source, self.full_access, self.write))
            return "OK"

        monkeypatch.setattr(Task, "run", run)
        await send("/bind " + bot.pair())
        preview = LocalPanel(desk)
        preview.mobile.mode_menu()
        assert "full" not in preview.mobile.options
        with pytest.raises(Problem):
            preview.mobile.full_menu()
        await send("/权限")
        await send(kind="choice", key="full", nonce=bot.mobile.nonce)
        assert str(tmp_path) in frames[-1]["text"]
        confirm = {"kind": "choice", "key": "confirm_full", "nonce": bot.mobile.nonce}
        await send(sender="someone", **confirm)
        assert not desk.full_owner
        await send(**confirm)
        assert desk.full_owner == "owner" and not desk.write
        await send("/status")
        assert "完整访问" in frames[-1]["text"]
        await send("no access", sender="someone")
        assert not desk.job
        await send("hello")
        await desk.runner
        desk.start("hello", "工作台")
        await desk.runner
        assert calls == [("飞书", True, False), ("工作台", False, False)]
        await send("/只读")
        assert not desk.full_owner
        await send(**confirm)
        assert not desk.full_owner
        await send("/完整权限")
        await send("/确认完整权限")
        assert desk.full_owner
        desk.select("two")
        assert not desk.full_owner
        await send("/完整权限")
        await send("/确认完整权限")
        assert desk.full_owner
        await bot.disconnect()
        assert not desk.allow_full_access and not desk.full_owner
        bot.state = "online"
        await send("/bind " + bot.pair(), sender="new")
        await send("/完整权限", sender="new")
        assert "未授权" in frames[-1]["text"]

    asyncio.run(flow())


def test_full_access_stale_confirmation(tmp_path, monkeypatch):
    async def flow():
        desk, frames, send = setup_desk(tmp_path, allow_full_access=True)
        await send("/bind " + desk.bot.pair())
        await send("/完整权限")
        expires = desk.bot.mobile.options["confirm_full"][-2]
        with monkeypatch.context() as patch:
            patch.setattr(time, "monotonic", lambda: expires + 1)
            await send("/确认完整权限")
        assert "失效" in frames[-1]["text"] and not desk.full_owner
        await send("/完整权限")
        desk.job = object()
        await send("/确认完整权限")
        assert not desk.full_owner
        desk.job = None
        desk.select("old")
        await send("/完整权限")
        assert not desk.full_owner and "confirm_full" not in desk.bot.mobile.options

    asyncio.run(flow())


def test_permission_card_owner_and_disconnect(tmp_path):
    async def flow():
        desk, frames, send = setup_desk(tmp_path)
        bot = desk.bot
        await send("/bind " + bot.pair())
        await bot.mobile.home()
        assert "mode" in bot.mobile.options
        await send(kind="choice", key="mode", nonce=bot.mobile.nonce)
        assert str(tmp_path) in frames[-1]["text"]
        grant = {"kind": "choice", "key": "grant", "nonce": bot.mobile.nonce}
        await send(sender="someone", **grant)
        assert not desk.write
        await send(**grant)
        assert desk.write and desk.remote_write
        await send(kind="choice", key="mode", nonce=bot.mobile.nonce)
        await send(kind="choice", key="read", nonce=bot.mobile.nonce)
        assert not desk.write
        await send(**grant)
        assert not desk.write and "失效" in frames[-1]["text"]
        await send("/权限")
        await send("/确认写入")
        assert desk.write
        await bot.disconnect()
        assert not desk.write and not bot.owner
        desk.select("one", True)
        await bot.disconnect()
        assert desk.write and not desk.remote_write

    asyncio.run(flow())


def test_permission_commands_scope_and_expiry(tmp_path, monkeypatch):
    async def flow():
        desk, frames, send = setup_desk(tmp_path)
        await send("/bind " + desk.bot.pair())
        await send("/确认写入")
        assert not desk.write
        await send("/写入")
        assert not desk.write
        deadline = desk.bot.mobile.options["grant"][-1]
        with monkeypatch.context() as patch:
            patch.setattr(time, "monotonic", lambda: deadline + 1)
            await send("/确认写入")
        assert not desk.write and "失效" in frames[-1]["text"]
        await send("/权限")
        desk.select("one", False)
        await send("/确认写入")
        assert not desk.write and "失效" in frames[-1]["text"]
        await send("/权限")
        desk.job = object()
        await send("/确认写入")
        assert not desk.write and "等待" in frames[-1]["text"]
        desk.job = None
        await send("/权限")
        desk.select("two")
        await send("/确认写入")
        assert not desk.write
        await send("/权限")
        await send("/确认写入")
        assert desk.write
        desk.select("one")
        assert not desk.write
        desk.select("old")
        await send("/权限")
        assert "归档" in frames[-1]["text"] and not desk.write

    asyncio.run(flow())
