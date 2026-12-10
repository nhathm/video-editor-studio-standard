"""What goes into and comes out of each capability socket (ADR 048).

Each capability has a TypedDict for the job a stage sends and for the result an engine returns.
The router checks both when contract checks are on (tests, or NVE_CHECK_CONTRACTS=1 in dev runs);
in normal runs nothing is checked, so a user never pays for it.

Python 3.10 has no NotRequired, so optional keys live in a `total=False` subclass.
"""
from __future__ import annotations

import os
import types
import typing
from typing import Any, TypedDict

from nve.paths import NveError


class ContractError(NveError):
    """A stage sent a job, or an engine returned a result, that breaks the socket contract: a bug in nve."""


# --- transcribe -----------------------------------------------------------------------------------

class _TranscribeJob(TypedDict):
    src: str               # audio or video file
    out: str               # transcript JSON to write
    work: str              # scratch folder


class TranscribeJob(_TranscribeJob, total=False):
    language: str | None   # ISO code; None = detect


class TranscribeResult(TypedDict):
    out: str
    words: int


# --- cut ------------------------------------------------------------------------------------------

class _CutJob(TypedDict):
    segments: list         # resolved storyboard segments (see stages._segments)
    width: int
    height: int
    fps: int
    work: str
    out: str


class CutJob(_CutJob, total=False):
    xfades: list           # [{"i", "frames", "xfade"}]
    look: str
    skin: bool
    proxy: bool
    flip: bool
    no_loudnorm: bool


class _CutResult(TypedDict):
    out: str


class CutResult(_CutResult, total=False):
    segments: int
    graded_with: str


# --- key ------------------------------------------------------------------------------------------

class _KeyJob(TypedDict):
    src: str
    out: str               # person-only video with alpha (webm)
    width: int
    height: int
    fps: int


class KeyJob(_KeyJob, total=False):
    screen: str | None     # sampled screen colour "#RRGGBB" (from ingest), None = default
    mode: str              # "chroma" (green screen, default) or "matte" (plain background, Pro)


class KeyResult(TypedDict):
    out: str
    frames: int


# --- denoise --------------------------------------------------------------------------------------

class DenoiseJob(TypedDict):
    src: str               # audio or video file
    out: str               # 48 kHz mono WAV to write, on the source's timeline
    work: str              # scratch folder
    mode: str              # "reduce" (background down ~18 dB, the default) or "remove"


class _DenoiseResult(TypedDict):
    out: str


class DenoiseResult(_DenoiseResult, total=False):
    seconds: float


# --- compose --------------------------------------------------------------------------------------

class _ComposeJob(TypedDict):
    plan: dict             # compose_plan.build output
    work: str


class ComposeJob(_ComposeJob, total=False):
    out: str               # render the video here, or ...
    snapshot_at: list      # ... take stills at these times (seconds)
    snapshot_dir: str


class ComposeResult(TypedDict, total=False):
    out: str
    stills: list
    project: str
    encode: str            # the video encoder it used, e.g. "libx264 crf 18 medium" (render timings)
    phases: dict           # seconds per phase of the engine's own work, e.g. {"check": 12.1, "render": 65.0}


CONTRACTS: dict[str, tuple[type, type]] = {
    "transcribe": (TranscribeJob, TranscribeResult),
    "cut": (CutJob, CutResult),
    "key": (KeyJob, KeyResult),
    "denoise": (DenoiseJob, DenoiseResult),
    "compose": (ComposeJob, ComposeResult),
}


def enabled() -> bool:
    return os.environ.get("NVE_CHECK_CONTRACTS", "") not in ("", "0")


def _type_ok(value: Any, tp: Any) -> bool:
    if tp is Any:
        return True
    origin = typing.get_origin(tp)
    if origin in (typing.Union, types.UnionType):
        return any(_type_ok(value, t) for t in typing.get_args(tp))
    if tp is type(None):
        return value is None
    if tp is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if tp is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, origin or tp)


def problems(td: type, data: Any) -> list[str]:
    """Every way `data` breaks the TypedDict `td` (empty = fine). Extra keys are allowed: a stage may pass
    hints an engine ignores, and an engine may report more than the socket promises."""
    if not isinstance(data, dict):
        return [f"expected a dict, got {type(data).__name__}"]
    hints = typing.get_type_hints(td)
    out = [f"missing '{k}'" for k in sorted(td.__required_keys__) if k not in data]
    for k, tp in hints.items():
        if k in data and not _type_ok(data[k], tp):
            out.append(f"'{k}' should be {getattr(tp, '__name__', tp)}, got {type(data[k]).__name__}")
    return out


def _extra(capability: str, kind: str, data: dict) -> list[str]:
    if capability == "compose" and kind == "job" and "out" not in data and not ("snapshot_at" in data and "snapshot_dir" in data):
        return ["needs 'out' (render) or 'snapshot_at' + 'snapshot_dir' (stills)"]
    if capability == "denoise" and kind == "job" and data.get("mode") not in ("reduce", "remove"):
        return [f"'mode' should be 'reduce' or 'remove', got {data.get('mode')!r}"]
    if capability == "compose" and kind == "result" and "out" not in data and "stills" not in data:
        return ["needs 'out' or 'stills'"]
    return []


def check(capability: str, kind: str, data: Any, who: str = "") -> None:
    """Raise ContractError if `data` (kind "job" or "result") breaks the socket contract."""
    pair = CONTRACTS.get(capability)
    if pair is None:
        return
    td = pair[0] if kind == "job" else pair[1]
    errs = problems(td, data)
    if not errs and isinstance(data, dict):
        errs = _extra(capability, kind, data)
    if errs:
        raise ContractError(f"{capability} {kind}{' from ' + who if who else ''} breaks the contract: " + "; ".join(errs))
