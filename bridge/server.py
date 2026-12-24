import asyncio
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr

from .codex import Problem, Rpc, Task, messages, unfinished
from .controls import Controls
from .feishu import QUICK, Feishu
from .library import library, page_of_turns
from .mobile import LocalPanel


class Desk:
    def __init__(self, cwd, tid, *, allow_full_access=False):
        self.cwd, self.tid = cwd, tid
        self.name = "尚未选择对话"
        self.job = self.runner = self.rpc = None
        self.controls = Controls(self)
        self.bot = Feishu(self)
        self.error = ""
        self.write = False
        self.remote_write = False
        self.allow_full_access = allow_full_access
        self.full_owner = None
        self.permission_epoch = 0
        self.lock = asyncio.Lock()
        self.root = cwd
        self.entries = []
        self.projects = []

    async def catalog(self):
        async with self.lock:
            if not self.rpc or self.rpc.reader.done():
                if self.rpc:
                    await self.rpc.close()
                self.rpc = await Rpc(self.root).__aenter__()
            elif not self.job and self.rpc.desktop_changed():
                # Refresh only the catalog process. Leave any running turn alone.
                previous = self.rpc
                replacement = await Rpc(self.root).__aenter__()
                if previous.pending or self.job:
                    await replacement.close()
                else:
                    self.rpc = replacement
                    await previous.close()
            projects, entries = await library(self.rpc)
            self.projects, self.entries = projects, entries
            if not self.tid:
                self.tid = next(
                    (
                        e["id"]
                        for e in entries
                        if Path(e["cwd"]) == self.root and not e["archived"]
                    ),
                    None,
                )
            if self.tid:
                item = self.find(self.tid)
                if item:
                    self.name = item["title"]
                    if Path(item["cwd"]) != self.cwd or (
                        item["archived"] and (self.write or self.full_owner)
                    ):
                        self.set_mode(False)
                    self.cwd = Path(item["cwd"])
                elif not self.job:
                    self.name = "原对话已不可见，请重新选择"
                    self.tid = None
                    self.set_mode(False)
                    self.bot.code = None
            return entries

    def find(self, tid):
        return next((e for e in self.entries if e["id"] == tid), None)

    def project_name(self, item):
        return next(
            (p["name"] for p in self.projects if p["id"] == item.get("project")),
            "未归类",
        )

    def set_mode(self, write, *, remote=False):
        self.permission_epoch += 1
        self.full_owner = None
        self.write = write
        self.remote_write = write and remote

    @property
    def feishu_mode(self):
        if self.full_owner and self.full_owner == self.bot.owner:
            return "完整访问"
        return "工作区写入" if self.write else "只读沙箱"

    def select(self, tid, write=False, *, remote=False):
        if self.job:
            raise Problem("请等待当前任务结束。")
        item = self.find(tid)
        if not item:
            raise Problem("请选择列表内的对话。")
        if tid != self.tid:
            self.bot.mobile.reset()
            self.bot.code = None
            write = False
        if item.get("archived") and write:
            raise Problem("归档对话仅供查看。")
        self.set_mode(write, remote=remote)
        self.tid, self.name, self.error = tid, item["title"], ""
        self.cwd = Path(item.get("cwd", self.root))

    def start(self, text, source):
        if not text.strip() or len(text) > 8000:
            raise Problem("请输入 1 至 8000 个字符。")
        if self.job:
            raise Problem("已有任务正在运行，请等待完成。")
        if not self.tid or not self.rpc:
            raise Problem("请先在工作台选择有效对话。")
        selected = self.find(self.tid)
        if selected and selected.get("archived"):
            raise Problem("归档对话仅供查看，请切换到未归档对话。")
        if not self.cwd.is_dir():
            raise Problem("此会话的原工作目录不可用，无法发送。")
        self.error = ""
        full = source == "飞书" and self.full_owner is not None
        if full and (
            not self.allow_full_access
            or self.full_owner != self.bot.owner
            or not selected
            or Path(selected["cwd"]) != self.cwd
        ):
            self.set_mode(False)
            raise Problem("完整访问授权已失效，请核对绑定和工作目录。")
        self.job = Task(
            self.tid,
            text.strip(),
            source,
            self.write,
            self.controls.turn_args(self.tid),
            full_access=full,
        )
        self.permission_epoch += 1
        self.runner = asyncio.create_task(self.run(self.job, self.bot.owner))

    async def run(self, job, owner):
        try:
            try:
                async with asyncio.timeout(1800):
                    answer = await job.run(self.cwd)
            except Problem as exc:
                self.error = answer = str(exc)
            except TimeoutError:
                self.error = answer = "等待超时，请在桌面检查任务状态，勿重复提交。"
            except Exception:  # noqa: BLE001 - redact transport data before sending to the bot
                self.error = answer = "Codex 通信失败，请核对 CLI 和当前会话。"
            if job.source == "飞书" and owner and owner == self.bot.owner:
                self.bot.reply(answer)
        finally:
            self.job = None

    async def close(self):
        await self.bot.disconnect()
        if self.job:
            self.runner.cancel()
            await asyncio.gather(self.runner, return_exceptions=True)
        if self.rpc:
            await self.rpc.close()


class Input(BaseModel):
    text: str = Field(max_length=8000)
    thread: str


class Credentials(BaseModel):
    app: str = Field(pattern=r"^cli_[A-Za-z0-9_-]{4,80}$")
    secret: SecretStr = Field(min_length=8, max_length=256)


