"""yt-dlp and ffmpeg options: binaries, JS runtimes, cookies, proxy, clients.

Owns ffmpeg_executable, ffmpeg_input_options, _base_options, the cookie-file
helpers, the JS-runtime detection (and its DENO_V8_FLAGS default, set on import)
and _player_clients. Depends on utils.warp for the proxy.
"""

import functools
import logging
import os
import shutil
import sysconfig
import tempfile
from typing import Any, Dict, List, Optional

from utils import warp

log = logging.getLogger("debt-collector.music.ytdl.options")


@functools.lru_cache(maxsize=1)
def ffmpeg_executable() -> Optional[str]:
    """FFMPEG_PATH, then ffmpeg on PATH, then the static binary from imageio-ffmpeg."""
    override: Optional[str] = os.getenv("FFMPEG_PATH")
    if override:
        found = shutil.which(override)
        if found:
            return found
    on_path: Optional[str] = shutil.which("ffmpeg")
    if on_path:
        return on_path
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


class _YtdlLogger:
    """Keep yt-dlp out of stderr; real failures surface as ExtractionError instead.

    Warnings are kept so a failed attempt can log why (skipped clients, missing PO
    tokens, failed JS challenges) without flooding the logs when things work.
    """

    def __init__(self) -> None:
        self.warnings: List[str] = []

    def debug(self, message: str) -> None:
        pass

    def info(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        log.debug("yt-dlp: %s", message)
        if len(self.warnings) < 20:
            self.warnings.append(message)

    def error(self, message: str) -> None:
        log.debug("yt-dlp: %s", message)


@functools.lru_cache(maxsize=1)
def _js_runtimes() -> Dict[str, Dict[str, Any]]:
    """YouTube needs a JavaScript runtime; yt-dlp only auto-enables deno, so enable any we find.

    deno is always listed: yt-dlp also finds the copy pip installs (yt-dlp[deno]) next to
    Python, which isn't always on PATH.
    """
    runtimes: Dict[str, Dict[str, Any]] = {"deno": {}}
    runtimes.update({name: {} for name in ("node", "bun") if shutil.which(name)})
    found: List[str] = [name for name in ("deno", "node", "bun") if _runtime_installed(name)]
    try:
        from yt_dlp.version import __version__ as ytdlp_version
    except Exception:
        ytdlp_version = "unknown"
    log.info("yt-dlp version %s", ytdlp_version)
    if found:
        log.info("JavaScript runtimes available to yt-dlp: %s", ", ".join(found))
    else:
        log.warning(
            "No JavaScript runtime (deno, node or bun) found; YouTube playback will fail. "
            "Install requirements.txt again (it includes deno)."
        )
    return runtimes


def _runtime_installed(name: str) -> bool:
    if shutil.which(name):
        return True
    scripts: str = sysconfig.get_path("scripts") or ""
    return bool(scripts) and shutil.which(name, path=scripts) is not None


# yt-dlp runs deno to solve YouTube's JavaScript challenge. Uncapped, that took the
# 512 MB Render instance over its limit, which kills the whole bot; with a capped heap,
# deno failing just fails that client group and the rotation moves on.
os.environ.setdefault("DENO_V8_FLAGS", "--max-old-space-size=128")


def _base_options() -> Dict[str, Any]:
    options: Dict[str, Any] = {
        "logger": _YtdlLogger(),
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 15,
        "retries": 3,
        "extractor_retries": 1,  # other clients are tried instead of retrying one
        "cachedir": _cache_dir(),
        "source_address": "0.0.0.0",  # prefer IPv4; YouTube blocks many IPv6 ranges
    }
    options["js_runtimes"] = {name: dict(config) for name, config in _js_runtimes().items()}
    cookies: Optional[str] = _cookie_file()
    if cookies:
        options["cookiefile"] = _writable_cookie_file(cookies)
    proxy: Optional[str] = _route_proxy()
    if proxy:
        # The proxy has its own address, so don't pin the outgoing socket to IPv4.
        options["proxy"] = proxy
        options.pop("source_address", None)
    clients: List[str] = _player_clients()
    if clients:
        options["extractor_args"] = {"youtube": {"player_client": clients}}
    return options


def _cache_dir() -> str:
    """yt-dlp caches YouTube's player JS and solved challenges here.

    Without it every play downloads and re-solves the player script, which takes tens
    of seconds on a small host (Render's free instances get a tenth of a CPU).
    """
    return os.getenv("YTDL_CACHE_DIR", "").strip() or os.path.join(
        tempfile.gettempdir(), "yt-dlp-cache"
    )


def _route_proxy() -> Optional[str]:
    """Where YouTube traffic goes: YTDL_PROXY, else WARP when it's running, else direct."""
    return os.getenv("YTDL_PROXY", "").strip() or warp.proxy_url()


def ffmpeg_input_options() -> List[str]:
    """ffmpeg options so the audio goes the same way as yt-dlp's requests.

    YouTube ties each stream URL to the IP address that asked for it, so behind a
    proxy (YTDL_PROXY or WARP), ffmpeg must fetch through the same proxy or it gets
    HTTP 403. ffmpeg only speaks HTTP proxies, not SOCKS.
    """
    proxy: Optional[str] = _route_proxy()
    if not proxy:
        return []
    if proxy.lower().startswith(("http://", "https://")):
        return ["-http_proxy", proxy]
    _warn_socks_once(proxy.split("://", 1)[0])
    return []


@functools.lru_cache(maxsize=1)
def _warn_socks_once(scheme: str) -> None:
    log.warning(
        "YTDL_PROXY uses %s, which ffmpeg can't use, so audio is fetched without the proxy and "
        "YouTube may refuse it (HTTP 403). Use an http:// proxy instead (wireproxy can "
        "serve one with an [http] section).",
        scheme,
    )


def _cookie_file() -> Optional[str]:
    """The cookies file from YTDL_COOKIES_FILE, or None (with a warning) if it isn't there."""
    configured: str = os.getenv("YTDL_COOKIES_FILE", "").strip()
    return _find_cookie_file(configured) if configured else None


@functools.lru_cache(maxsize=4)
def _find_cookie_file(configured: str) -> Optional[str]:
    if os.path.isfile(configured):
        return configured
    # A common slip: "etc/secrets/cookies.txt" instead of "/etc/secrets/cookies.txt".
    rooted: str = os.path.join(os.sep, configured)
    if not os.path.isabs(configured) and os.path.isfile(rooted):
        log.warning("YTDL_COOKIES_FILE=%s not found; using %s instead", configured, rooted)
        return rooted
    log.warning("YTDL_COOKIES_FILE=%s doesn't exist; YouTube will be used without cookies", configured)
    return None


@functools.lru_cache(maxsize=4)
def _writable_cookie_file(path: str) -> str:
    """yt-dlp rewrites the cookies file, so copy a read-only one (e.g. a Render Secret File)."""
    if os.access(path, os.W_OK):
        return path
    target: str = os.path.join(tempfile.gettempdir(), "ytdl-cookies.txt")
    try:
        shutil.copyfile(path, target)
        os.chmod(target, 0o600)
    except OSError as exc:
        log.warning("Couldn't copy read-only cookies file %s: %s", path, exc)
        return path
    log.info("Cookies file %s is read-only; using a writable copy at %s", path, target)
    return target


def _player_clients() -> List[str]:
    """YTDL_PLAYER_CLIENTS, e.g. "tv_simply,web_embedded": which YouTube clients yt-dlp asks."""
    raw: str = os.getenv("YTDL_PLAYER_CLIENTS", "")
    return [c.strip() for c in raw.split(",") if c.strip()]
