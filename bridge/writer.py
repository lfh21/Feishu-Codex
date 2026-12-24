"""Advisory writer status. Never edit, delete or acquire Codex's lock file."""

import asyncio
import os
from pathlib import Path
from uuid import UUID

RELEASE = "请等任务完成，在电脑上关闭这条对话。若仍占用，请保持羽研运行并完全退出 Codex 桌面端，再发 /status 检查。"
BUSY = (
    "原对话正被桌面端或其他 Codex 进程占用。本条消息未提交、未排队。"
    + RELEASE
    + "释放后请手动重发。"
)


def _windows_in_use(path):
    """Query Restart Manager for open handles. No process details or shutdown calls."""
    import ctypes
    from ctypes import wintypes

    rm = ctypes.WinDLL("rstrtmgr.dll")
    session = wintypes.DWORD()
    key = ctypes.create_unicode_buffer(33)
    if rm.RmStartSession(ctypes.byref(session), 0, key):
        return None
    try:
        resource = wintypes.LPCWSTR(str(path))
        if rm.RmRegisterResources(session, 1, ctypes.byref(resource), 0, None, 0, None):
            return None
        needed = wintypes.UINT()
        count = wintypes.UINT()
        reasons = wintypes.DWORD()
        result = rm.RmGetList(
            session,
            ctypes.byref(needed),
            ctypes.byref(count),
            None,
            ctypes.byref(reasons),
        )
        if result in (0, 234):  # ERROR_MORE_DATA when a process uses the file
            return needed.value > 0
        return None
    finally:
        rm.RmEndSession(session)


async def writer_status(tid):
    # The lock file can outlive the writer. Its existence alone says nothing.
    if os.name != "nt" or not tid:
        return None
    try:
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        path = home / "thread-writer-locks" / f"{UUID(tid)}.lock"
        if not path.parent.is_dir():
            return None
        if not path.is_file():
            return False
        return await asyncio.wait_for(asyncio.to_thread(_windows_in_use, path), 2)
    except (AttributeError, OSError, ValueError, TimeoutError):
        return None
