import asyncio
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

from .codex import Problem


class Feishu:
    def __init__(self, desk):
        self.desk = desk
        self.state = "off"
        self.owner = self.code = None
        self.expiry = self.tries = 0
        self.seen = {}
        self.child = self.reader = None
        self.warning = ""

    async def connect(self, app, secret):
        if self.child:
            raise Problem("请先断开当前连接。")
        self.warning = ""
        self.child = await asyncio.create_subprocess_exec(
            sys.executable,
            str(Path(__file__).with_name("feishu_worker.py")),
            stdin=-1,
            stdout=-1,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.state = "starting"
        self.write(app=app, secret=secret)
        self.reader = asyncio.create_task(self.listen(self.child))

    def write(self, **frame):
        self.child.stdin.write(json.dumps(frame).encode() + b"\n")

    def reply(self, text):
        self.write(to=self.owner, text=text)

    async def disconnect(self):
        self.owner = self.code = None
        self.state, self.warning = "off", ""
        child, self.child = self.child, None
        if child:
            if child.returncode is None:
                child.terminate()
            await child.wait()
            await self.reader

    async def listen(self, child):
        try:
            while line := await child.stdout.readline():
                if self.child is not child:
                    break
                evt = json.loads(line)
                kind = evt["kind"]
                if kind in ("online", "retry"):
                    self.state = kind
                elif kind == "send_failed":
                    self.warning = (
                        f"飞书回复失败（{evt['code']}），请检查发消息权限和网络。"
                    )
                elif kind == "message":
                    try:
                        await self.incoming(evt)
                    except (KeyError, TypeError, ValueError, AttributeError):
                        self.warning = "已忽略格式异常的飞书事件。"
        finally:
            if self.child is child:
                self.child = self.owner = self.code = None
                self.state = "failed"
                if child.returncode is None:
                    child.terminate()
                await child.wait()

    def pair(self):
        if self.owner or self.state != "online":
            raise Problem("请先连接一个尚未绑定的飞书应用。")
        self.code = secrets.token_hex(5)
        self.expiry = time.time() + 300
        self.tries = 5
        return self.code

    async def incoming(self, evt):
        now = time.time()
        uid, mid, text = evt["sender"], evt["mid"], evt["text"].strip()
        sent = int(evt["at"]) / 1000
        if not uid or not text or not mid or abs(now - sent) > 300:
            return
        self.seen = {m: t for m, t in self.seen.items() if now - t < 610}
        if mid in self.seen:
            return
        self.seen[mid] = now
        if not self.owner:
            if not (
                self.code
                and now < self.expiry
                and self.tries
                and text.startswith("/bind ")
            ):
                return
            self.tries -= 1
            if secrets.compare_digest(text[6:].strip().encode(), self.code.encode()):
                self.owner, self.code = uid, None
                self.paired_at = sent
                self.reply(
                    "绑定成功 · "
                    + self.desk.name
                    + "\n直接发文字提问，发送 /help 查看指令。"
                )
            return
        if uid != self.owner or sent < self.paired_at:
            return
        desk = self.desk
        try:
            if text == "/status":
                self.reply(
                    f"{desk.name} · {'运行中' if desk.job else '空闲'} · "
                    f"{'允许工作区写入' if desk.write else '只读沙箱'}"
                )
            elif text == "/stop":
                if not desk.job or desk.job.source != "飞书":
                    raise Problem("没有正在运行的飞书任务。")
                await desk.job.stop()
                self.reply("已请求停止。")
            elif text in QUICK:
                self.submit(QUICK[text])
            elif text.startswith("/"):
                self.reply(
                    "直接发送问题给 Codex\n/status 查看会话与权限\n/stop 停止飞书任务\n"
                    "/progress 总结进展\n/check 检查实验异常\n/plan 建议下一步"
                )
            else:
                self.submit(text)
        except Problem as exc:
            self.reply(str(exc))
        except (OSError, TimeoutError, RuntimeError):
            self.reply("操作失败，请检查桌面工作台。")

    def submit(self, text):
        self.desk.start(text, "飞书")
        self.reply("已收到 · " + self.desk.name + "\n完成后将回复到此私聊。")


QUICK = {
    "/progress": "总结这条会话中已完成的研究工作、依据和仍待确认的问题。请勿修改文件。",
    "/check": "只读检查当前项目最近的实验日志，列出可验证的异常和对应路径。不要启动实验。",
    "/plan": "根据当前对话给出下一步实验计划，包括对照组、评估指标和预期风险。请勿执行。",
}
