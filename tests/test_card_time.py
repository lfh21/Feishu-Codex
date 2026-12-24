"""Replay a Feishu SDK callback through the bridge without a network connection."""

import asyncio
import json
import time
from unittest.mock import AsyncMock

import pytest

from bridge.server import Desk


@pytest.mark.parametrize(
    "scale", [1_000_000, 1_000], ids=["microseconds", "milliseconds"]
)
def test_project_callback(tmp_path, monkeypatch, scale):
    from bridge import feishu_worker as worker

    async def flow():
        desk = Desk(tmp_path, "a")
        desk.projects = [{"id": "p", "name": "TestProject"}]
        desk.entries = [{"id": "a", "project": "p", "title": "Test", "archived": False}]
        desk.catalog = AsyncMock(return_value=desk.entries)
        desk.controls.quota = AsyncMock(return_value=[])
        bot = desk.bot
        bot.state = "online"
        out = []
        bot.write = lambda **item: out.append(item)
        now = int(time.time())
        await bot.incoming(
            {
                "mid": "bind",
                "at": str((now - 10) * 1000),
                "sender": "ou_test",
                "text": "/bind " + bot.pair(),
            }
        )
        await bot.mobile.home()
        value = next(
            action["value"]
            for row in out[-1]["card"]["elements"]
            for action in row.get("actions", [])
            if action["text"]["content"] == "项目"
        )
        handler = (
            worker.lark.EventDispatcherHandler.builder("", "")
            .register_p2_card_action_trigger(worker.clicked)
            .build()
        )
        frames = []
        monkeypatch.setattr(worker, "emit", lambda **frame: frames.append(frame))

        async def click(mid, when):
            event = {
                "schema": "2.0",
                "header": {
                    "event_id": mid,
                    "event_type": "card.action.trigger",
                    "create_time": str(when * scale),
                },
                "event": {
                    "operator": {"open_id": "ou_test"},
                    "action": {"tag": "button", "value": value},
                },
            }
            response = handler._do_without_validation(json.dumps(event).encode())
            await bot.incoming(frames.pop())
            return response

        count = len(out)
        await click("old", now - 350)
        await click("future", now + 350)
        await click("beforeBind", now - 15)
        assert len(out) == count
        response = await click("current", now)
        assert len(out) == count + 1
        assert out[-1]["patch"] and "TestProject" in out[-1]["text"]
        assert response.toast.content == "已收到点击"
        await click("current", now)
        assert len(out) == count + 1
        await bot.incoming(
            {"mid": "status", "at": now * 1000, "sender": "ou_test", "text": "/status"}
        )
        assert "最近收到卡片点击" in out[-1]["text"]

    asyncio.run(flow())
