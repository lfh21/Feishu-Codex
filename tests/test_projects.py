import asyncio
import time

import pytest

from bridge import library
from bridge.codex import Problem
from bridge.server import Desk


def test_paging_and_identity(monkeypatch, tmp_path):
    root = tmp_path / "research"
    sub = root / "model"
    projects = [
        {
            "id": "root",
            "name": "Research",
            "roots": [{"path": str(root)}, {"path": str(sub)}],
        },
        {"id": "sub", "name": "Model", "roots": [{"path": str(sub)}]},
    ]

    class Catalog:
        async def call(self, method, **kw):
            if method == "project/list":
                return {"data": projects}
            assert (
                kw["currentAccountOnly"]
                and kw["modelProviders"] == []
                and "cwd" not in kw
            )

            def item(i):
                return {
                    "id": str(i),
                    "name": "Demo",
                    "updatedAt": i,
                    "cwd": str(sub / "tests"),
                    "projectId": "root" if i == 0 else None,
                }

            if kw["archived"]:
                return {"data": [item(96)]}
            if not kw["cursor"]:
                return {"data": [item(i) for i in range(80)], "nextCursor": "go"}
            return {"data": [item(i) for i in range(79, 96)]}

    monkeypatch.setattr(
        library, "desktop_assignments", lambda: {"1": "root", "0": "sub"}
    )
    projects_out, entries = asyncio.run(library.library(Catalog()))
    assert len(entries) == 97
    by_id = {e["id"]: e for e in entries}
    assert by_id["96"]["archived"]
    assert by_id["0"]["project"] == "root"
    assert by_id["1"]["project"] == "root"
    assert by_id["2"]["project"] == "sub"
    assert projects_out[-1]["id"] == "other"


def test_navigation(tmp_path):
    desk = Desk(tmp_path, "0")
    sub = tmp_path / "sub"
    sub.mkdir()
    desk.projects = [{"name": "Project", "id": "a", "roots": []}]
    desk.entries = [
        {
            "id": str(i),
            "title": "试验" + str(i),
            "project": "a",
            "archived": i == 8,
            "cwd": str(sub),
            "named": True,
            "time": 1100,
        }
        for i in range(9)
    ]

    class Reader:
        async def call(self, method, **kw):
            if method == "account/rateLimits/read":
                return {}
            assert method == "thread/turns/list"
            text = "旧" if kw["cursor"] else "新"
            return {
                "data": [
                    {
                        "status": "completed",
                        "items": [
                            {
                                "type": "agentMessage",
                                "phase": "final_answer",
                                "text": text,
                            },
                            {"type": "commandExecution", "text": "secret"},
                        ],
                    }
                ],
                "nextCursor": None if kw["cursor"] else "past",
            }

    desk.rpc = Reader()

    async def catalog():
        return desk.entries

    desk.catalog = catalog
    outgoing = []
    bot = desk.bot
    bot.write = lambda **item: outgoing.append(item)
    bot.state = "online"

    async def send(text="", sender="owner", **kwargs):
        await bot.incoming(
            dict(
                text=text,
                sender=sender,
                mid=str(time.time_ns()),
                at=int(time.time() * 1000),
                **kwargs,
            )
        )

    async def flow():
        await send("/bind " + bot.pair())
        desk.write = True
        await send("/projects")
        assert "Project  ·  8" in outgoing[-1]["text"]
        value = outgoing[-1]["card"]["elements"][0]["extra"]["value"]
        event = {"kind": "choice", "nonce": value["menu"], "key": value["choice"]}
        count = len(outgoing)
        await send(sender="other", **event)
        assert len(outgoing) == count
        await send(**event)
        assert "试验0" in outgoing[-1]["text"]
        await send(**event)
        assert "已失效" in outgoing[-1]["text"]
        await send("/next")
        assert "试验6" in outgoing[-1]["text"]
        desk.job = object()
        await send("/选 1")
        assert desk.tid == "0"
        desk.job = None
        await send("/选 1")
        assert desk.tid == "6" and desk.cwd == sub and not desk.write
        await send("/history")
        assert "新" in outgoing[-1]["text"] and "secret" not in outgoing[-1]["text"]
        await send("/more")
        assert "旧" in outgoing[-1]["text"]
        await send("/search 试验1")
        await send("/选 1")
        assert desk.tid == "1"
        await send("/archive")
        await send("/选 1")
        assert desk.tid == "8"
        with pytest.raises(Problem):
            desk.start("test", "飞书")

    asyncio.run(flow())


def test_card_callback(monkeypatch):
    import json

    from bridge import feishu_worker as worker

    outgoing = []
    monkeypatch.setattr(worker, "emit", lambda **item: outgoing.append(item))
    handler = (
        worker.lark.EventDispatcherHandler.builder("", "")
        .register_p2_card_action_trigger(worker.clicked)
        .build()
    )
    event = {
        "schema": "2.0",
        "header": {
            "event_id": "evt",
            "event_type": "card.action.trigger",
            "create_time": "130000",
        },
        "event": {
            "operator": {"open_id": "ou_test"},
            "action": {"value": {"menu": "nonce", "choice": "1"}},
        },
    }
    handler._do_without_validation(json.dumps(event).encode())
    assert outgoing == [
        {
            "kind": "choice",
            "sender": "ou_test",
            "mid": "evt",
            "at": "130000",
            "nonce": "nonce",
            "key": "1",
        }
    ]
