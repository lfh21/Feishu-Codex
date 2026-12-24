"""Exercise Feishu commands, card actions and the shared desktop sandbox."""

import asyncio
import time
from itertools import count
from unittest.mock import AsyncMock

from bridge.server import Desk


def setup_desk(path):
    desk = Desk(path, "one")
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
