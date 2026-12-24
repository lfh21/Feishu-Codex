"""Account reads and thread-scoped model choices for the next Codex turn."""

import asyncio
import math
import time
from datetime import datetime

from .codex import Problem
from .library import pages

LEVELS = {
    "none": "关闭",
    "minimal": "最低",
    "low": "低",
    "medium": "中",
    "high": "高",
    "xhigh": "特高",
    "max": "最高",
    "ultra": "极致",
}


def effort_name(value):
    return LEVELS.get(value, value or "默认")


def remaining_windows(response):
    """Fixed-duration windows can arrive in either slot. Never assume a missing value is 0%."""
    buckets = response.get("rateLimitsByLimitId") or {}
    main = buckets.get("codex") or response.get("rateLimits") or {}
    result = []
    for slot in ("primary", "secondary"):
        window = main.get(slot) or {}
        mins = window.get("windowDurationMins")
        used = window.get("usedPercent")
        if (
            not isinstance(mins, int)
            or mins <= 0
            or type(used) not in (int, float)
            or not math.isfinite(used)
        ):
            continue
        left = max(0, min(100, 100 - used))
        reset = window.get("resetsAt")
        try:
            when = (
                datetime.fromtimestamp(reset).strftime("%m/%d %H:%M") if reset else None
            )
        except (OSError, ValueError, TypeError, OverflowError):
            when = None
        result.append({"minutes": mins, "left": left, "reset": when})
    return sorted(result, key=lambda w: -w["minutes"])


def usage_lines(windows):
    result = []
    if not any(w["minutes"] == 10080 for w in windows):
        result.append("每周剩余  ·  暂无数据")
    for w in windows:
        mins = w["minutes"]
        label = {10080: "每周", 1440: "每日", 300: "5 小时"}.get(mins, f"{mins} 分钟")
        blocks = round(w["left"] / 10)
        line = f"{label}剩余  {w['left']:g}%   " + ("▰" * blocks + "▱" * (10 - blocks))
        if w["reset"]:
            line += f"\n{w['reset']} 重置 · 电脑本地时间"
        result.append(line)
    return result


class Controls:
    def __init__(self, desk):
        self.desk = desk
        self.overrides = {}
        self.models = {}
        self.windows = []
        self.checked = None
        self.stamp = 0
        self.lock = asyncio.Lock()

    def selection(self):
        item = self.desk.find(self.desk.tid) or {}
        model, effort = self.overrides.get(
            self.desk.tid, (item.get("model"), item.get("effort"))
        )
        return {
            "model": model,
            "effort": effort,
            "custom": self.desk.tid in self.overrides,
        }

    def turn_args(self, tid):
        if tid not in self.overrides:
            return {}
        model, effort = self.overrides[tid]
        return {"model": model, **({"effort": effort} if effort else {})}

    def summary(self):
        choice = self.selection()
        model = choice["model"]
        label = self.models.get(model, {}).get("label") or model or "跟随会话"
        return f"{label}  ·  思考 {effort_name(choice['effort'])}"

    async def load_models(self):
        items = {}
        try:
            async with asyncio.timeout(12):
                async for m in pages(self.desk.rpc, "model/list", includeHidden=False):
                    if m.get("hidden") or not m.get("model"):
                        continue
                    levels = [
                        v["reasoningEffort"]
                        for v in m.get("supportedReasoningEfforts", [])
                        if v.get("reasoningEffort")
                    ]
                    default = m.get("defaultReasoningEffort")
                    items[m["model"]] = {
                        "id": m["model"],
                        "label": m.get("displayName") or m["model"],
                        "levels": levels,
                        "default": default if default in levels else None,
                    }
        except (OSError, TimeoutError, Problem):
            raise Problem("无法获取可选模型，请检查 Codex 登录状态后重试。") from None
        self.models = items
        if not items:
            raise Problem("本机没有返回可用模型。")
        return items

    async def quota(self, refresh=False):
        async with self.lock:
            if not refresh and self.checked and time.monotonic() - self.stamp < 90:
                return self.windows
            try:
                async with asyncio.timeout(10):
                    data = await self.desk.rpc.call(
                        "account/rateLimits/read", excludeResetCreditDetails=True
                    )
                self.windows = remaining_windows(data)
            except (OSError, TimeoutError, Problem):
                self.windows = []
            self.stamp = time.monotonic()
            self.checked = datetime.now().strftime("%H:%M")
            return self.windows

    def apply(self, tid, model, effort=None):
        if not tid or tid != self.desk.tid:
            raise Problem("对话已变化，请重新打开面板。")
        item = self.desk.find(tid)
        if not item or item.get("archived") or self.desk.job:
            raise Problem("只可对当前空闲的未归档对话更改模型。")
        if model is None:
            self.overrides.pop(tid, None)
            return
        if model not in self.models:
            raise Problem("请选择本机可用的模型。")
        spec = self.models[model]
        if effort is not None and effort not in spec["levels"]:
            raise Problem("该模型不支持此思考强度。")
        self.overrides[tid] = (model, effort or spec["default"])
