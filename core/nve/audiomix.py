"""Balance sound effects against the music (both compose engines use this).

Block and transition sounds have volumes tuned for a voice-led video, where the music sits at about 0.1. When the
music carries the video (no speech, bgm volume >= MUSIC_LED), the same sounds drown in it. So, in a music-led video:
  - sound effects get SFX_GAIN (+6 dB), capped at SFX_CAP;
  - the music ducks by DUCK_DB under each sound effect (a short dip with soft edges), so the hit cuts through;
  - under a voice-over the music ducks by VOICE_DUCK_DB for as long as it speaks (about 0.1 of the music level).
A voice-led video is left as it is (the music is already low).
"""
from __future__ import annotations

MUSIC_LED = 0.3          # bgm volume from which the music, not a voice, carries the video
SFX_GAIN, SFX_CAP = 2.0, 0.9
DUCK_DB, VOICE_DUCK_DB = 6.0, 14.0
RAMP_IN, RAMP_OUT, HOLD_MAX, MIN_LEN = 0.04, 0.2, 0.6, 0.08


def music_led(plan: dict) -> bool:
    return bool(plan.get("bgm")) and float(plan["bgm"].get("volume", 0)) >= MUSIC_LED


def balance(plan: dict) -> None:
    """Fill plan["bgm"]["duck"] (intervals) and raise sound-effect volumes in a music-led video. Idempotent."""
    if not music_led(plan) or plan["bgm"].get("duck") is not None:
        return
    spans = []
    for x in plan["sfx"]:
        if x.get("kind", "sfx") == "voice":
            spans.append([x["at"], x["at"] + (x.get("dur") or 0), VOICE_DUCK_DB])
            continue
        x["volume"] = round(min(SFX_CAP, max(x["volume"], x["volume"] * SFX_GAIN)), 3)
        spans.append([x["at"], x["at"] + min(HOLD_MAX, x.get("dur") or HOLD_MAX), DUCK_DB])
    spans.sort()
    merged: list[list[float]] = []
    for a, b, db in spans:
        if merged and a <= merged[-1][1] + RAMP_OUT and db == merged[-1][2]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b, db])
    plan["bgm"]["duck"] = [[round(a, 3), round(b, 3), db] for a, b, db in merged]
    plan["bgm"]["duck_db"] = DUCK_DB


def duck_filter(bgm: dict) -> str:
    """ffmpeg `volume` filter for the music's duck envelope ('' when none): 1 outside, down by the span's dB (or
    duck_db) inside each [start, end(, dB)] span, linear ramps of RAMP_IN before and RAMP_OUT after."""
    spans = bgm.get("duck") or []
    if not spans:
        return ""
    terms = []
    for sp in spans:
        a, b = sp[0], sp[1]
        depth = 1 - 10 ** (-float(sp[2] if len(sp) > 2 else bgm.get("duck_db", DUCK_DB)) / 20)
        terms.append(f"{depth:.4f}*clip(min((t-{a - RAMP_IN:.3f})/{RAMP_IN},({b + RAMP_OUT:.3f}-t)/{RAMP_OUT}),0,1)")
    env = terms[0]
    for x in terms[1:]:
        env = f"max({env},{x})"
    return f"volume='1-{env}':eval=frame"


def length(path, at: float, end: float, cap: float | None) -> float:
    """How long a sound plays: to its file end, `cap` or the video end, but at least MIN_LEN (a 20 ms click must not
    be dropped by an engine). 0 when it starts after the end."""
    from pathlib import Path

    from nve.paths import NveError
    from nve.util import duration
    room = end - at
    if room <= 0:
        return 0.0
    try:
        file_len = duration(Path(path))
    except NveError:          # unreadable here; the engine will fail on it loudly anyway
        file_len = cap or 1.0
    return round(min(room, max(MIN_LEN, min(cap or 99, file_len))), 3)
