import asyncio
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

from .codex import Problem
from .mobile import Mobile
from .writer import RELEASE, writer_status


class Feishu:
    def __init__(self, desk):
        self.desk = desk
        self.patching = False
        self.mobile = Mobile(self)
        self.state = "off"
        self.owner = self.code = None
        self.expiry = self.tries = 0
        self.seen = {}
        self.last_click = None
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

    def unbind(self):
        self.mobile.reset()
        self.last_click = None
        if self.owner:
            self.desk.allow_full_access = False
        self.owner = self.code = None
        if self.desk.remote_write or self.desk.full_owner:
            self.desk.set_mode(False)

    async def disconnect(self):
        self.unbind()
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
                elif kind in ("message", "choice"):
                    try:
                        await self.incoming(evt)
                    except (KeyError, TypeError, ValueError, AttributeError):
                        self.warning = "已忽略格式异常的飞书事件。"
        finally:
            if self.child is child:
                self.child = None
                self.unbind()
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
        uid, mid, text = evt["sender"], evt["mid"], evt.get("text", "").strip()
        choice = evt.get("kind") == "choice"
        if choice:
            text = "/button"
        # Message create_time is in milliseconds. The v2 card callback header
        # can use microseconds. Normalize before checking age and binding time.
        stamp = int(evt["at"])
        sent = stamp / (1_000_000 if choice and stamp >= 10**15 else 1_000)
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
                self.mobile.reset()
                self.paired_at = sent
                self.reply(
                    "绑定成功 · "
                    + self.desk.name
                    + "\n发送 /home 打开 Codex 首页，直接发文字提问，/help 查看指令。"
                )
                if self.child and self.desk.projects:
                    try:
                        await self.mobile.home()
                    except (Problem, TimeoutError, OSError):
                        self.mobile.display("projects", "", 0)
            return
        if uid != self.owner or sent < self.paired_at:
            return
        desk = self.desk
        self.patching = choice
        try:
            if choice:
                self.last_click = time.strftime("%H:%M:%S", time.localtime(now))
                await self.mobile.choose(evt["key"], evt["nonce"])
            elif text.startswith("/") and await self.mobile.handle(text):
                return
            elif text == "/status":
                tid = desk.tid
                if desk.job:
                    status = "羽研任务运行中"
                else:
                    busy = await writer_status(tid)
                    if uid != self.owner:
                        return
                    if tid != desk.tid:
                        raise Problem("对话已切换，请重新发送 /status。")
                    if busy:
                        status = "原对话被占用\n" + RELEASE
                    elif busy is False:
                        status = "空闲 · 未检测到其他进程占用"
                    else:
                        status = "羽研空闲 · 无法确认桌面端占用"
                runtime = getattr(desk.rpc, "runtime", "") or "Codex 版本未知"
                callback = (
                    f"最近收到卡片点击 · {self.last_click}（电脑时间）"
                    if self.last_click
                    else "本次绑定尚未收到卡片点击。若已点击，请检查回调配置 card.action.trigger。"
                )
                self.reply(
                    f"{desk.project_name(desk.find(desk.tid) or {})} / {desk.name} · {status}\n"
                    f"{desk.feishu_mode}\n{desk.controls.summary()}\n{runtime}\n{callback}\n/home 打开控制面板"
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
                    "直接发文字给 Codex\n/home 首页 · /usage 剩余额度\n/权限 切换权限 · /只读 恢复只读\n/完整权限 查看完整访问条件\n/model 切换模型 · /effort 思考强度\n/model auto 跟随会话\n/projects 浏览项目 · /threads 全部对话\n/选 1 选择编号 · /next 下一页 · /prev 上一页\n/search 关键词 · /archive 归档\n/history 阅读历史 · /more 继续\n/status 查看会话与权限\n/stop 停止飞书任务\n"
                    "/progress 总结进展\n/check 检查实验异常\n/plan 建议下一步"
                )
            else:
                self.submit(text)
        except Problem as exc:
            self.reply(str(exc))
        except (OSError, TimeoutError, RuntimeError):
            self.reply("操作失败，请检查桌面工作台。")
        finally:
            self.patching = False

    def submit(self, text):
        self.desk.start(text, "飞书")
        self.reply(
            "正在连接原对话 · "
            + self.desk.name
            + "\n"
            + self.desk.controls.summary()
            + " · "
            + self.desk.feishu_mode
            + "\n提交成功后将在此回复结果。"
        )


QUICK = {
    "/progress": "总结这条会话中已完成的研究工作、依据和仍待确认的问题。请勿修改文件。",
    "/check": "只读检查当前项目最近的实验日志，列出可验证的异常和对应路径。不要启动实验。",
    "/plan": "根据当前对话给出下一步实验计划，包括对照组、评估指标和预期风险。请勿执行。",
}
