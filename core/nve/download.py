"""Fetch from a link (Facebook reel, YouTube / Shorts, TikTok, ...) with yt-dlp, in every edition (ADR 056).

`fetch` gets a video (Pro `nve ref`: the file is temporary, `nve ref --clean` deletes it); `fetch_audio` gets only
the soundtrack (`nve assets from-link`). Never uses the user's browser cookies or logins: only public videos.
"""
from __future__ import annotations

import importlib.util
import re
import shutil
import sys
from pathlib import Path

from nve.paths import NveError
from nve.util import retry_once, run

URL_RE = re.compile(r"^https?://", re.I)
MAX_MB = 400


def is_url(s: str) -> bool:
    return bool(URL_RE.match(s.strip()))


def ytdlp_cmd() -> list[str] | None:
    """yt-dlp from nve's own Python first (kept up to date by nve-setup), else the one on PATH."""
    if importlib.util.find_spec("yt_dlp") is not None:
        return [sys.executable, "-m", "yt_dlp"]
    exe = shutil.which("yt-dlp")
    return [exe] if exe else None


def ytdlp_version() -> str | None:
    cmd = ytdlp_cmd()
    if not cmd:
        return None
    r = run([*cmd, "--version"], check=False)
    return (r.stdout or "").strip() or None


def update() -> dict:
    """Upgrade yt-dlp in nve's own Python to the newest release (`nve update-ytdlp`). Setup installs the pinned
    version (ADR 049); this is the one deliberate exception, for when a site changed and the pin no longer works."""
    before = ytdlp_version()
    r = run([sys.executable, "-m", "pip", "install", "--quiet", "--upgrade", "yt-dlp"], check=False, timeout=600)
    if r.returncode != 0:
        raise NveError("Could not update yt-dlp: " + ((r.stderr or r.stdout or "").strip().splitlines() or ["pip failed"])[-1][:200])
    return {"before": before, "after": ytdlp_version()}


def _need_cmd() -> list[str]:
    cmd = ytdlp_cmd()
    if not cmd:
        raise NveError("yt-dlp is not installed. Local: run `nve update-ytdlp` (or nve-setup again). "
                       "Otherwise ask the user to download the video and send the file.")
    return cmd


def _download(args: list[str], out_dir: Path, stem: str, what: str) -> Path:
    def go():
        r = run(args, check=False, timeout=900)
        got = sorted(p for p in out_dir.glob(f"{stem}.*") if p.suffix not in (".json", ".part"))
        if r.returncode != 0 or not got:
            tail = (r.stderr or r.stdout or "").strip().splitlines()[-3:]
            raise RuntimeError(" | ".join(tail) or f"yt-dlp exit {r.returncode}")
        return got[0]

    try:
        return retry_once(go, what)
    except RuntimeError as e:
        msg = str(e)
        hint = ("The site blocked the download (common for YouTube from servers, or private / age-limited videos). "
                "Ask the user to download the video and send the file.")
        if "Unsupported URL" in msg:
            hint = "This link is not a video yt-dlp knows. Ask for a direct link to the video, or the file."
        elif "Sign in" in msg or "login" in msg.lower() or "private" in msg.lower():
            hint = "The video needs a login or is private; nve never uses the user's accounts. Ask for the file."
        elif "does not pass filter" in msg or "larger than max-filesize" in msg:
            hint = f"The video is too long or too big for music (at most {AUDIO_MAX_MIN} min, {AUDIO_MAX_MB} MB)."
        raise NveError(f"Could not download the video: {msg[:300]}\n{hint}") from None


BASE = ["--no-playlist", "--no-cookies", "--no-warnings", "--quiet", "--no-progress", "--socket-timeout", "30"]
AUDIO_MAX_MIN, AUDIO_MAX_MB = 20, 100


def fetch(url: str, out_dir: Path) -> Path:
    """Download one public video to out_dir/video.mp4 (<= 1080x1920). Retries once, then explains."""
    cmd = _need_cmd()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("video.*"):
        old.unlink()
    args = [*cmd, *BASE, "-f", "bv*[height<=1920][width<=1920]+ba/b[height<=1920]/b", "--merge-output-format", "mp4",
            "--max-filesize", f"{MAX_MB}M", "-o", str(out_dir / "video.%(ext)s"), url]
    return _download(args, out_dir, "video", "download of the reference video")


def fetch_audio(url: str, out_dir: Path) -> tuple[Path, dict]:
    """The soundtrack of one public video (best audio stream, no video) and its title, uploader, duration, link.
    At most AUDIO_MAX_MIN minutes / AUDIO_MAX_MB MB."""
    import json
    cmd = _need_cmd()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("linkaudio.*"):
        old.unlink()
    args = [*cmd, *BASE, "-f", "bestaudio/best", "--max-filesize", f"{AUDIO_MAX_MB}M",
            "--match-filter", f"duration <= {AUDIO_MAX_MIN * 60}", "--write-info-json",
            "-o", str(out_dir / "linkaudio.%(ext)s"), url]
    path = _download(args, out_dir, "linkaudio", "download of the video's audio")
    info: dict = {}
    meta = out_dir / "linkaudio.info.json"
    if meta.exists():
        raw = json.loads(meta.read_text(encoding="utf-8"))
        info = {k: raw.get(k) for k in ("title", "uploader", "duration", "description", "webpage_url")}
        meta.unlink()
    return path, info
