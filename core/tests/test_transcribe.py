"""Whisper transcripts on hard audio (docs/notes/transcribe-vi-eval.md): made-up sentences are dropped, quiet
audio is raised before whisper hears it, and an empty transcript reads as "no transcript", not "no speech"."""
import json
import shutil
import subprocess

import pytest

from nve.engines import transcribe as T


def _words(s: str) -> list[dict]:
    return [{"text": t, "start": float(i), "end": i + 0.5} for i, t in enumerate(s.split())]


def _text(ws: list[dict]) -> str:
    return " ".join(w["text"] for w in ws)


@pytest.mark.parametrize("made_up", [
    # faster-whisper small / large-v3-turbo on a pickleball court and a meeting room with no one talking
    "Hãy subscribe cho kênh Ghiền Mì Gõ Để không bỏ lỡ những video hấp dẫn",
    "Hãy subscribe cho kênh La La School Để không bỏ lỡ những video hấp dẫn "
    "Hãy subscribe cho kênh La La School Để không bỏ lỡ những video hấp dẫn",
    "Các bạn hãy đăng kí cho kênh lalaschool Để không bỏ lỡ những video hấp dẫn",
    "Subtitles by the Amara.org community",
])
def test_known_whisper_hallucinations_are_dropped(made_up):
    kept, dropped = T.drop_hallucinations(_words(made_up))
    assert kept == [] and len(dropped) == len(made_up.split())


def test_real_speech_around_a_hallucination_is_kept():
    kept, dropped = T.drop_hallucinations(_words(
        "Xin chào các bạn, hôm nay mình review. Hãy subscribe cho kênh Ghiền Mì Gõ Để không bỏ lỡ những video hấp dẫn"))
    assert _text(kept) == "Xin chào các bạn, hôm nay mình review." and len(dropped) == 15
    # a creator's own call to subscribe is not a whisper outro
    real = "Nhớ đăng ký kênh của mình nhé, cảm ơn các bạn."
    assert _text(T.drop_hallucinations(_words(real))[0]) == real


def test_scribe_shape_records_dropped_words():
    d = T.scribe_shape("faster-whisper", "vi", _words("Ok Ghiền Mì Gõ chào"))
    assert [w["text"] for w in d["words"]] == ["Ok", " ", "chào"] and d["words"][1]["type"] == "spacing"
    assert [w["text"] for w in d["dropped"]] == ["Ghiền", "Mì", "Gõ"]
    assert "dropped" not in T.scribe_shape("whisper", "vi", _words("chào bạn"))


def test_whisper_decoding_uses_vad():
    assert T.DECODE["vad_filter"] is True and T.DECODE["condition_on_previous_text"] is False


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_extract_audio_raises_a_quiet_voice_and_keeps_its_length(tmp_path):
    from nve.stages import loudness
    from nve.util import duration
    src = tmp_path / "quiet.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=300:d=4", "-af", "volume=-40dB", str(src)],
                   check=True)
    out = T.extract_audio(src, tmp_path / "out.wav", normalize=True)
    assert loudness(out) > loudness(src) + 15
    assert abs(duration(out) - duration(src)) < 0.05
    plain = T.extract_audio(src, tmp_path / "plain.wav")
    assert abs(loudness(plain) - loudness(src)) < 1.5


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_ingest_treats_an_empty_transcript_as_missing(tmp_path, monkeypatch):
    """A noisy talking clip whisper heard nothing in: before, ingest said "no speech" (mute question), kept the
    empty transcript (plan then dropped the whole clip) and asked to proof-read it."""
    from nve import stages
    from nve.engines import Ctx
    from nve.project import Project
    (tmp_path / "source").mkdir()
    vid = tmp_path / "source" / "a.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=64x112:d=3", "-f", "lavfi",
                    "-i", "anoisesrc=c=pink:a=0.3:d=3", "-shortest", str(vid)], check=True)
    (tmp_path / "project.json").write_text(json.dumps({"sources": [{"id": "a", "path": "source/a.mp4"}]}))

    def empty_transcript(cap, job, ctx):
        from pathlib import Path
        Path(job["out"]).parent.mkdir(parents=True, exist_ok=True)
        Path(job["out"]).write_text(json.dumps({"engine": "faster-whisper", "language_code": "vi", "words": []}))
        return {"out": job["out"], "words": 0, "engine": "faster-whisper"}
    monkeypatch.setattr(stages, "run_capability", empty_transcript)
    out = stages.ingest(Project(tmp_path), Ctx(env={}, workspace=None), language="vi")
    src = out["sources"][0]
    assert src["transcript_empty"] and "transcript" not in src and not src["needs_review"]
    assert src["speech_ratio"] > 0.3 and "hint_mute_audio" not in out
    assert out["transcript_missing"][0]["source"] == "a" and "elevenlabs" in out["hint_transcript"]
    assert "next" not in out


