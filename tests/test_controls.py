import asyncio
import json
import sys
from io import BytesIO
from types import SimpleNamespace

import pytest

from bridge.codex import Problem
from bridge.controls import remaining_windows, usage_lines
from bridge.server import Desk


def test_usage():
    result = remaining_windows(
        {
            "rateLimits": {"primary": {"windowDurationMins": 10080, "usedPercent": 60}},
            "rateLimitsByLimitId": {
                "codex": {
                    "primary": {"windowDurationMins": 300, "usedPercent": 108},
                    "secondary": {
                        "windowDurationMins": 10080,
                        "usedPercent": 22,
                        "resetsAt": 1798333662,
                    },
                }
            },
        }
    )
    assert [w["left"] for w in result] == [78, 0]
    assert "78%" in usage_lines(result)[0] and "重置" in usage_lines(result)[0]
    assert (
        "暂无数据"
        in usage_lines(remaining_windows({"rateLimits": {"secondary": None}}))[0]
    )
    assert not remaining_windows(
        {"rateLimits": {"primary": {"windowDurationMins": 10080, "usedPercent": None}}}
    )


class Client:
    count = 0

    async def call(self, method, **params):
        if method == "model/list":

            def model(i):
                return {
                    "model": str(i),
                    "hidden": i == 8,
                    "defaultReasoningEffort": "low",
                    "supportedReasoningEfforts": [
                        {"reasoningEffort": v}
                        for v in (["low", "high"] if i != 1 else ["low"])
                    ],
                }

            return {"data": [model(i) for i in range(9)]}
        assert (
            method == "account/rateLimits/read" and params["excludeResetCreditDetails"]
        )
        self.count += 1
        if self.count == 2:
            raise Problem("offline")
        return {
            "rateLimits": {"primary": {"usedPercent": 23, "windowDurationMins": 10080}}
        }


def test_panel(tmp_path):
    desk = Desk(tmp_path, "a")
    desk.entries = [
        {"id": key, "title": key, "model": "0", "effort": "high", "project": "p"}
        for key in ("a", "b")
    ]
    desk.rpc = Client()
    desk.select("a")
    bot = desk.bot
    frames = []
    bot.write = lambda **frame: frames.append(frame)
    mobile = bot.mobile

    async def flow():
        await mobile.home()
        assert "77%" in frames[-1]["text"]
        assert frames[-1]["card"]["config"]["update_multi"]
        await mobile.choose("models", mobile.nonce)
        assert "1/2" in frames[-1]["text"]
        await mobile.handle("/next")
        assert "2/2" in frames[-1]["text"] and "8" not in desk.controls.models
        await mobile.handle("/prev")
        await mobile.choose("2", mobile.nonce)
        assert "high" not in frames[-1]["text"]
        old = mobile.nonce
        await mobile.choose("1", old)
        assert desk.controls.turn_args("a") == {"model": "1", "effort": "low"}
        assert not desk.controls.turn_args("b")
        assert desk.rpc.count == 1
        with pytest.raises(Problem):
            await mobile.choose("1", old)
        with pytest.raises(Problem):
            await mobile.handle("/effort high")
        with pytest.raises(Problem):
            await mobile.handle("/model invalid")
        desk.job = object()
        with pytest.raises(Problem):
            await mobile.handle("/model auto")
        desk.job = None
        await mobile.handle("/usage")
        assert "暂无数据" in frames[-1]["text"]
        await mobile.handle("/model auto")
        assert not desk.controls.turn_args("a")
        await mobile.handle("/effort low")
        assert desk.controls.turn_args("a") == {"model": "0", "effort": "low"}
        await mobile.handle("/model")
        desk.select("b")
        with pytest.raises(Problem):
            await mobile.choose("1", old)
        assert desk.controls.summary().endswith("高")

    asyncio.run(flow())


@pytest.mark.parametrize("success", [True, False])
def test_card_patch(monkeypatch, success):
    from bridge import feishu_worker as worker

    created = []
    patched = []

    def create(req):
        created.append(req.request_body.msg_type)
        return SimpleNamespace(
            success=lambda: True, data=SimpleNamespace(message_id="om_menu")
        )

    def patch(req):
        patched.append(req.message_id)
        return SimpleNamespace(success=lambda: success)

    client = SimpleNamespace(
        im=SimpleNamespace(
            v1=SimpleNamespace(message=SimpleNamespace(create=create, patch=patch))
        )
    )
    frames = [
        {
            "to": "ou_test",
            "text": "menu",
            "card": {"config": {"update_multi": True}},
            "patch": patch,
        }
        for patch in (False, True)
    ]
    monkeypatch.setattr(
        sys,
        "stdin",
        SimpleNamespace(
            buffer=BytesIO(b"\n".join(json.dumps(item).encode() for item in frames))
        ),
    )
    monkeypatch.setattr(worker.os, "_exit", lambda n: None)
    monkeypatch.setattr(worker.time, "sleep", lambda n: None)
    worker.sender(client)
    assert patched == ["om_menu"]
    assert created == ["interactive"] * (1 if success else 2)
