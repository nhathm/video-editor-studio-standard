"""Engines are adapters that plug into a capability socket (transcribe, cut, key, denoise, compose).

The preference chain per capability comes from INSTALL_ROOT/engines.json, can be pinned per
workspace (studio.json "engines") or per storyboard ("engines"). The router tries each engine in
order: unavailable -> skip, failure -> fall back to the next, and says so in one line.
Adding an engine = one module here, listed in _registry(), + one line in engines.json.
Stages never name an engine.

Contracts (ADR 048): the job and result of each socket are TypedDicts in contracts.py. Adapters
report failures as EngineError(code, detail); the code says, in words a user understands, what
went wrong. An adapter that crashes with any other exception is a bug: the router still falls
back, but notes it and counts it in <workspace>/.nve/engine_crashes.json, which doctor shows.
"""
from __future__ import annotations

import json
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nve import edition
from nve.engines import contracts
from nve.paths import INSTALL_ROOT, NveError
from nve.util import log

# code -> what Claude can tell the user (Claude says it in the user's language, in plain words).
CODES: dict[str, str] = {
    "no_network": "it needs the internet and could not reach the site it downloads from",
    "no_key": "it needs an account key that is not set or was refused",
    "missing_tool": "a program it needs is not installed here",
    "unavailable": "it is not set up on this computer",
    "bad_input": "it could not read the input file",
    "failed": "it ran but did not finish",
    "crashed": "it hit an unexpected error in nve",
    "not_installed": "this engine is not part of this nve",
}


# job["mode"] when a job leaves it out (engines with `modes` only run for jobs of their mode)
DEFAULT_MODE: dict[str, str] = {"key": "chroma"}


class EngineError(Exception):
    """An engine could not do the job. `code` is a key of CODES; `detail` is for logs and developers."""

    def __init__(self, code: str, detail: str = "", user_hint: str | None = None):
        if code not in CODES:
            raise ValueError(f"unknown engine error code {code!r}")
        self.code, self.detail = code, detail
        self.user_hint = user_hint or CODES[code]
        super().__init__(detail or self.user_hint)


@dataclass
class Ctx:
    env: dict
    workspace: Path | None
    project: Any = None          # nve.project.Project
    storyboard: dict | None = None
    notes: list[str] = field(default_factory=list)


class Engine:
    id = "base"
    capability = "none"
    modes: tuple[str, ...] = ()   # job["mode"] values this engine handles; empty = any. Others skip it quietly.
    feature: str | None = None    # nve.edition feature it needs; other editions skip it quietly (no note, no hint)

    def available(self, ctx: Ctx) -> tuple[bool, str | EngineError]:
        """(True, "") or (False, why). `why` is a short reason, or an EngineError to give it a code."""
        return True, ""

    def run(self, job: dict, ctx: Ctx) -> dict:
        raise NotImplementedError


class NoEngine(NveError):
    """Every engine in the chain was skipped or failed. `attempts` = [{"engine", "code", "detail"}]."""

    def __init__(self, capability: str, attempts: list[dict]):
        self.capability, self.attempts = capability, attempts
        tried = "; ".join(f"{a['engine']} [{a['code']}]: {a['detail']}" for a in attempts)
        hints = list(dict.fromkeys(f"{a['engine']}: {a['hint']}" for a in attempts))
        super().__init__(f"No engine could do '{capability}'. Tried: {tried}\nFor the user: " + "; ".join(hints))


def _registry() -> dict[str, type[Engine]]:
    from nve.engines import compose_ass, compose_hyperframes, cut_ffmpeg, denoise, key, key_ai, transcribe
    out: dict[str, type[Engine]] = {}
    for mod in (transcribe, cut_ffmpeg, key, key_ai, denoise, compose_hyperframes, compose_ass):
        for e in mod.ENGINES:
            out[f"{e.capability}.{e.id}"] = e
    return out


def chain(capability: str, ctx: Ctx) -> list[str]:
    default = json.loads((INSTALL_ROOT / "engines.json").read_text())["chains"]
    pins = {}
    if ctx.workspace and (ctx.workspace / "studio.json").exists():
        pins.update(json.loads((ctx.workspace / "studio.json").read_text()).get("engines", {}))
    if ctx.storyboard:
        pins.update(ctx.storyboard.get("engines", {}))
    base = list(default.get(capability, []))
    if capability in pins:
        pinned = pins[capability]
        base = [pinned] + [e for e in base if e != pinned]
    return base


CRASH_FILE = ".nve/engine_crashes.json"


def record_crash(ctx: Ctx, name: str, err: BaseException) -> None:
    """Count an adapter crash per engine in the workspace, so `nve doctor` can show regressions."""
    if not ctx.workspace:
        return
    from nve import __version__
    p = ctx.workspace / CRASH_FILE
    try:
        data = json.loads(p.read_text()) if p.exists() else {}
        e = data.setdefault(name, {"count": 0})
        e.update(count=e["count"] + 1, last=time.strftime("%Y-%m-%d %H:%M"), version=__version__,
                 error=f"{type(err).__name__}: {str(err)[:200]}")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=1))
    except (OSError, ValueError) as e:
        log(f"could not record the crash of {name}: {e}")


def crashes(ws: Path | None) -> dict:
    p = ws / CRASH_FILE if ws else None
    try:
        return json.loads(p.read_text()) if p and p.exists() else {}
    except (OSError, ValueError):
        return {}


def run_capability(capability: str, job: dict, ctx: Ctx, only: str | None = None) -> dict:
    check = contracts.enabled()
    if check:
        contracts.check(capability, "job", job)
    reg = _registry()
    attempts: list[dict] = []

    def skip(eid: str, err: EngineError) -> None:
        attempts.append({"engine": eid, "code": err.code, "detail": (err.detail or err.user_hint).splitlines()[0],
                         "hint": err.user_hint})

    for eid in ([only] if only else chain(capability, ctx)):
        cls = reg.get(f"{capability}.{eid}")
        if cls is None:
            skip(eid, EngineError("not_installed", "not installed"))
            continue
        if cls.modes and job.get("mode", DEFAULT_MODE.get(capability)) not in cls.modes and not only:
            continue   # e.g. a green-screen keyer in a chain asked for background removal
        if cls.feature and not edition.has(cls.feature):
            continue   # not part of this edition: never mention it
        eng = cls()
        ok, why = eng.available(ctx)
        if not ok:
            skip(eid, why if isinstance(why, EngineError) else EngineError("unavailable", str(why)))
            continue
        try:
            res = eng.run(job, ctx)
        except EngineError as e:
            skip(eid, e)
            log(f"{capability}.{eid} failed [{e.code}], falling back: {e}")
            continue
        except contracts.ContractError:
            raise
        except NveError as e:   # a helper nve raised inside the adapter: treat as a plain failure
            skip(eid, EngineError("failed", str(e) or type(e).__name__))
            log(f"{capability}.{eid} failed, falling back: {e}")
            continue
        except Exception as e:  # noqa: BLE001  a bug in the adapter: still fall back, but count it
            skip(eid, EngineError("crashed", f"{type(e).__name__}: {e}"))
            log(f"{capability}.{eid} crashed, falling back:\n{traceback.format_exc()}")
            record_crash(ctx, f"{capability}.{eid}", e)
            continue
        if check:
            contracts.check(capability, "result", res, who=eid)
        if attempts:
            msg = f"{capability}: used {eid} (skipped " + "; ".join(
                f"{a['engine']} [{a['code']}]: {a['detail']}" for a in attempts) + ")"
            log(msg)
            ctx.notes.append(msg)
        res["engine"] = eid
        return res
    raise NoEngine(capability, attempts)
