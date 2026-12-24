"""One stdio transport per writer. Never fall back to --last or start a new thread."""

import asyncio
import json
import os
import subprocess
from pathlib import Path

from .runtime import candidates, runtime_label
from .writer import BUSY


class Problem(Exception):
    """Safe, user-facing error."""


class Rpc:
    def __init__(self, cwd):
        self.cwd = cwd
        self.process = None
        self.runtime = ""
        self.preferred = None
        self.serial = 0
        self.events = asyncio.Queue()
        self.pending = {}

    def desktop_changed(self):
        if self.pending:
            return False
        current = next(candidates(), None)
        return (
            current is not None and current[1] == "桌面版" and current != self.preferred
        )

    async def __aenter__(self):
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("CODEX_THREAD_ID", "FEISHU_APP_SECRET", "LARK_APP_SECRET")
        }
        for exe, source in candidates():
            if self.preferred is None:
                self.preferred = (exe, source)
            try:
                self.process = await asyncio.create_subprocess_exec(
                    exe,
                    "app-server",
                    cwd=self.cwd,
                    env=env,
                    limit=64 * 1024 * 1024,
                    stdin=-1,
                    stdout=-1,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                break
            except (FileNotFoundError, PermissionError):
                # A package may be replaced between discovery and launch.
                if not self.cwd.is_dir():
                    raise Problem("会话工作目录不可用。") from None
        else:
            raise Problem("无法启动 Codex，请检查桌面版或命令行版是否可用。")
        # After launch never retry an RPC or replay a turn against a different CLI.
        self.reader = asyncio.create_task(self._read())
        try:
            handshake = await self.call(
                "initialize",
                capabilities={"experimentalApi": True},
                clientInfo={"name": "feishu_codex", "version": "0.1.0"},
            )
            self.runtime = runtime_label(source, handshake)
            await self._send({"method": "initialized", "params": {}})
            return self
        except BaseException:
            await self.close()
            raise

    async def __aexit__(self, *args):
        await self.close()

    async def close(self):
        self.process.stdin.close()
        try:
            await asyncio.wait_for(self.process.wait(), 3)
        except TimeoutError:
            self.process.kill()
            await self.process.wait()
        self.reader.cancel()
        await asyncio.gather(self.reader, return_exceptions=True)

    async def _send(self, msg):
        self.process.stdin.write(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
        await self.process.stdin.drain()

    async def _read(self):
        try:
            while line := await self.process.stdout.readline():
                msg = json.loads(line)
                if "id" not in msg:
                    if msg.get("method") in ("item/completed", "turn/completed"):
                        self.events.put_nowait(msg)
                elif "method" in msg:
                    # Never auto-grant any server-initiated permission or request.
                    if msg["method"] in (
                        "item/commandExecution/requestApproval",
                        "item/fileChange/requestApproval",
                    ):
                        answer = {"result": {"decision": "decline"}}
                    else:
                        answer = {
                            "error": {
                                "code": -32601,
                                "message": "Denied by local bridge",
                            }
                        }
                    await self._send({"id": msg["id"], **answer})
                elif (future := self.pending.get(msg["id"])) and not future.done():
                    future.set_result(msg)
        except (ValueError, OSError):
            pass
        finally:
            self.events.put_nowait(None)
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(
                        Problem("Codex 连接已关闭，请检查 CLI 和登录状态。")
                    )

    async def call(self, method, **params):
        self.serial += 1
        key = self.serial
        future = self.pending[key] = asyncio.get_running_loop().create_future()
        try:
            if self.reader.done():
                raise Problem("Codex 已断开，请重新加载。")
            await self._send({"id": key, "method": method, "params": params})
            reply = await asyncio.wait_for(future, 35)
        finally:
            self.pending.pop(key, None)
        if "error" in reply:
            code = reply["error"].get("code")
            if method == "thread/resume" and code == -32600:
                # This code covers unrelated request errors too. Never relay raw RPC details.
                if (
                    "already has an active writer"
                    in str(reply["error"].get("message", "")).lower()
                ):
                    raise Problem(BUSY)
                raise Problem(
                    "Codex 拒绝恢复原对话（-32600）。消息未提交。请用 /status 检查占用，并在电脑核对当前对话。"
                )
            raise Problem(
                f"Codex {method} 失败（{code}），请检查 CLI 版本、账号和模型配置。"
            )
        return reply["result"]


def messages(turns):
    """Only user text and finished public answers. No tool payloads or intermediate text."""
    result = []
    for turn in reversed(turns):
        for item in turn["items"]:
            if item["type"] == "userMessage":
                text = "\n".join(
                    c["text"] for c in item["content"] if c["type"] == "text"
                )
                role = "user"
            elif (
                turn["status"] == "completed"
                and item["type"] == "agentMessage"
                and item.get("phase") == "final_answer"
            ):
                text, role = item["text"], "assistant"
            else:
                continue
            if text.strip():
                result.append(
                    {
                        "role": role,
                        "text": text,
                        "time": turn.get(
                            "startedAt" if role == "user" else "completedAt"
                        ),
                    }
                )
    return result


def unfinished(turns):
    if not turns:
        return False
    last = turns[0]
    return last["status"] == "inProgress" or (
        last["status"] == "interrupted" and last.get("completedAt") is None
    )


def title(thread):
    return (thread.get("name") or thread.get("preview") or "未命名对话").splitlines()[
        0
    ][:64]


async def history(rpc, tid, limit=12):
    return (
        await rpc.call(
            "thread/turns/list",
            threadId=tid,
            limit=limit,
            itemsView="summary",
            sortDirection="desc",
        )
    )["data"]


class Task:
    def __init__(
        self, tid, prompt, source, write=False, options=None, *, full_access=False
    ):
        if full_access and (source != "飞书" or write):
            raise Problem("完整访问仅用于已授权的飞书任务。")
        self.full_access = full_access
        self.options = options or {}
        self.tid, self.prompt, self.source = tid, prompt, source
        self.write = write
        self.preview = ""
        self.turn = self.rpc = None
        self.stopped = False

    async def stop(self):
        self.stopped = True
        if self.turn and self.rpc:
            await self.rpc.call("turn/interrupt", threadId=self.tid, turnId=self.turn)

    async def run(self, cwd):
        async with Rpc(cwd) as rpc:
            self.rpc = rpc
            thread = (await rpc.call("thread/read", threadId=self.tid))["thread"]
            if thread["id"] != self.tid or Path(thread["cwd"]).resolve() != cwd:
                raise Problem("会话与工作区不匹配，已拒绝发送。")
            if unfinished(await history(rpc, self.tid, 1)):
                raise Problem(
                    "原对话仍有未结束的任务。本条消息未提交，请等任务结束后发 /status 检查占用，再手动重发。"
                )
            sandbox, expected = (
                ("workspace-write", "workspaceWrite")
                if self.write
                else ("read-only", "readOnly")
            )
            if self.full_access:
                sandbox, expected = "danger-full-access", "dangerFullAccess"
            resumed = await rpc.call(
                "thread/resume",
                threadId=self.tid,
                excludeTurns=True,
                **(
                    {"model": self.options["model"]}
                    if self.options.get("model")
                    else {}
                ),
                sandbox=sandbox,
                approvalPolicy="on-request",
            )
            if self.write and resumed["sandbox"]["type"] == "readOnly":
                raise Problem(
                    "Codex 只返回了只读沙箱，任务未发送。请检查本机沙箱设置，或发送 /只读 后重试。"
                )
            if (
                resumed["thread"]["id"] != self.tid
                or Path(resumed["cwd"]).resolve() != cwd
                or resumed["sandbox"]["type"] != expected
                or (
                    not self.full_access
                    and resumed["sandbox"].get("networkAccess", False)
                )
                or resumed["approvalPolicy"] != "on-request"
            ):
                raise Problem("Codex 未应用预期的权限策略，已停止。")
            if self.stopped:
                raise Problem("已停止。")
            response = await rpc.call(
                "turn/start",
                threadId=self.tid,
                input=[{"type": "text", "text": self.prompt}],
                **self.options,
            )
            self.turn = response["turn"]["id"]
            if self.stopped:
                await self.stop()
            final = []
            while True:
                event = await rpc.events.get()
                if event is None:
                    raise Problem("连接中断，请在桌面核对任务结果。")
                method, params = event["method"], event.get("params", {})
                if params.get("threadId") != self.tid:
                    continue
                if method == "turn/completed" and params["turn"]["id"] == self.turn:
                    if params["turn"]["status"] != "completed":
                        raise Problem(
                            "任务已停止。"
                            if self.stopped
                            else "任务未完成，请在桌面检查。"
                        )
                    if not final:
                        turns = await history(rpc, self.tid, 2)
                        final = [
                            m["text"]
                            for m in messages(
                                [t for t in turns if t["id"] == self.turn]
                            )
                            if m["role"] == "assistant"
                        ]
                    if not final:
                        raise Problem("未取得最终文本，请在 Codex 查看结果。")
                    return "\n\n".join(final)
                if params.get("turnId") != self.turn:
                    continue
                if method == "item/completed":
                    item = params["item"]
                    if (
                        item["type"] == "agentMessage"
                        and item.get("phase") == "final_answer"
                    ):
                        final.append(item["text"])
                    elif (
                        item["type"] == "agentMessage"
                        and item.get("phase") == "commentary"
                    ):
                        self.preview = item["text"][:300]
