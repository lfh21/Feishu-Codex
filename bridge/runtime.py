"""Locate Codex for each new app-server process, including after desktop updates."""

import ctypes
import os
import re
import shutil
from pathlib import Path

FAMILY = "OpenAI.Codex_2p2nqsd0c76g0"
INSUFFICIENT_BUFFER = 122


def _windows_packages():
    """Read the current user's package registrations, not WindowsApps directory names."""
    if os.name != "nt":
        return
    api = ctypes.WinDLL("kernel32.dll")
    count = ctypes.c_uint32()
    size = ctypes.c_uint32()
    packages = api.GetPackagesByPackageFamily
    if (
        packages(FAMILY, ctypes.byref(count), None, ctypes.byref(size), None)
        != INSUFFICIENT_BUFFER
    ):
        return
    names = (ctypes.c_wchar_p * count.value)()
    buffer = ctypes.create_unicode_buffer(size.value)
    if packages(FAMILY, ctypes.byref(count), names, ctypes.byref(size), buffer):
        return
    for name in names[: count.value]:
        match = re.fullmatch(
            r"OpenAI\.Codex_(\d+\.\d+\.\d+\.\d+)_[^_]+__2p2nqsd0c76g0", name
        )
        if not match:
            continue
        length = ctypes.c_uint32()
        if (
            api.GetPackagePathByFullName(name, ctypes.byref(length), None)
            != INSUFFICIENT_BUFFER
        ):
            continue
        path = ctypes.create_unicode_buffer(length.value)
        if not api.GetPackagePathByFullName(name, ctypes.byref(length), path):
            yield tuple(map(int, match[1].split("."))), Path(path.value)


def candidates():
    """Prefer the registered desktop build, then the app hint, then the user's CLI."""
    try:
        installed = sorted(_windows_packages(), reverse=True)
    except (AttributeError, OSError):
        installed = []
    seen = set()
    for _, root in installed:
        exe = root / "app" / "resources" / "codex.exe"
        if exe.is_file() and exe not in seen:
            seen.add(exe)
            yield str(exe), "桌面版"
    hint = Path(os.environ.get("CODEX_APP_RUNTIME_CLI_PATH", ""))
    if (
        hint.is_absolute()
        and hint.name.lower() in ("codex", "codex.exe")
        and hint not in seen
        and hint.is_file()
    ):
        seen.add(hint)
        yield str(hint), "桌面版"
    fallback = shutil.which("codex")
    if fallback and Path(fallback) not in seen:
        yield fallback, "命令行版"


def runtime_label(source, handshake):
    # Only expose the version, never the complete user agent or local paths.
    match = re.search(
        r"/(\d+\.\d+\.\d+[\w.+-]*)(?=\s|$)", handshake.get("userAgent", "")
    )
    return f"Codex {source}" + (f" {match[1]}" if match else "")
