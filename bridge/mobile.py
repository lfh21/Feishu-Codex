"""Private Feishu navigation. References are scoped to a single menu and account."""

import secrets
from datetime import datetime

from .codex import Problem, messages
from .library import page_of_turns

SIZE = 6


def plain(content):
    return {"tag": "plain_text", "content": content}


def menu_card(title, lines, actions, nonce):
    elements = [{"tag": "div", "text": plain("\n".join(lines))}]
    for i in range(0, len(actions), 3):
        elements.append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "type": "default",
                        "text": plain(label),
                        "value": {"menu": nonce, "choice": key},
                    }
                    for label, key in actions[i : i + 3]
                ],
            }
        )
    return {
        "config": {"wide_screen_mode": True, "enable_forward": False},
        "header": {"title": plain(title), "template": "blue"},
        "elements": elements,
    }


class Mobile:
    def __init__(self, bot):
        self.bot = bot
        self.desk = bot.desk
        self.reset()

    def reset(self):
        self.options = {}
        self.nonce = None
        self.cursor = None
        self.history_tid = None
        self.history_buffer = ""

    def menu(self, title, lines, options):
        self.nonce = secrets.token_hex(10)
        self.options = {key: action for label, key, action in options}
        actions = [(label, key) for label, key, action in options]
        self.bot.write(
            to=self.bot.owner,
            text=title + "\n" + "\n".join(lines),
            card=menu_card(title, lines, actions, self.nonce),
        )

    def show_projects(self):
        self.display("projects", "", 0)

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
            options.append((key, key, action))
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
        lines.append(
            "\n点编号或回复 /选 1 · /next 下一页\n/projects 项目 · /threads 全部 · /archive 归档"
        )
        self.menu(f"{heading}  {page + 1}/{last + 1}", lines, options)

    async def choose(self, key, nonce=None):
        if nonce is not None and nonce != self.nonce:
            raise Problem("卡片已失效，请发送 /projects。")
        action = self.options.get(key)
        if not action:
            raise Problem("没有这个选项，请发送 /projects 查看项目。")
        if action[0] == "browse":
            await self.browse(*action[1:])
        elif action[0] == "history":
            await self.history()
        else:
            self.desk.select(action[1])
            self.reset()
            entry = self.desk.find(action[1])
            mode = "已归档，仅可浏览" if entry["archived"] else "可直接发送消息"
            self.menu(
                "当前对话 · " + self.desk.project_name(entry),
                [
                    entry["title"] if entry["named"] else "未命名对话",
                    mode,
                    "/history 查看历史 · /projects 返回项目",
                ],
                [
                    ("查看历史", "history", ("history",)),
                    ("返回项目", "projects", ("browse", "projects", "", 0)),
                ],
            )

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
        self.bot.reply(chunk + note)

    async def handle(self, text):
        cmd, _, arg = text.partition(" ")
        arg = arg.strip()
        if cmd in ("/projects", "/menu", "/项目"):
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
