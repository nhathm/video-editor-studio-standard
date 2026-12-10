"""How long `nve render` and `nve preview` took, step by step (`nve.timing/1`).

Each render writes `renders/<name>.timing.json` (a preview: `preview/timing.json`) and prints one line such as
`Rendered in 6m08s (cut 41s, compose 5m12s, cover 6s, qc 4s)`. The file also keeps what makes two measurements
comparable: the sha256 of every input file and of the storyboard, the encoder each step used, the tool versions and
the machine. That is the point of it: render the same input again on a later nve (a GPU encoder, a LUT instead of
the numpy grade, chunked render) and compare like with like. Two timings compare only when their `input` blocks
are equal.

Measuring stays out of the measured time: the machine facts and any source hash not cached yet are gathered
after the clock stops.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import platform
import time
from pathlib import Path
from typing import Iterator

from nve.util import dump_json, log, run

SCHEMA = "nve.timing/1"


class Stopwatch:
    """Wall-clock seconds per named step. A step entered twice adds up; time outside every step is `other`."""

    def __init__(self) -> None:
        self.t0 = time.perf_counter()
        self.end: float | None = None
        self.steps: dict[str, float] = {}

    @contextlib.contextmanager
    def step(self, name: str) -> Iterator[None]:
        t = time.perf_counter()
        try:
            yield
        finally:
            self.steps[name] = self.steps.get(name, 0.0) + time.perf_counter() - t

    def stop(self) -> float:
        self.end = time.perf_counter()
        return self.total

    @property
    def total(self) -> float:
        return (self.end if self.end is not None else time.perf_counter()) - self.t0


def fmt(seconds: float) -> str:
    """4.4s, 41s, 6m08s, 1h02m."""
    if seconds < 9.95:
        return f"{seconds:.1f}s"
    if seconds < 59.5:
        return f"{round(seconds)}s"
    m, s = divmod(round(seconds), 60)
    if m < 60:
        return f"{m}m{s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m"


def line(verb: str, total: float, steps: dict[str, float]) -> str:
    """`Rendered in 6m08s (cut 41s, compose 5m12s, cover 6s, qc 4s)`; steps under half a second are left out."""
    parts = [f"{k} {fmt(v)}" for k, v in steps.items() if k != "other" and v >= 0.5]
    return f"{verb} in {fmt(total)}" + (f" ({', '.join(parts)})" if parts else "")


def file_sha256(path: Path, cache: Path | None = None) -> str:
    """sha256 of a file. With `cache` (a project's analysis/hashes.json) the digest is kept by path, size and
    modification time, so a source is read once at ingest and not again on every render."""
    path = Path(path).resolve()
    st = path.stat()
    key = str(path)
    known: dict = {}
    if cache is not None:
        try:
            known = json.loads(Path(cache).read_text())
        except (OSError, ValueError):
            known = {}
        hit = known.get(key) or {}
        if hit.get("bytes") == st.st_size and hit.get("mtime_ns") == st.st_mtime_ns and hit.get("sha256"):
            return hit["sha256"]
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    if cache is not None:
        known[key] = {"sha256": digest, "bytes": st.st_size, "mtime_ns": st.st_mtime_ns}
        dump_json(Path(cache), known)
    return digest


def _out(cmd: list[str]) -> str | None:
    try:
        r = run(cmd, check=False, timeout=5)
    except Exception:  # noqa: BLE001  (missing tool, timeout): the fact is just unknown
        return None
    v = (r.stdout or "").strip()
    return v if r.returncode == 0 and v else None


def _read(path: str) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def machine() -> dict:
    """The computer the render ran on: model, chip, cores, memory, OS. Unknown facts are null."""
    m: dict = {"model": None, "chip": None, "cpus": os.cpu_count(), "ram_gb": None, "os": None,
               "arch": platform.machine() or None}
    system = platform.system()
    if system == "Darwin":
        m["model"] = _out(["sysctl", "-n", "hw.model"])
        m["chip"] = _out(["sysctl", "-n", "machdep.cpu.brand_string"])
        mem = _out(["sysctl", "-n", "hw.memsize"])
        m["ram_gb"] = round(int(mem) / 2 ** 30) if mem and mem.isdigit() else None
        ver = _out(["sw_vers", "-productVersion"])
        m["os"] = f"macOS {ver}" if ver else "macOS"
    elif system == "Linux":
        m["model"] = _read("/sys/devices/virtual/dmi/id/product_name").strip() or None
        for ln in _read("/proc/cpuinfo").splitlines():
            if ln.lower().startswith("model name"):
                m["chip"] = ln.split(":", 1)[1].strip()
                break
        for ln in _read("/proc/meminfo").splitlines():
            if ln.startswith("MemTotal:"):
                m["ram_gb"] = round(int(ln.split()[1]) / 2 ** 20)
                break
        try:
            m["os"] = platform.freedesktop_os_release().get("PRETTY_NAME")
        except OSError:
            m["os"] = f"Linux {platform.release()}"
    else:
        m["chip"] = platform.processor() or None
        m["os"] = f"{system} {platform.release()}".strip() or None
    return m


def inputs(prj, sb: dict, plan: dict) -> dict:
    """What the video is made from: each source the cut uses (sha256, size, codec, frame rate), the music file
    and the storyboard. Equal blocks mean the same input; only then are two timings comparable."""
    from nve import storyboard as SB
    try:
        infos = {s["id"]: s for s in json.loads(prj.p("analysis", "ingest.json").read_text())["sources"]}
    except (OSError, ValueError, KeyError):
        infos = {}
    cache = prj.p("analysis", "hashes.json")
    used = {v.get("src") for v in (sb.get("tracks") or {}).get("video", [])}
    srcs = []
    for s in sb.get("sources", []):
        if used and s["id"] not in used:
            continue
        path = prj.p(s["path"])
        info = infos.get(s["id"], {})
        e = {"id": s["id"], "name": path.name, "sha256": None, "bytes": None, "kind": info.get("kind", s.get("kind")),
             "codec": info.get("codec"), "vfr": info.get("vfr"), "fps": info.get("fps"),
             "size": [info["width"], info["height"]] if info.get("width") else None, "duration": info.get("duration")}
        if path.exists():
            e["sha256"], e["bytes"] = file_sha256(path, cache), path.stat().st_size
        srcs.append(e)
    out: dict = {"sources": srcs, "bgm": None, "storyboard_sha256": SB.content_hash(sb, full=True)}
    bgm = plan.get("bgm")
    if bgm and Path(bgm["path"]).exists():
        p = Path(bgm["path"])
        out["bgm"] = {"name": p.name, "sha256": file_sha256(p, cache), "bytes": p.stat().st_size}
    return out


def write(path: Path, kind: str, sw: Stopwatch, *, prj, ctx, sb: dict, plan: dict, engine: str, encode: dict,
          duration: float, phases: dict | None = None, output: str | None = None) -> dict:
    """Write the timing file for one render or preview and return the short form for the command's result.
    A measurement never fails the render it measures: if the file cannot be written, the result says why."""
    total = sw.total
    steps = {k: round(v, 2) for k, v in sw.steps.items()}
    steps["other"] = round(max(0.0, total - sum(sw.steps.values())), 2)
    short = {"file": str(path), "line": line("Rendered" if kind == "render" else "Previewed", total, sw.steps),
             "total": round(total, 2), "steps": steps, "ratio": round(total / duration, 2) if duration else None}
    try:
        _write(path, kind, total, steps, prj=prj, ctx=ctx, sb=sb, plan=plan, engine=engine, encode=encode,
               duration=duration, phases=phases, output=output)
    except Exception as e:  # noqa: BLE001
        log(f"timing file not written: {type(e).__name__}: {e}")
        short["file"], short["error"] = None, f"{type(e).__name__}: {e}"
    return short


def _write(path: Path, kind: str, total: float, steps: dict, *, prj, ctx, sb: dict, plan: dict, engine: str,
           encode: dict, duration: float, phases: dict | None, output: str | None) -> None:
    from nve import __version__
    from nve.env import HYPERFRAMES_VERSION
    env = ctx.env or {}
    tracks = sb.get("tracks") or {}
    st = sb.get("style") or {}
    o = sb.get("output") or {}
    hf = engine == "hyperframes"
    data = {
        "schema": SCHEMA, "kind": kind, "output": output, "at": dt.datetime.now().isoformat(timespec="seconds"),
        "nve": __version__, "hyperframes": HYPERFRAMES_VERSION if hf else None,
        "node": (env.get("node") or {}).get("version") if hf else None,
        "ffmpeg": (env.get("tools") or {}).get("ffmpeg"),
        "machine": machine(),
        "input": inputs(prj, sb, plan),
        "encode": encode,
        "video": {"duration": round(duration, 3), "fps": plan.get("fps") or o.get("fps"),
                  "size": [plan.get("W") or o.get("width"), plan.get("H") or o.get("height")],
                  "segments": len(tracks.get("video", [])), "scenes": len(tracks.get("scenes", [])),
                  "overlays": len(tracks.get("overlay", [])), "engine": engine, "look": st.get("look", "none"),
                  "key": bool((st.get("key") or {}).get("enabled")), "cover": bool((sb.get("cover") or {}).get("text"))},
        "steps": steps,
        "phases": {k: {p: round(v, 2) for p, v in ph.items()} for k, ph in (phases or {}).items() if ph},
        "total": round(total, 2),
        "ratio": round(total / duration, 2) if duration else None,
    }
    dump_json(path, data)