class Project(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    root: str = Field(min_length=1, max_length=1024)


class Move(BaseModel):
    thread: str
    project: str


class PanelAction(BaseModel):
    nonce: str | None = None
    key: str | None = None
    confirm: bool = False


class Settings(BaseModel):
    epoch: int | None = None
    confirm: bool = False
    thread: str
    write: bool = False


def make_app(desk, port):
    preview = LocalPanel(desk)

    @asynccontextmanager
    async def lifespan(_):
        yield
        await desk.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @app.middleware("http")
    async def secure(req: Request, call_next):
        host = req.headers.get("host")
        origin = req.headers.get("origin")
        if (
            host not in allowed
            or (origin and origin != "http://" + host)
            or (
                req.url.path.startswith("/api/")
                and req.headers.get("x-desk") != "local"
            )
            or (req.method == "POST" and origin != "http://" + host)
        ):
            return JSONResponse({"detail": "拒绝跨站请求"}, 403)
        try:
            response = await call_next(req)
        except Exception:  # noqa: BLE001 - never expose local exceptions to a client
            return JSONResponse(
                {"detail": "本地服务异常，请检查 Codex 安装与连接。"}, 503
            )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'; connect-src 'self'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(Problem)
    async def safe_error(_, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.exception_handler(RequestValidationError)
    async def bad_input(_, exc):
        return JSONResponse({"detail": "请检查输入格式或长度。"}, 422)

    @app.get("/api/catalog")
    async def catalog():
        return {
            "threads": await desk.catalog(),
            "projects": desk.projects,
            "cwd": str(desk.cwd),
            "host": socket.gethostname(),
            "quick": QUICK,
        }

    @app.get("/api/state")
    async def state():
        job, bot = desk.job, desk.bot
        return {
            "thread": desk.tid,
            "cwd": str(desk.cwd),
            "write": desk.write,
            "feishuFull": bool(desk.full_owner),
            "fullAvailable": desk.allow_full_access,
            "epoch": desk.permission_epoch,
            "selection": desk.controls.selection(),
            "modelLabel": desk.controls.summary(),
            "runtime": getattr(desk.rpc, "runtime", ""),
            "error": desk.error,
            "job": {"source": job.source, "preview": job.preview, "text": job.prompt}
            if job
            else None,
            "feishu": bot.state,
            "bound": bool(bot.owner),
            "warning": bot.warning,
        }

    @app.post("/api/panel")
    async def panel(body: PanelAction):
        if not desk.rpc:
            raise Problem("请先加载工作台。")
        async with preview.lock:
            return await preview.render(body.key, body.nonce, body.confirm)

    @app.get("/api/messages")
    async def read(cursor: str | None = None):
        if not desk.rpc or not desk.tid:
            raise Problem("请先选择对话。")
        tid = desk.tid
        result = await page_of_turns(desk.rpc, tid, cursor)
        data = result["data"]
        return {
            "thread": tid,
            "messages": messages(data),
            "pending": unfinished(data) if not cursor else False,
            "cursor": result.get("nextCursor"),
        }

    @app.post("/api/settings")
    async def select(body: Settings):
        if (body.write or body.epoch is not None) and (
            body.epoch != desk.permission_epoch or body.thread != desk.tid
        ):
            raise Problem("对话或权限状态已变更，请刷新后重新打开工作区权限。")
        if desk.bot.owner and desk.tid != body.thread and not body.confirm:
            raise Problem("切换将同步到飞书，请确认。")
        desk.select(body.thread, body.write)
        return {"ok": True}

    @app.post("/api/project")
    async def create_project(body: Project):
        if not desk.rpc or not body.name.strip():
            raise Problem("请先加载工作台并输入项目名称。")
        root = Path(body.root.strip())
        if (
            str(root).startswith(("\\\\", "//"))
            or not root.is_absolute()
            or not root.is_dir()
        ):
            raise Problem("请填写本机已存在的文件夹绝对路径。")
        async with desk.lock:
            result = await desk.rpc.call(
                "project/create",
                name=body.name.strip(),
                roots=[{"path": str(root.resolve())}],
                idempotencyKey=str(uuid4()),
            )
        return {"id": result["project"]["id"]}

    @app.post("/api/move")
    async def move(body: Move):
        async with desk.lock:
            entry = desk.find(body.thread)
            if desk.job or not entry or entry["archived"]:
                raise Problem("仅可整理空闲、未归档的对话。")
            if not any(
                p["id"] == body.project and p["id"] != "other" for p in desk.projects
            ):
                raise Problem("请选择已有的 Codex 项目。")
            result = await desk.rpc.call(
                "thread/metadata/update", threadId=body.thread, projectId=body.project
            )
            if result["thread"]["projectId"] != body.project:
                raise Problem("Codex 没有确认新的项目归属，请刷新。")
            entry["project"] = body.project
        return {"ok": True}

    @app.post("/api/send")
    async def send(body: Input):
        if body.thread != desk.tid:
            raise Problem("当前会话已变化，请刷新。")
        desk.start(body.text, "工作台")
        return {"ok": True}

    @app.post("/api/stop")
    async def stop():
        if desk.job:
            await desk.job.stop()
        return {"ok": True}

    @app.post("/api/connect")
    async def connect(body: Credentials):
        async with desk.lock:
            await desk.bot.connect(body.app, body.secret.get_secret_value())
        return {"ok": True}

    @app.post("/api/disconnect")
    async def disconnect():
        async with desk.lock:
            await desk.bot.disconnect()
        return {"ok": True}

    @app.post("/api/pair")
    async def pair():
        if not desk.rpc or not desk.tid:
            raise Problem("请先选择对话。")
        return {"code": desk.bot.pair()}

    app.mount(
        "/", StaticFiles(directory=Path(__file__).parent.parent / "web", html=True)
    )
    return app
