import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from bridge.codex import Problem, Rpc, Task, messages, unfinished
from bridge.server import Desk, make_app


def test_other_invalid_request_is_not_writer_error(tmp_path):
    async def flow():
        rpc = Rpc(tmp_path)
        rpc.reader = SimpleNamespace(done=lambda: False)

        async def send(req):
            rpc.pending[req["id"]].set_result(
                {
                    "error": {
                        "code": -32600,
                        "message": "invalid request: private details",
                    }
                }
            )

        rpc._send = send
        with pytest.raises(Problem) as caught:
            await rpc.call("thread/resume", threadId="test")
        text = str(caught.value)
        assert "未提交" in text and "private" not in text and "正被" not in text

    asyncio.run(flow())


def test_private_history_filtered():
    turn = {
        "items": [
            {"type": "userMessage", "content": [{"type": "text", "text": "question"}]},
            {"type": "agentMessage", "phase": "commentary", "text": "intermediate"},
            {"type": "commandExecution", "aggregatedOutput": "private"},
            {"type": "agentMessage", "phase": "final_answer", "text": "answer"},
        ],
        "status": "completed",
    }
    assert [m["text"] for m in messages([turn])] == ["question", "answer"]
    turn["status"] = "interrupted"
    assert unfinished([turn])
    assert [m["text"] for m in messages([turn])] == ["question"]
    turn["completedAt"] = 100
    assert not unfinished([turn])


def test_local_api(tmp_path):
    desk = Desk(tmp_path, "thread")
    desk.entries = [{"id": "thread", "title": "Test"}, {"id": "two", "title": "Test 2"}]
    url = "http://127.0.0.1:18765"
    with TestClient(make_app(desk, 18765), base_url=url) as c:
        assert c.get("/").status_code == 200
        assert c.get("/api/state").status_code == 403
        c.headers["X-Desk"] = "local"
        assert c.get("/api/state", headers={"host": "other.local"}).status_code == 403
        assert c.get("/api/state").json()["write"] is False
        assert (
            c.post("/api/pair", headers={"Origin": "https://other.local"}).status_code
            == 403
        )
        c.headers["Origin"] = url
        assert c.post("/api/settings", json={"thread": "bad"}).status_code == 409
        assert (
            c.post("/api/send", json={"thread": "two", "text": "test"}).status_code
            == 409
        )
        mode = {
            "thread": "thread",
            "write": True,
            "epoch": c.get("/api/state").json()["epoch"],
        }
        assert c.post("/api/settings", json=mode).status_code == 200
        assert (
            c.post(
                "/api/settings", json={"thread": "thread", "write": False}
            ).status_code
            == 200
        )
        assert c.post("/api/settings", json=mode).status_code == 409
        assert not desk.write
        desk.bot.owner = "ou_fake"
        assert c.post("/api/settings", json={"thread": "two"}).status_code == 409
        response = c.post("/api/connect", json={"app": "bad", "secret": "hidden-test"})
        assert response.status_code == 422 and "hidden-test" not in response.text
        assert c.post("/api/disconnect").status_code == 200
        assert c.post("/api/settings", json={"thread": "two"}).status_code == 200
        assert not desk.write


def test_feishu_binding_and_dispatch(tmp_path, monkeypatch):
    desk = Desk(tmp_path, "thread")
    desk.rpc = object()
    bot = desk.bot
    bot.state = "online"
    replies = []
    bot.reply = replies.append
    calls = []

    async def run(self, cwd):
        calls.append((self.tid, self.prompt, self.write))
        await asyncio.sleep(0)
        return "reply"

    monkeypatch.setattr(Task, "run", run)

    async def send(mid, text, uid="me", offset=0):
        await bot.incoming(
            {
                "sender": uid,
                "text": text,
                "mid": mid,
                "at": int((time.time() + offset) * 1000),
            }
        )

    async def flow():
        await send("a", "private")
        code = bot.pair()
        bot.expiry = 0
        await send("b", "/bind " + code)
        code = bot.pair()
        await send("c", "/bind wrong")
        assert not replies
        await send("d", "/bind " + code)
        assert bot.owner == "me"
        with pytest.raises(Problem):
            bot.pair()
        await send("e", "private", "other")
        await send("f", "old", offset=-100)
        await send("g", "expired", offset=-600)
        assert len(replies) == 1 and not calls
        await send("h", "/status")
        assert "空闲" in replies[-1]
        await send("i", "hi")
        await send("j", "second")
        assert "等待" in replies[-1]
        await desk.runner
        await send("i", "hi")
        assert replies[-1] == "reply" and calls == [("thread", "hi", False)]
        desk.start("desktop", "工作台")
        await desk.runner
        assert replies.count("reply") == 1
        await send("k", "/plan")
        await bot.disconnect()
        await desk.runner
        assert replies.count("reply") == 1

    asyncio.run(flow())


def test_lark_sdk_message(monkeypatch):
    from bridge import feishu_worker as worker

    frames = []
    monkeypatch.setattr(worker, "emit", lambda **d: frames.append(d))
    handler = (
        worker.lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(worker.received)
        .build()
    )
    obj = {
        "schema": "2.0",
        "header": {"event_id": "evt", "event_type": "im.message.receive_v1"},
        "event": {
            "sender": {"sender_id": {"open_id": "ou_one"}, "sender_type": "user"},
            "message": {
                "message_type": "text",
                "message_id": "om_one",
                "create_time": "100000",
                "content": json.dumps({"text": "你好"}),
                "chat_type": "group",
            },
        },
    }
    handler._do_without_validation(json.dumps(obj).encode())
    assert frames == []
    obj["event"]["message"]["chat_type"] = "p2p"
    handler._do_without_validation(json.dumps(obj).encode())
    assert (
        len(frames) == 1
        and frames[0]["sender"] == "ou_one"
        and frames[0]["text"] == "你好"
    )


def test_lark_reply_chunks(monkeypatch):
    import sys
    from io import BytesIO

    from bridge import feishu_worker as worker

    requests = []

    def create(req):
        requests.append(req)
        return SimpleNamespace(success=lambda: True)

    client = SimpleNamespace(
        im=SimpleNamespace(v1=SimpleNamespace(message=SimpleNamespace(create=create)))
    )
    line = json.dumps({"text": "研" * 3200, "to": "ou_sample"}).encode()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=BytesIO(line)))
    monkeypatch.setattr(worker.os, "_exit", lambda n: None)
    monkeypatch.setattr(worker.time, "sleep", lambda n: None)
    worker.sender(client)
    assert len(requests) == 2
    assert all(req.request_body.receive_id == "ou_sample" for req in requests)
    assert (
        "".join(json.loads(req.request_body.content)["text"] for req in requests)
        == "研" * 3200
    )
