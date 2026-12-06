"""Apple Vision masks (macOS 14+) through a small Swift helper, compiled with swiftc on first use.

The helper (vision_matte.swift) is built once into ~/.nve/bin/vision_matte-<source hash> and streams 8-bit masks:
`person` (soft person matte, steady over time) and `instance` (every foreground object, so a held laptop or cup
is included). Used by the Pro key engines as the AI matte: no model download, runs on the Neural Engine.
"""
from __future__ import annotations

import hashlib
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterator

SRC = Path(__file__).with_name("vision_matte.swift")
BIN_DIR = Path.home() / ".nve" / "bin"


def unavailable() -> str | None:
    """Why the helper cannot run here, else None. Only a check: never builds."""
    if sys.platform != "darwin":
        return "Apple Vision needs macOS"
    try:
        major = int(platform.mac_ver()[0].split(".")[0])
    except ValueError:
        major = 0
    if major < 14:
        return "Apple Vision masks need macOS 14 or newer"
    if not _binary().exists() and not shutil.which("swiftc"):
        return "swiftc missing (install the Xcode command line tools: xcode-select --install)"
    return None


def _binary() -> Path:
    h = hashlib.sha256(SRC.read_bytes()).hexdigest()[:12]
    return BIN_DIR / f"vision_matte-{h}"


def helper() -> Path:
    """The compiled helper; builds it the first time (about 30 s)."""
    exe = _binary()
    if exe.exists():
        return exe
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    tmp = exe.with_suffix(".tmp")
    r = subprocess.run(["swiftc", "-O", str(SRC), "-o", str(tmp)], capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not tmp.exists():
        raise RuntimeError("swiftc failed: " + (r.stderr or r.stdout or "")[-300:])
    tmp.replace(exe)
    for old in BIN_DIR.glob("vision_matte-*"):   # older builds of the helper
        if old != exe:
            old.unlink(missing_ok=True)
    return exe


def masks(src: str | Path, width: int, height: int, mode: str = "person") -> Iterator[tuple]:
    """Yield per frame: (person,) / (instance,) / (person, instance) as HxW uint8 arrays."""
    import numpy as np
    n = 2 if mode == "both" else 1
    size = width * height
    p = subprocess.Popen([str(helper()), str(src), mode, str(width), str(height)], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    try:
        while True:
            buf = p.stdout.read(size * n)
            if len(buf) < size * n:
                break
            a = np.frombuffer(buf, np.uint8).reshape(n, height, width)
            yield tuple(a[i] for i in range(n))
    finally:
        p.stdout.close()
        err = p.stderr.read().decode(errors="replace")
        p.stderr.close()
        if p.wait() not in (0, -13) and err:   # -13: we stopped reading early
            raise RuntimeError("Apple Vision helper failed: " + err[-300:])
