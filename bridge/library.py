"""Read Codex's project catalog. Never change desktop settings or its SQLite files."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .codex import Problem, title


async def pages(rpc, method, **options):
    cursor = None
    seen = set()
    while True:
        result = await rpc.call(method, limit=80, cursor=cursor, **options)
        for row in result["data"]:
            yield row
        cursor = result.get("nextCursor")
        if not cursor:
            return
        if cursor in seen:
            raise Problem("Codex 返回了重复的分页标记，请刷新列表。")
        seen.add(cursor)


def desktop_assignments():
    # Some desktop builds have migrated projects but not their member threads.
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve()
    database = home / ".codex-global-state.sqlite"
    if not database.is_file():
        return {}
    try:
        with closing(
            sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.3)
        ) as db:
            rows = db.execute("""SELECT key,value FROM settings WHERE scope='global' AND key IN
               ('app-server-project-id-by-legacy-project-id-by-host','thread-project-assignments',
               'projectless-thread-ids')""")
            settings = {k: json.loads(v) for k, v in rows}
        mapping = settings.get(
            "app-server-project-id-by-legacy-project-id-by-host", {}
        ).get("local:" + str(home), {})
        assigned = {}
        for tid, info in settings.get("thread-project-assignments", {}).items():
            if info.get("projectKind") == "local":
                pid = info.get("projectId")
                assigned[tid] = mapping.get(pid, pid)
        assigned.update(
            dict.fromkeys(settings.get("projectless-thread-ids", []), "other")
        )
        return assigned
    except (sqlite3.Error, TypeError, ValueError, AttributeError):
        return {}


def project_for(thread, projects, assigned):
    known = {p["id"] for p in projects}
    for key in (thread.get("projectId"), assigned.get(thread["id"])):
        if key and (key in known or key == "other"):
            return key
    cwd = Path(thread["cwd"])
    # The deepest root wins. Prefer primary over secondary roots for equal paths.
    candidates = []
    for p in projects:
        for i, root in enumerate(p["roots"]):
            path = Path(root)
            if cwd.is_relative_to(path):
                candidates.append((len(path.parts), -i, p["id"]))
    return max(candidates)[2] if candidates else "other"


async def library(rpc):
    projects = []
    async for p in pages(rpc, "project/list"):
        roots = [r["path"] for r in p["roots"]]
        if not any(".chatgpt-projects" in Path(root).parts for root in roots):
            projects.append({"id": p["id"], "name": p["name"], "roots": roots})
    assigned = desktop_assignments()
    records = {}
    for archived in (False, True):
        async for t in pages(
            rpc,
            "thread/list",
            archived=archived,
            currentAccountOnly=True,
            useStateDbOnly=True,
            modelProviders=[],
            sortKey="updated_at",
        ):
            if t["id"] in records or ".chatgpt-projects" in Path(t["cwd"]).parts:
                continue
            records[t["id"]] = {
                "id": t["id"],
                "title": title(t),
                "time": t["updatedAt"],
                "cwd": t["cwd"],
                "project": project_for(t, projects, assigned),
                "archived": archived,
                "provider": t.get("modelProvider"),
                "model": t.get("model"),
                "effort": t.get("reasoningEffort"),
                "named": bool(t.get("name")),
            }
    projects.append({"id": "other", "name": "未归类", "roots": []})
    return projects, sorted(records.values(), key=lambda e: e["time"], reverse=True)


async def page_of_turns(rpc, tid, cursor=None, limit=12):
    return await rpc.call(
        "thread/turns/list",
        threadId=tid,
        cursor=cursor,
        limit=limit,
        itemsView="summary",
        sortDirection="desc",
    )