def _loader(monkeypatch, ram, fail=(), mirror=("whisper-large-v3-turbo", "whisper-small")):
    """Drive FasterWhisper._load_model with fake models and a fake git mirror; returns (model, sources tried)."""
    from nve.engines import Ctx
    monkeypatch.delenv("NVE_WHISPER_MODEL", raising=False)
    monkeypatch.setattr(T, "_ram_gb", lambda: ram)
    monkeypatch.setattr(T.resources, "is_cached", lambda rid: False)
    monkeypatch.setattr(T.resources, "catalog", lambda: {r: {} for r in mirror})
    monkeypatch.setattr(T.resources, "fetch", lambda rid: f"git:{rid}")
    monkeypatch.setattr(T, "retry_once", lambda fn, what, **kw: fn())
    tried = []

    def model(src, **kw):
        tried.append(src)
        if src in fail:
            raise OSError("download cut off")
        return src
    return lambda net=None: (T.FasterWhisper()._load_model(model, Ctx(env={"network": net or {}}, workspace=None)), tried)


def test_faster_whisper_prefers_large_v3_turbo(monkeypatch):
    assert _loader(monkeypatch, ram=16)()[0] == "large-v3-turbo"


def test_claude_ai_free_gets_turbo_from_the_git_mirror(monkeypatch):
    """Hugging Face blocked, github.com reachable, 3.9 GB (the claude.ai sandbox): turbo from nhathm/nve-resources."""
    load = _loader(monkeypatch, ram=3.9)
    assert load({"huggingface.co": False, "github.com": True}) == ("git:whisper-large-v3-turbo", ["git:whisper-large-v3-turbo"])


def test_faster_whisper_falls_back_to_small(monkeypatch):
    # turbo fails on both sources -> small from Hugging Face
    got, tried = _loader(monkeypatch, ram=16, fail=("large-v3-turbo", "git:whisper-large-v3-turbo"))()
    assert got == "small" and tried == ["large-v3-turbo", "git:whisper-large-v3-turbo", "small"]
    assert _loader(monkeypatch, ram=2)() == ("small", ["small"])                         # small machine
    # small machine on claude.ai Free: small from the mirror, turbo never tried
    assert _loader(monkeypatch, ram=2)({"huggingface.co": False}) == ("git:whisper-small", ["git:whisper-small"])


def test_ram_reads_a_container_limit(monkeypatch, tmp_path):
    real = T.Path
    lim = tmp_path / "memory.max"
    lim.write_text(str(3 * 2**30))
    monkeypatch.setattr(T, "Path", lambda p: lim if p == "/sys/fs/cgroup/memory.max" else real(tmp_path / "none"))
    assert abs(T._ram_gb() - 3) < 0.01


def test_elevenlabs_is_offered_only_where_it_can_be_reached():
    """claude.ai Free cannot add domains: a 1.0.13 chat sent such a user to the allowlist for api.elevenlabs.io."""
    from nve import stages
    from nve.engines import Ctx
    desktop = stages._better_transcripts(Ctx(env={"network": None}, workspace=None))
    free = stages._better_transcripts(Ctx(env={"network": {"api.elevenlabs.io": False}}, workspace=None))
    assert "nve connect elevenlabs" in desktop
    assert "nve connect elevenlabs" not in free and "do not suggest" in free and "paste" in free


def test_transcript_audio_keeps_the_clip_clock(tmp_path):
    # audio starting 0.3 s after the picture (phones: 0.027 s): a beep at clip time 1.0 s must be at 1.0 s in the
    # transcript audio, or every word time comes out early against the cut
    import wave
    import numpy as np
    from nve.engines.transcribe import extract_audio
    sr, off = 48000, 0.3
    t = np.arange(4 * sr) / sr + off
    pcm = (0.5 * ((t >= 1.0) & (t < 1.2)) * np.sin(2 * np.pi * 1000 * t) * 32767).astype("<i2")
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr), w.writeframes(pcm.tobytes())
    ff = lambda *a: subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, a)], check=True)  # noqa: E731
    ff("-f", "lavfi", "-i", "color=black:s=160x320:r=30:d=4.5", "-c:v", "libx264", tmp_path / "v.mp4")
    ff("-i", tmp_path / "v.mp4", "-itsoffset", off, "-i", tmp_path / "a.wav", "-map", "0:v", "-map", "1:a",
       "-c:v", "copy", "-c:a", "pcm_s16le", tmp_path / "src.mov")
    for normalize in (False, True):
        out = extract_audio(tmp_path / "src.mov", tmp_path / f"x{normalize}.wav", normalize=normalize)
        with wave.open(str(out)) as w:
            x, r = np.frombuffer(w.readframes(w.getnframes()), "<i2"), w.getframerate()
        assert abs(np.argmax(np.abs(x) > 0.3 * np.abs(x).max()) / r - 1.0) < 0.01
