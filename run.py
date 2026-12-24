import argparse
import json
import threading
import webbrowser
from pathlib import Path

import uvicorn

from bridge.server import Desk, make_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="飞书科研助手 · 本地工作台")
    parser.add_argument("--cwd", type=Path)
    parser.add_argument("--thread")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--open", action="store_true")
    parser.add_argument(
        "--allow-full-access",
        action="store_true",
        help="允许首次绑定的飞书账号在私聊中确认完整访问",
    )
    args = parser.parse_args()
    if args.allow_full_access:
        print(
            "完整访问可用。绑定账号确认后，飞书任务能联网并修改工作区外的文件。请勿分享绑定指令。"
        )
    local = Path(__file__).parent / ".local" / "target.json"
    saved = (
        json.loads(local.read_text("utf-8-sig"))
        if local.exists() and not args.cwd
        else {}
    )
    cwd = (args.cwd or Path(saved.get("cwd", "."))).resolve(strict=True)
    thread = args.thread or saved.get("thread")
    if args.open:
        threading.Timer(
            1.8, webbrowser.open, args=(f"http://127.0.0.1:{args.port}/",)
        ).start()
    uvicorn.run(
        make_app(
            Desk(cwd, thread, allow_full_access=args.allow_full_access), args.port
        ),
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
        workers=1,
    )
