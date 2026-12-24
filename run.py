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
    args = parser.parse_args()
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
        make_app(Desk(cwd, thread), args.port),
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
        workers=1,
    )
