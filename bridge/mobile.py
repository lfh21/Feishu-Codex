"""Private Feishu navigation. References are scoped to a single menu and account."""

import asyncio
import secrets
import time
from datetime import datetime

from .codex import Problem, messages
from .controls import effort_name, usage_lines
from .library import page_of_turns
from .writer import writer_status

SIZE = 6


def plain(content):
    return {"tag": "plain_text", "content": content}


def button(label, key, nonce, primary=False):
    return {
        "tag": "button",
        "type": "primary" if primary else "default",
        "text": plain(label),
        "value": {"menu": nonce, "choice": key},
    }


def menu_card(title, lines, actions, nonce):
    # Keep each list choice adjacent to its label even on narrow screens.
    elements = []
    numbered = [(label, k) for label, k in actions if k.isdigit()]
    if numbered:
        for line, (label, k) in zip(lines, numbered):
            elements.append(
                {"tag": "div", "text": plain(line), "extra": button(label, k, nonce)}
            )
        lines = lines[len(numbered) :]
    if lines:
        elements.append({"tag": "div", "text": plain("\n".join(lines).strip())})
    nav = [
        button(label, k, nonce, k in ("home", "models", "projects"))
        for label, k in actions
        if not k.isdigit()
    ]
    if nav:
        elements.append({"tag": "hr"})
    for i in range(0, len(nav), 3):
        elements.append({"tag": "action", "actions": nav[i : i + 3]})
    return {
        "config": {
            "wide_screen_mode": True,
            "enable_forward": False,
            "update_multi": True,
        },
        "header": {"title": plain(title), "template": "blue"},
        "elements": elements,
    }


