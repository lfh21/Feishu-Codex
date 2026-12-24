import asyncio
import socket
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr

from .codex import Problem, Rpc, Task, history, messages, threads, title, unfinished
from .feishu import QUICK, Feishu


class Desk:
    def __init__(self, cwd, tid):
        self.cwd, self.tid = cwd, tid
        self.name = "尚未选择对话"
        self.job = self.runner = self.rpc = None
        self.bot = Feishu(self)
        self.error = ""
        self.write = False
        self.lock = asyncio.Lock()

    async def catalog(self):
        async with self.lock:
            if not self.rpc or self.rpc.reader.done():
                if self.rpc:
                    await self.rpc.close()
                self.rpc = await Rpc(self.cwd).__aenter__()
            entries = await threads(self.rpc, self.cwd)
            if not self.tid and entries:
                self.tid = entries[0]["id"]
            if self.tid and not any(e["id"] == self.tid for e in entries):
                t = (await self.rpc.call("thread/read", threadId=self.tid))["thread"]
                if Path(t["cwd"]).resolve() != self.cwd:
                    raise Problem("绑定目标不在当前工作区，请检查启动参数。")
                entries.insert(
                    0, {"id": self.tid, "title": title(t), "time": t["updatedAt"]}
                )
            self.entries = entries
            if self.tid:
                self.name = next(e["title"] for e in entries if e["id"] == self.tid)
            return entries

    def start(self, text, source):
        if not text.strip() or len(text) > 8000:
            raise Problem("请输入 1 至 8000 个字符。")
        if self.job:
            raise Problem("已有任务正在运行，请等待完成。")
        if not self.tid or not self.rpc:
            raise Problem("请先在工作台选择有效对话。")
        self.error = ""
        self.job = Task(self.tid, text.strip(), source, self.write)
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


class Settings(BaseModel):
    thread: str
    write: bool = False


def make_app(desk, port):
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
            "cwd": str(desk.cwd),
            "host": socket.gethostname(),
            "quick": QUICK,
        }

    @app.get("/api/state")
    async def state():
        job, bot = desk.job, desk.bot
        return {
            "thread": desk.tid,
            "write": desk.write,
            "error": desk.error,
            "job": {"source": job.source, "preview": job.preview, "text": job.prompt}
            if job
            else None,
            "feishu": bot.state,
            "bound": bool(bot.owner),
            "warning": bot.warning,
        }

    @app.get("/api/messages")
    async def read(limit: int = 12):
        if not desk.rpc or not desk.tid:
            raise Problem("请先选择对话。")
        tid = desk.tid
        data = await history(desk.rpc, tid, min(60, max(1, limit)))
        return {
            "thread": tid,
            "messages": messages(data),
            "pending": unfinished(data),
            "more": len(data) == limit and limit < 60,
        }

    @app.post("/api/settings")
    async def select(body: Settings):
        if desk.job:
            raise Problem("请等待当前任务结束。")
        if not any(e["id"] == body.thread for e in getattr(desk, "entries", [])):
            raise Problem("请选择列表内的对话。")
        if desk.bot.owner and desk.tid != body.thread:
            raise Problem("请先断开飞书，避免误切换已绑定的对话。")
        if desk.tid != body.thread:
            desk.bot.code = None
        desk.tid, desk.write, desk.error = body.thread, body.write, ""
        desk.name = next(e["title"] for e in desk.entries if e["id"] == desk.tid)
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
