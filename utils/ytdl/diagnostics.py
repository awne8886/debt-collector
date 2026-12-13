"""Startup/diagnostic facts: memory use and what this host can actually do.

Owns memory_snapshot and environment_report (the "music env:" lines in the log and in
`/errors music`). Depends on options only.
"""

import logging
import os
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

from utils.ytdl.options import (
    PATH_ADDITIONS,
    _js_runtimes,
    _player_clients,
    ffmpeg_executable,
)


def memory_snapshot() -> str:
    """This process' RSS plus the container's usage/limit (Render caps small plans at 512 MB)."""
    parts: List[str] = []
    try:
        with open("/proc/self/status", encoding="ascii", errors="ignore") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    parts.append(f"rss={int(line.split()[1]) // 1024}MB")
                    break
    except OSError:
        pass
    for used_path, limit_path in (
        ("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory.max"),
        ("/sys/fs/cgroup/memory/memory.usage_in_bytes", "/sys/fs/cgroup/memory/memory.limit_in_bytes"),
    ):
        try:
            with open(used_path, encoding="ascii") as handle:
                used = int(handle.read().strip()) // (1024 * 1024)
            with open(limit_path, encoding="ascii") as handle:
                raw = handle.read().strip()
            limit = f"{int(raw) // (1024 * 1024)}MB" if raw.isdigit() and int(raw) < 1 << 50 else "unlimited"
            parts.append(f"container={used}MB/{limit}")
            break
        except (OSError, ValueError):
            continue
    return " ".join(parts) or "n/a"


def _run_text(command: List[str], timeout: float = 10.0) -> str:
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, errors="ignore"
        )
        return (done.stdout or "") + (done.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return ""


def environment_report() -> List[Tuple[int, str]]:
    """Blocking. (log level, line) facts that decide whether music can work on this host."""
    report: List[Tuple[int, str]] = []
    try:
        import yt_dlp

        report.append((logging.INFO, f"yt-dlp {yt_dlp.version.__version__}"))
    except Exception as exc:
        report.append((logging.ERROR, f"yt-dlp is not importable: {exc}"))

    if PATH_ADDITIONS:
        report.append((logging.INFO, f"Added to PATH: {', '.join(PATH_ADDITIONS)}"))

    ffmpeg: Optional[str] = ffmpeg_executable()
    if ffmpeg is None:
        report.append((logging.ERROR, "ffmpeg: NOT FOUND (set FFMPEG_PATH or install imageio-ffmpeg)"))
    else:
        first = (_run_text([ffmpeg, "-hide_banner", "-version"]).splitlines() or ["?"])[0]
        encoders = _run_text([ffmpeg, "-hide_banner", "-encoders"])
        protocols = _run_text([ffmpeg, "-hide_banner", "-protocols"])
        has_opus = "libopus" in encoders
        has_https = bool(re.search(r"^\s+https\s*$", protocols, re.MULTILINE))
        report.append((logging.INFO, f"ffmpeg: {ffmpeg} | {first[:80]}"))
        if not has_opus:
            report.append((logging.WARNING, "ffmpeg has no libopus encoder: Opus fallback playback will fail"))
        if not has_https:
            report.append((logging.ERROR, "ffmpeg has no https support: it can't open YouTube streams"))

    runtimes: Dict[str, Dict[str, Any]] = {n: c for n, c in _js_runtimes().items() if c.get("path")}
    if not runtimes:
        report.append(
            (
                logging.ERROR,
                "No JavaScript runtime (deno/node/bun) found on PATH: yt-dlp can't solve YouTube's "
                "challenges, so stream URLs may be refused or throttled",
            )
        )
    for name, config in runtimes.items():
        version = (_run_text([config["path"], "--version"]).splitlines() or ["?"])[0].strip()
        report.append((logging.INFO, f"JS runtime {name}: {config['path']} ({version[:40]})"))
        match = re.search(r"deno (\d+)\.(\d+)\.(\d+)", version) if name == "deno" else None
        if match and tuple(int(g) for g in match.groups()) < (2, 3, 0):
            report.append((logging.WARNING, f"Deno {version} is older than 2.3.0, which yt-dlp requires"))

    cookies_env: Optional[str] = os.getenv("YTDL_COOKIES_FILE")
    if not cookies_env:
        report.append((logging.INFO, "Cookies: YTDL_COOKIES_FILE not set"))
    elif not os.path.isfile(cookies_env):
        report.append((logging.WARNING, f"Cookies: {cookies_env} does not exist"))
    else:
        report.append((logging.INFO, f"Cookies: {cookies_env} ({os.path.getsize(cookies_env)} bytes)"))

    # Never log the proxy URL itself: it can carry credentials.
    report.append((logging.INFO, f"Proxy: {'configured (YTDL_PROXY)' if os.getenv('YTDL_PROXY', '').strip() else 'none'}"))
    clients_cfg: List[str] = _player_clients()
    report.append((logging.INFO, f"YouTube player clients: {', '.join(clients_cfg) or 'yt-dlp default'}"))

    report.append((logging.INFO, f"Memory: {memory_snapshot()}"))
    report.append((logging.INFO, f"Python {sys.version.split()[0]}"))
    return report
