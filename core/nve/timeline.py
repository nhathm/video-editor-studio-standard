"""Source-time <-> output-time mapping. The cut engine and the planner share this math, so the
word timings Claude plans against are exactly the ones the render produces."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

# Pure hesitation sounds. Deliberately NOT "à", "ạ", "ở" (real Vietnamese words).
FILLERS = {"um", "uh", "erm", "er", "ah", "hmm", "mm", "uhm", "umm",
           "ờ", "ừ", "ừm", "ừa", "ơ", "ầm", "ờm", "ơm"}


def seg_frames(src_in: float, src_out: float, speed: float, fps: int) -> int:
    return max(1, int(round((src_out - src_in) / speed * fps)))


def segments(video_track: list[dict], speed: float, fps: int) -> list[dict]:
    """Each kept range with its output offset and frame-exact output duration."""
    out, t = [], 0.0
    for r in video_track:
        sp = float(r.get("speed", speed))
        # `hold`: the frame at `in` frozen for that many seconds (ADR 057)
        n = max(1, int(round(float(r["hold"]) * fps))) if r.get("hold") else seg_frames(r["in"], r["out"], sp, fps)
        d = n / fps
        out.append({**r, "speed": sp, "frames": n, "out_start": round(t, 4), "out_dur": round(d, 4)})
        t += d
    return out


def total_duration(video_track: list[dict], speed: float, fps: int) -> float:
    return round(sum(s["out_dur"] for s in segments(video_track, speed, fps)), 3)


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFC", (text or "").strip())
    return re.sub(r"-{2,}$", "", text).strip()   # Scribe marks cut-off words with a trailing "--"


def is_filler(text: str) -> bool:
    return re.sub(r"[^\w]", "", text.lower()) in FILLERS


def corrections_path(transcript: Path) -> Path:
    t = Path(transcript)
    return t.with_name(f"{t.stem}.corrections.json")


def load_raw_words(transcript: Path) -> list[dict]:
    if not transcript or not Path(transcript).exists():
        return []
    data = json.loads(Path(transcript).read_text())
    words = data if isinstance(data, list) else data.get("words", [])
    return [w for w in words if w.get("type", "word") == "word" and w.get("start") is not None and w.get("end") is not None]


def apply_corrections(words: list[dict], fixes: list[dict]) -> tuple[list[dict], list[str]]:
    """Spelling fixes from the transcript review: [{"i": index, "from": original, "to": corrected}].
    Text only, timings never change. "to": "" deletes the word. A fix whose "from" no longer matches
    the word at "i" is skipped (the transcript changed), and reported."""
    out = [dict(w) for w in words]
    problems = []
    for f in fixes:
        i = f.get("i")
        if not isinstance(i, int) or not 0 <= i < len(out):
            problems.append(f"fix {f}: index out of range")
            continue
        have = clean_text(words[i].get("text", ""))
        if f.get("from") is not None and clean_text(f["from"]) != have:
            problems.append(f"fix #{i}: expected '{f['from']}' but the word is '{have}'; skipped")
            continue
        out[i]["text"] = f.get("to", "")
        out[i]["corrected_from"] = have
    return [w for w in out if w.get("text", "").strip()], problems


def silences_path(transcript: Path) -> Path:
    t = Path(transcript)
    return t.with_name(f"{t.stem}.silences.json")


def repair_timings(words: list[dict], holes: list[list[float]]) -> list[dict]:
    """Push word edges out of measured pauses. whisper often stretches a word across the pause
    before/after it, which would make cuts clip speech and captions run early."""
    out = []
    for w in words:
        s, e = w["start"], w["end"]
        for hs, he in holes:
            if e <= hs or s >= he:
                continue
            if s < hs and e > he:          # word spans the whole pause: keep its larger side
                if hs - s >= e - he:
                    e = hs
                else:
                    s = he
            elif s >= hs and e <= he:      # word inside a pause: it belongs right after it
                d = min(e - s, 0.4)
                s, e = he, he + d
            elif s < hs:
                e = hs
            else:
                s = he
        out.append({**w, "start": round(s, 3), "end": round(max(e, s + 0.05), 3)})
    return out


def load_words(transcript: Path) -> list[dict]:
    words = load_raw_words(transcript)
    if not words:
        return words
    sp = silences_path(transcript)
    if sp.exists():
        words = repair_timings(words, json.loads(sp.read_text()))
    cp = corrections_path(transcript)
    if cp.exists():
        words, _ = apply_corrections(words, json.loads(cp.read_text()).get("fixes", []))
    return words


def _bare(text: str) -> str:
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFC", text).lower())


def word_fixes(fixes: dict[str, str] | None) -> dict[str, str]:
    """The one-word `text_fixes` (regex -> replacement inside each word)."""
    return {a: b for a, b in (fixes or {}).items() if not re.search(r"\s", a.strip())}


def join_phrases(words: list[dict], fixes: dict[str, str] | None) -> list[dict]:
    """Multi-word `text_fixes` ("câu lạc bộ": "CLB", "pích cơ bôn": "pickleball"): consecutive words of one source
    that read as the phrase (case and punctuation ignored) become one word spanning them, keeping the last word's
    trailing punctuation. Applied before the one-word fixes."""
    phrases = sorted(((k.split(), v) for k, v in (fixes or {}).items() if re.search(r"\s", k.strip())),
                     key=lambda kv: -len(kv[0]))
    if not phrases:
        return words
    phrases = [([_bare(t) for t in k], v) for k, v in phrases]
    out, i = [], 0
    while i < len(words):
        for keys, value in phrases:
            span = words[i:i + len(keys)]
            if (len(span) == len(keys) and [_bare(w["text"]) for w in span] == keys
                    and len({w.get("src") for w in span}) == 1):
                tail = re.search(r"[^\w]*$", span[-1]["text"]).group(0)
                out.append({**span[0], "text": value + tail, "end": span[-1]["end"]})
                i += len(keys)
                break
        else:
            out.append(words[i])
            i += 1
    return out


def output_words(video_track: list[dict], transcripts: dict[str, list[dict]], speed: float, fps: int,
                 fixes: dict[str, str] | None = None, keep_fillers: bool = False) -> list[dict]:
    out: list[dict] = []
    prev = None
    for s in segments(video_track, speed, fps):
        if s.get("mute") or s.get("hold"):   # its sound is gone (voice-over, freeze frame): so are its words
            prev = None
            continue
        joined = prev is not None and prev["src"] == s["src"] and abs(prev["out"] - s["in"]) < 1e-3
        prev = s
        for w in transcripts.get(s["src"], []):
            if w["end"] <= s["in"] or w["start"] >= s["out"]:
                continue
            if joined and w["start"] < s["in"] and out and out[-1].get("_src_start") == w["start"]:
                # the same word continues across a cut between back-to-back ranges: extend it instead of repeating it
                out[-1]["end"] = round((min(s["out"], w["end"]) - s["in"]) / s["speed"] + s["out_start"], 3)
                continue
            inside = min(s["out"], w["end"]) - max(s["in"], w["start"])
            if inside < 0.5 * (w["end"] - w["start"]):
                continue   # a word cut at the edge of a range belongs to the range that holds most of it
            text = clean_text(w.get("text", ""))
            if not text or (not keep_fillers and is_filler(text)):
                continue
            ws = (max(s["in"], w["start"]) - s["in"]) / s["speed"] + s["out_start"]
            we = (min(s["out"], w["end"]) - s["in"]) / s["speed"] + s["out_start"]
            we = min(we, s["out_start"] + s["out_dur"])
            if we <= ws:
                we = ws + 0.05
            out.append({"id": f"w{len(out)}", "text": text, "start": round(ws, 3), "end": round(we, 3), "src": s["src"],
                        "_src_start": w["start"]})
    out = join_phrases(out, fixes)
    one = word_fixes(fixes)
    for i, w in enumerate(out):
        w.pop("_src_start", None)
        for a, b in one.items():
            w["text"] = re.sub(a, b, w["text"])
        w["id"] = f"w{i}"
    return [w for w in out if w["text"].strip()]


def voice_words(audio_track: list[dict], transcripts: dict[str, list[dict]], duration: float,
                fixes: dict[str, str] | None = None) -> list[dict]:
    """Words of the voice-over clips (tracks.audio kind "voice" with a transcript), at output time."""
    out = []
    for a in audio_track:
        if a.get("kind") != "voice" or not a.get("transcript"):
            continue
        at = float(a.get("at", 0))
        for w in transcripts.get(a["transcript"], []):
            text = clean_text(w.get("text", ""))
            s, e = w["start"] + at, w["end"] + at
            if not text or s >= duration:
                continue
            out.append({"text": text, "start": round(s, 3), "end": round(min(e, duration), 3), "src": a["asset"]})
    out = join_phrases(out, fixes)
    one = word_fixes(fixes)
    for w in out:
        for x, y in one.items():
            w["text"] = re.sub(x, y, w["text"])
    return [w for w in out if w["text"].strip()]


def subtract(ranges: list[list[float]], holes: list[tuple[float, float]], pad: float = 0.12,
             min_len: float = 0.25) -> list[list[float]]:
    """Remove silent intervals (from ffmpeg silencedetect) from keep-ranges, leaving `pad` of air
    on each side. Used when word timings are unreliable around pauses (whisper fills gaps)."""
    out = []
    for a, b in ranges:
        cur = a
        for s, e in sorted(holes):
            s2, e2 = s + pad, e - pad
            if e2 - s2 <= 0 or e2 <= cur or s2 >= b:
                continue
            if s2 - cur >= min_len:
                out.append([round(cur, 3), round(s2, 3)])
            cur = max(cur, e2)
        if b - cur >= min_len:
            out.append([round(cur, 3), round(b, 3)])
    return out


def speech_ranges(words: list[dict], src_dur: float, gap: float = 0.45, pad_in: float = 0.12, pad_out: float = 0.20,
                  drop_fillers: bool = True) -> list[list[float]]:
    """speech strategy: keep runs of words, split where the silence between words exceeds `gap`.
    Filler words are treated as silence, so 'ờ' between two sentences becomes a cut."""
    ws = [w for w in words if not (drop_fillers and is_filler(clean_text(w.get("text", ""))))]
    if not ws:
        return []
    runs, cur = [], [ws[0]]
    for a, b in zip(ws, ws[1:]):
        if b["start"] - a["end"] > gap:
            runs.append(cur)
            cur = []
        cur.append(b)
    runs.append(cur)
    ranges: list[list[float]] = []
    for r in runs:
        s, e = max(0.0, r[0]["start"] - pad_in), min(src_dur, r[-1]["end"] + pad_out)
        if ranges and s <= ranges[-1][1]:
            ranges[-1][1] = e
        else:
            ranges.append([round(s, 3), round(e, 3)])
    return ranges
