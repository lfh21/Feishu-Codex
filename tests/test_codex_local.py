"""Real CLI, disposable CODEX_HOME, local fixed Responses fixture, no model credentials."""

import asyncio
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bridge.codex import Rpc, history, messages
from bridge.runtime import candidates
from bridge.server import Desk
from bridge.writer import _windows_in_use


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.observed.append(json.loads(body))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        uid = "resp_" + uuid.uuid4().hex

        def event(t, **data):
            s = json.dumps({"type": t, **data})
            self.wfile.write(("event: " + t + "\ndata: " + s + "\n\n").encode())

        event("response.created", response={"id": uid})
        event(
            "response.output_item.done",
            item={
                "type": "message",
                "id": "msg_" + uid,
                "role": "assistant",
                "phase": "final_answer",
                "content": [{"type": "output_text", "text": "offline response"}],
            },
        )
        event(
            "response.completed",
            response={"id": uid, "status": "completed", "output": []},
        )


@pytest.mark.skipif(not next(candidates(), None), reason="requires Codex CLI")
@pytest.mark.parametrize("workspace_write", [False, True])
def test_resume(tmp_path, monkeypatch, workspace_write):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path.resolve()))

    async def flow():
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.observed = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        home = tmp_path.resolve()
        cwd = home / "repo"
        cwd.mkdir()
        (home / "config.toml").write_text(f"""model = "gpt-5.4"
model_provider = "offline"
[windows]
sandbox = "elevated"
[model_providers.offline]
name = "Local test"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
""")
        async with Rpc(cwd) as rpc:
            r = await rpc.call(
                "thread/start",
                cwd=str(cwd),
                sandbox="read-only",
                approvalPolicy="on-request",
            )
            assert r["sandbox"]["type"] == "readOnly"
            tid = r["thread"]["id"]
            await rpc.call(
                "turn/start", threadId=tid, input=[{"type": "text", "text": "First"}]
            )
            while True:
                event = await asyncio.wait_for(rpc.events.get(), 12)
                if event["method"] == "error":
                    print(event["params"]["error"]["message"][:160])
                if event["method"] == "turn/completed":
                    assert event["params"]["turn"]["status"] == "completed"
                    break
        desk = Desk(cwd, tid)
        replies = []
        await desk.catalog()
        try:
            desk.bot.state = "online"
            desk.bot.reply = replies.append

            def incoming(mid, text):
                return desk.bot.incoming(
                    {
                        "mid": mid,
                        "sender": "ou_test",
                        "text": text,
                        "at": int(time.time() * 1000),
                    }
                )

            await incoming("om_bind", "/bind " + desk.bot.pair())
            if workspace_write:
                desk.bot.write = lambda **frame: replies.append(frame["text"])
                await incoming("om_mode", "/权限")
                assert str(cwd) in replies[-1]
                await incoming("om_confirm", "/确认写入")
            assert desk.write is workspace_write
            desk.controls.models = {
                "gpt-5.4-mini": {"label": "Mini", "levels": ["high"], "default": "high"}
            }
            desk.controls.apply(tid, "gpt-5.4-mini", "high")
            if not workspace_write:
                # Restart Manager cannot start in some managed Windows sandboxes.
                # Probe a separate file so a bug in writer_status cannot mask a failure.
                can_inspect = False
                if os.name == "nt":
                    probe = home / "probe.lock"
                    with probe.open("wb"):
                        can_inspect = _windows_in_use(probe) is not None
                # A second app server keeps the original thread loaded but idle.
                async with Rpc(cwd) as writer:
                    await writer.call(
                        "thread/resume",
                        threadId=tid,
                        excludeTurns=True,
                        sandbox="read-only",
                        approvalPolicy="on-request",
                    )
                    await incoming("om_busy_status", "/status")
                    if can_inspect:
                        assert "原对话被占用" in replies[-1]
                    else:
                        assert "无法确认桌面端占用" in replies[-1]
                    await incoming("om_busy", "第二条消息")
                    await asyncio.wait_for(desk.runner, 25)
                    assert "未提交、未排队" in replies[-1]
                    assert desk.tid == tid and len(server.observed) == 1
                await incoming("om_free_status", "/status")
                if os.name == "nt" and (
                    can_inspect
                    or not (home / "thread-writer-locks" / f"{tid}.lock").exists()
                ):
                    assert "未检测到其他进程占用" in replies[-1]
                else:
                    assert "无法确认桌面端占用" in replies[-1]
            await incoming("om_2", "第二条消息")
            await asyncio.wait_for(desk.runner, 25)
            assert replies[-1] == "offline response"
            assert server.observed[-1]["model"] == "gpt-5.4-mini"
            assert server.observed[-1]["reasoning"]["effort"] == "high"
            if workspace_write:
                await incoming("om_read", "/只读")
                assert not desk.write
        finally:
            await desk.close()
        async with Rpc(cwd) as rpc:
            data = await history(rpc, tid)
            assert [i["text"] for i in messages(data)] == [
                "First",
                "offline response",
                "第二条消息",
                "offline response",
            ]
            created = await rpc.call(
                "project/create",
                name="Example",
                roots=[{"path": str(home)}],
                idempotencyKey=str(uuid.uuid4()),
            )
            pid = created["project"]["id"]
            moved = await rpc.call(
                "thread/metadata/update", threadId=tid, projectId=pid
            )
            assert moved["thread"]["projectId"] == pid
            assert moved["thread"]["cwd"] == str(cwd)
        async with Rpc(cwd) as rpc:
            from bridge.library import library

            _projects, entries = await library(rpc)
            assert next(e["project"] for e in entries if e["id"] == tid) == pid
        server.shutdown()

    asyncio.run(flow())