class Mobile:
    def __init__(self, bot):
        self.bot = bot
        self.desk = bot.desk
        self.reset()

    def reset(self):
        self.menu_tid = None
        self.options = {}
        self.nonce = None
        self.cursor = None
        self.history_tid = None
        self.history_buffer = ""

    def menu(self, title, lines, options, home=False):
        self.menu_tid = self.desk.tid
        self.nonce = secrets.token_hex(10)
        self.options = {key: action for label, key, action in options}
        actions = [(label, key) for label, key, action in options]
        card = menu_card(title, lines, actions, self.nonce)
        if home:
            footer = lines[-2:]
            card["elements"][:1] = [
                {"tag": "div", "text": plain(lines[0])},
                {"tag": "div", "text": plain(lines[1])},
                {"tag": "hr"},
                {"tag": "div", "text": plain("\n".join(lines[2:-2]))},
            ]
            card["elements"].append(
                {"tag": "note", "elements": [plain("\n".join(footer))]}
            )
        self.bot.write(
            to=self.bot.owner,
            patch=self.bot.patching,
            text=title + "\n" + "\n".join(lines),
            card=card,
        )

    async def home(self, refresh=False, notice=""):
        desk = self.desk
        controls = desk.controls
        tid = desk.tid
        windows = await controls.quota(refresh)
        busy = await writer_status(tid) if not desk.job else None
        if tid != desk.tid:
            raise Problem("会话已切换，请重新发送 /home。")
        item = desk.find(tid) or {}
        status = "运行中" if desk.job else "原对话被占用" if busy else "羽研空闲"
        mode = (
            "已归档"
            if item.get("archived")
            else desk.feishu_mode
            if self.bot is desk.bot
            else ("工作区写入" if desk.write else "只读")
        )
        project = desk.project_name(item)
        name = desk.name if item.get("named", True) else "未命名对话"
        lines = [f"{project}  /  {name}", controls.summary(), *usage_lines(windows)]
        if desk.full_owner:
            lines.append(
                "飞书完整访问已开启，可联网并修改工作区外的文件。网页任务只读。"
            )
        if busy and not desk.job and not item.get("archived"):
            lines.append("请先在电脑上关闭这条对话，发送 /status 检查占用后再发消息。")
        if notice:
            lines.append(notice)
        lines.append("/projects 项目  ·  /threads 对话  ·  /history 历史")
        lines.append("/model 模型  ·  /effort 强度  ·  /usage 额度  ·  /权限")
        options = [
            ("项目", "projects", ("browse", "projects", "", 0)),
            ("项目对话", "threads", ("browse", "threads", item.get("project", ""), 0)),
            ("历史", "history", ("history",)),
            ("模型", "models", ("models", 0)),
            ("思考强度", "effort", ("efforts",)),
            ("刷新额度", "usage", ("home", True)),
            ("工作区权限", "mode", ("mode",)),
        ]
        self.menu(f"Codex  ·  {status}  /  {mode}", lines, options, home=True)

    def mode_menu(self):
        desk = self.desk
        item = desk.find(desk.tid)
        if not item:
            raise Problem("请先发送 /projects 选择对话。")
        if item.get("archived"):
            raise Problem("归档对话仅供浏览，不能开启写入。")
        if desk.job:
            raise Problem("任务运行中，请等本轮结束后再切换权限。")
        mode = (
            desk.feishu_mode
            if self.bot is desk.bot
            else ("工作区写入" if desk.write else "只读沙箱")
        )
        lines = [f"{desk.project_name(item)} / {desk.name}", f"执行目录 · {desk.cwd}\n"]
        if desk.full_owner:
            lines.append("飞书任务可联网、执行命令并修改工作区外的文件。网页任务只读。")
            options = [("切回只读", "read", ("readonly",))]
        elif desk.write:
            lines.append("当前允许修改或删除工作区文件。发送 /只读 可切回只读沙箱。")
            options = [("切回只读", "read", ("readonly",))]
        else:
            lines.append(
                "飞书和网页任务将能修改或删除工作区文件，包括该目录下的子项目。切换对话后恢复只读。"
            )
            lines.append("\n核对目录后，两分钟内点「允许工作区写入」或回复 /确认写入。")
            options = [
                (
                    "允许工作区写入",
                    "grant",
                    ("grant", desk.permission_epoch, desk.cwd, time.monotonic() + 120),
                )
            ]
        if self.bot is desk.bot and desk.allow_full_access and not desk.full_owner:
            options.append(("完整访问", "full", ("full",)))
        options.append(("返回首页", "home", ("home",)))
        self.menu("工作区权限 · " + mode, lines, options)

    def full_menu(self):
        desk = self.desk
        if self.bot is not desk.bot or not self.bot.owner or not desk.allow_full_access:
            raise Problem(
                "完整访问未授权。请在电脑上用 start-full.cmd 启动并重新绑定。"
            )
        if desk.full_owner:
            raise Problem("已开启完整访问，发送 /只读 可关闭。")
        item = desk.find(desk.tid)
        if not item or item.get("archived") or desk.job:
            raise Problem("只可为当前空闲、未归档的对话开启完整访问。")
        self.menu(
            "确认飞书完整访问",
            [
                f"{desk.project_name(item)} / {desk.name}\n执行目录 · {desk.cwd}",
                "后续私聊任务能联网、执行命令，并以当前系统账号的权限读取、修改或删除工作区外文件。网页任务只读。",
                "两分钟内点击下方按钮或发送 /确认完整权限。切换对话、解绑或发送 /只读 后关闭。",
            ],
            [
                (
                    "确认完整访问",
                    "confirm_full",
                    (
                        "confirm_full",
                        desk.permission_epoch,
                        desk.cwd,
                        time.monotonic() + 120,
                        self.bot.owner,
                    ),
                ),
                ("取消", "home", ("home",)),
            ],
        )

    async def change_mode(self, write, epoch=None, cwd=None, expires=None, owner=None):
        desk = self.desk
        if (write or owner is not None) and (
            epoch != desk.permission_epoch
            or cwd != desk.cwd
            or time.monotonic() >= expires
        ):
            raise Problem("写入确认已失效，请重新发送 /权限。")
        if owner is not None:
            if (
                self.bot is not desk.bot
                or not owner
                or owner != self.bot.owner
                or not desk.allow_full_access
            ):
                raise Problem("绑定已变化，完整访问未启用。")
            item = desk.find(desk.tid)
            if not item or item.get("archived") or str(cwd) != item["cwd"]:
                raise Problem("当前对话或目录已变化，请重新核对。")
        desk.select(desk.tid, write, remote=self.bot is desk.bot)
        self.reset()
        if owner is not None:
            desk.full_owner = owner
            await self.home(notice="飞书完整访问已开启。发送 /只读 可关闭。")
            return
        await self.home(
            notice="已允许工作区写入，下轮生效。" if write else "已恢复只读沙箱。"
        )

    async def model_menu(self, page=0):
        desk = self.desk
        tid = desk.tid
        choices = list((await desk.controls.load_models()).values())
        if tid != desk.tid:
            raise Problem("会话已变化，请重新选择。")
        picked = desk.controls.selection()["model"]
        last = (len(choices) - 1) // SIZE
        page = min(page, last)
        lines = []
        options = []
        for index, spec in enumerate(choices[page * SIZE : (page + 1) * SIZE], 1):
            key = str(index)
            selected = spec["id"] == picked
            lines.append(f"{key}   {spec['label']}" + ("   ✓" if selected else ""))
            options.append(
                ("强度" if selected else "选择", key, ("efforts", spec["id"], tid))
            )
        lines.append("回复 /选 编号 继续选择思考强度。")
        if page:
            options.append(("上一页", "prev", ("models", page - 1)))
        if page < last:
            options.append(("下一页", "next", ("models", page + 1)))
        options.extend(
            [
                ("跟随会话", "follow", ("apply", tid, None, None)),
                ("首页", "home", ("home",)),
            ]
        )
        self.menu(f"切换模型  ·  {page + 1}/{last + 1}", lines, options)

    async def effort_menu(self, model=None, tid=None):
        desk = self.desk
        tid = tid or desk.tid
        models = await desk.controls.load_models()
        if desk.tid != tid:
            raise Problem("会话已变化，请重新选择。")
        selected = desk.controls.selection()
        model = model or selected["model"]
        if model not in models:
            raise Problem("此会话模型不在当前列表，请用 /model 选择模型。")
        spec = models[model]
        lines = []
        options = []
        for index, level in enumerate(spec["levels"] or [None], 1):
            key = str(index)
            current = level == selected["effort"] and model == selected["model"]
            hint = (
                "  ✓" if current else ("  · 默认" if level == spec["default"] else "")
            )
            lines.append(f"{key}   {effort_name(level)}   {level or ''}{hint}")
            options.append(("使用", key, ("apply", tid, model, level)))
        lines.append("选定后仅用于本对话后续任务。回复 /选 编号 确认。")
        options.extend(
            [("返回模型", "models", ("models", 0)), ("首页", "home", ("home",))]
        )
        self.menu("思考强度  ·  " + spec["label"], lines, options)

    async def apply(self, tid, model, effort):
        desk = self.desk
        if model:
            await desk.controls.load_models()
        desk.controls.apply(tid, model, effort)
        await self.home(
            notice="已选择，下次发送生效。" if model else "已恢复跟随会话。"
        )

    async def browse(self, kind="projects", query="", page=0):
        await self.desk.catalog()
        self.display(kind, query, page)

    def display(self, kind, query, page):
        projects = self.desk.projects
        entries = self.desk.entries
        active = [t for t in entries if not t["archived"]]
        if kind == "projects":
            heading = "Codex · 项目"
            rows = [
                (
                    f"{p['name']}  ·  {sum(t['project'] == p['id'] for t in active)} 条",
                    ("browse", "threads", p["id"], 0),
                )
                for p in projects
            ]
        else:
            if kind == "search":
                group = [
                    t for t in entries if query.casefold() in t["title"].casefold()
                ]
                heading = "搜索结果"
            elif kind == "archive":
                heading = "已归档 · 仅浏览"
                group = [t for t in entries if t["archived"]]
            else:
                group = [t for t in active if not query or t["project"] == query]
                heading = next(
                    (p["name"] for p in projects if p["id"] == query), "全部对话"
                )
            rows = []
            for t in group:
                name = t["title"] if t.get("named") else "未命名对话"
                if kind != "threads" or not query:
                    name = self.desk.project_name(t) + " / " + name
                marker = "● " if t["id"] == self.desk.tid else ""
                prefix = "归档 · " if t["archived"] else ""
                day = datetime.fromtimestamp(t["time"]).strftime("%m/%d")
                rows.append((f"{marker}{prefix}{name[:42]} · {day}", ("use", t["id"])))
        last = max(0, (len(rows) - 1) // SIZE)
        page = min(page, last)
        lines = []
        options = []
        for i, (label, action) in enumerate(rows[page * SIZE : (page + 1) * SIZE], 1):
            key = str(i)
            lines.append(f"{key}  {label}")
            options.append(
                (
                    "进入"
                    if kind == "projects"
                    else "查看"
                    if kind == "archive"
                    else "切换",
                    key,
                    action,
                )
            )
        if not lines:
            lines.append("没有符合条件的对话。")
        if page:
            options.append(("上一页", "prev", ("browse", kind, query, page - 1)))
        if page < last:
            options.append(("下一页", "next", ("browse", kind, query, page + 1)))
        if kind != "projects":
            options.append(("项目", "projects", ("browse", "projects", "", 0)))
        else:
            options.extend(
                [
                    ("全部对话", "threads", ("browse", "threads", "", 0)),
                    ("归档", "archive", ("browse", "archive", "", 0)),
                ]
            )
        options.append(("首页", "home", ("home",)))
        lines.append(
            "\n回复 /选 编号 或点击按钮 · /home 首页\n/next 下一页 · /threads 全部 · /archive 归档"
        )
        self.menu(f"{heading}  {page + 1}/{last + 1}", lines, options)

    async def choose(self, key, nonce=None):
        if self.menu_tid != self.desk.tid or (
            nonce is not None and nonce != self.nonce
        ):
            raise Problem("卡片已失效，请发送 /home 重新打开。")
        action = self.options.get(key)
        if not action:
            raise Problem("没有这个选项，请发送 /projects 查看项目。")
        kind, *params = action
        if kind == "browse":
            await self.browse(*params)
        elif kind in ("history", "more"):
            await self.history(kind == "more")
        elif kind == "home":
            await self.home(*params)
        elif kind == "mode":
            self.mode_menu()
        elif kind == "full":
            self.full_menu()
        elif kind == "confirm_full":
            await self.change_mode(False, *params)
        elif kind == "grant":
            await self.change_mode(True, *params)
        elif kind == "readonly":
            await self.change_mode(False)
        elif kind == "models":
            await self.model_menu(*params)
        elif kind == "efforts":
            await self.effort_menu(*params)
        elif kind == "apply":
            await self.apply(*params)
        elif kind == "use":
            self.desk.select(params[0])
            self.reset()
            await self.home(notice="已切换对话。")

    async def history(self, older=False):
        tid = self.desk.tid
        if not tid or not self.desk.find(tid):
            raise Problem("请先通过 /projects 选择一条对话。")
        if not older:
            self.cursor = None
            self.history_tid = tid
            self.history_buffer = ""
        elif self.history_tid != tid or not (self.cursor or self.history_buffer):
            raise Problem("没有更早的记录，或会话已切换。请发送 /history。")
        if not self.history_buffer:
            page = await page_of_turns(self.desk.rpc, tid, self.cursor, 2)
            if self.desk.tid != tid:
                raise Problem("会话已切换，请重新发送 /history。")
            self.cursor = page.get("nextCursor")
            self.history_buffer = (
                "\n\n".join(
                    ("我" if m["role"] == "user" else "Codex") + " · " + m["text"]
                    for m in messages(page["data"])
                )
                or "本页没有可展示的文本。"
            )
        chunk, self.history_buffer = (
            self.history_buffer[:2100],
            self.history_buffer[2100:],
        )
        note = (
            "\n\n/more 继续阅读"
            if self.cursor or self.history_buffer
            else "\n\n已到最早记录"
        )
        options = [("首页", "home", ("home",))]
        if self.cursor or self.history_buffer:
            options.insert(0, ("继续阅读", "more", ("more",)))
        self.menu("对话历史", [chunk + note], options)

    async def handle(self, text):
        cmd, _, arg = text.partition(" ")
        arg = arg.strip()
        if cmd in ("/home", "/menu", "/首页"):
            await self.desk.catalog()
            await self.home()
        elif text in ("/只读", "/mode read", "/mode read-only", "/权限 只读"):
            await self.change_mode(False)
        elif text in ("/完整权限", "/完整访问"):
            self.full_menu()
        elif text == "/确认完整权限":
            if "confirm_full" not in self.options:
                raise Problem("请先发送 /完整权限 核对风险和目标对话。")
            await self.choose("confirm_full")
        elif text in ("/确认写入", "/mode confirm"):
            if "grant" not in self.options:
                raise Problem("请先发送 /权限 并核对当前目录。")
            await self.choose("grant")
        elif cmd in ("/权限", "/mode", "/写入"):
            self.mode_menu()
        elif cmd in ("/usage", "/limits", "/额度"):
            await self.home(refresh=True)
        elif cmd in ("/model", "/模型"):
            if arg == "auto":
                await self.apply(self.desk.tid, None, None)
            elif arg:
                await self.effort_menu(arg)
            else:
                await self.model_menu()
        elif cmd in ("/effort", "/强度", "/思考"):
            if arg:
                model = self.desk.controls.selection()["model"]
                if not model:
                    raise Problem("请先发送 /model 选择模型。")
                await self.apply(self.desk.tid, model, arg)
            else:
                await self.effort_menu()
        elif cmd in ("/projects", "/项目"):
            await self.browse()
        elif cmd in ("/threads", "/对话"):
            await self.browse("threads")
        elif cmd in ("/archive", "/归档"):
            await self.browse("archive")
        elif cmd in ("/search", "/搜索"):
            if not arg:
                raise Problem("请输入 /search 关键词")
            await self.browse("search", arg)
        elif cmd in ("/选", "/select", "/use"):
            await self.choose(arg)
        elif cmd in ("/next", "/prev"):
            await self.choose(cmd[1:])
        elif cmd in ("/history", "/历史"):
            await self.history()
        elif cmd == "/more":
            await self.history(True)
        else:
            return False
        return True


class LocalPanel:
    """Render the same card locally, without a Feishu token, transport or callback state."""

    owner = "local"
    patching = False

    def __init__(self, desk):
        self.desk = desk
        self.lock = asyncio.Lock()
        self.mobile = Mobile(self)
        self.output = None

    def write(self, **frame):
        self.output = frame["card"]

    async def render(self, key, nonce, confirm):
        self.output = None
        if key is None:
            await self.mobile.home()
        else:
            if (
                not nonce
                or nonce != self.mobile.nonce
                or self.mobile.menu_tid != self.desk.tid
            ):
                raise Problem("面板已过期，请重新打开。")
            action = self.mobile.options.get(key)
            if action and action[0] == "use" and self.desk.bot.owner and not confirm:
                return {"confirm": True}
            await self.mobile.choose(key, nonce)
            if action and action[0] == "apply":
                self.desk.bot.mobile.reset()
        return {"card": self.output}
