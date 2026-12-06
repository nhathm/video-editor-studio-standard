"""denoise socket (ADR 062): DPDFNet port, mode -> attenuation, model fetching, fallback chain, ingest auto-enable,
the cut reading the denoised sound, and the transcript retry on the denoised sound."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from nve import engines as E
from nve import resources, stages
from nve.engines import Ctx, contracts as C, denoise as D
from nve.paths import INSTALL_ROOT

FF = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
WIN = 960


class _Node:
    def __init__(self, name, shape=None):
        self.name, self.shape = name, shape


class FakeSession:
    """Stands in for an onnxruntime session of a 48 kHz DPDFNet model: `fn` maps the noisy frame to the
    'enhanced' one (zeros = removes everything, identity = keeps everything)."""

    def __init__(self, fn):
        self.fn = fn

    def get_inputs(self):
        return [_Node("spec", [1, 1, WIN // 2 + 1, 2]), _Node("state", [4])]

    def get_outputs(self):
        return [_Node("spec_e"), _Node("state_out")]

    def get_modelmeta(self):
        class M:
            custom_metadata_map = {"state_size": "4", "erb_norm_state_size": "1", "spec_norm_state_size": "1",
                                   "erb_norm_init": "0.5", "spec_norm_init": "0.25"}
        return M()

    def run(self, outs, feed):
        assert feed["state"].shape == (4,)
        return [self.fn(feed["spec"]), feed["state"]]


def _voice(n, seed=1):
    t = np.arange(n) / D.SR
    rng = np.random.default_rng(seed)
    return (0.2 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
            + 0.02 * rng.standard_normal(n)).astype(np.float32)


def _rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2)) + 1e-12)


# ── contract and modes ──

def test_contract_and_mode_mapping():
    assert C.CONTRACTS["denoise"] == (C.DenoiseJob, C.DenoiseResult)
    job = {"src": "a.mov", "out": "a.wav", "work": "w", "mode": "reduce"}
    C.check("denoise", "job", job)
    with pytest.raises(C.ContractError, match="'mode'"):
        C.check("denoise", "job", {**job, "mode": "off"})   # "off" never reaches the socket
    assert D.ATTN_DB == {"reduce": 18.0, "remove": None}
    assert json.loads((INSTALL_ROOT / "engines.json").read_text())["chains"]["denoise"] == ["dpdfnet8", "dpdfnet2", "rnnoise"]
    reg = E._registry()
    assert {"denoise.dpdfnet8", "denoise.dpdfnet2", "denoise.rnnoise"} <= set(reg)
    assert all(reg[f"denoise.{e}"].feature is None for e in ("dpdfnet8", "dpdfnet2", "rnnoise"))   # every edition


def test_reduce_keeps_the_background_18_db_down_and_remove_takes_it_out():
    """A model that removes everything: "reduce" leaves the input 18 dB down (the attenuation limit), "remove"
    leaves nothing."""
    x = _voice(D.SR * 2)
    zero = FakeSession(np.zeros_like)
    mid = slice(D.SR // 2, D.SR * 3 // 2)
    reduced = D.dpdfnet_enhance(x, zero, D.ATTN_DB["reduce"])
    assert abs((_rms_db(reduced[mid]) - _rms_db(x[mid])) - (-18.0)) < 0.3
    assert np.max(np.abs(D.dpdfnet_enhance(x, zero, D.ATTN_DB["remove"]))) < 1e-6
    assert len(reduced) == len(x)


def test_the_port_reconstructs_the_input_two_windows_early():
    """An identity model gives the input back, advanced by two windows like the dpdfnet package (its output is
    aligned for the real model's latency). The real model was checked against dpdfnet 0.6.0: max diff 3e-5."""
    x = _voice(D.SR)
    y = D.dpdfnet_enhance(x, FakeSession(lambda s: s), None)
    assert np.max(np.abs(y[:len(x) - 3 * WIN] - x[2 * WIN:len(x) - WIN])) < 1e-4
    assert D.vorbis_window(WIN)[0] > 0 and abs(D.vorbis_window(WIN)[:WIN // 2] ** 2 + D.vorbis_window(WIN)[WIN // 2:] ** 2 - 1).max() < 1e-5


def test_align_finds_the_engine_latency():
    x = _voice(D.SR)
    late = np.concatenate([np.zeros(480, np.float32), x])[:len(x)]
    assert np.allclose(D.align(late, x)[:-480], x[:-480], atol=1e-6)


def test_rnnoise_reduce_mixes_the_original_back(monkeypatch, tmp_path):
    x = _voice(D.SR)
    monkeypatch.setattr(D, "_rnnoise_lib", lambda: None)
    monkeypatch.setattr(D, "rnnoise_enhance", lambda a, lib: np.zeros_like(a))
    monkeypatch.setattr(D, "read_audio", lambda src: x)
    got = {}
    monkeypatch.setattr(D, "write_audio", lambda y, out: got.setdefault(out.name, y))
    for mode in ("reduce", "remove"):
        D.RNNoise().run({"src": "a", "out": str(tmp_path / f"{mode}.wav"), "work": "w", "mode": mode}, Ctx(env={}, workspace=None))
    assert abs(_rms_db(got["reduce.wav"]) - _rms_db(x) + 18) < 0.1 and not got["remove.wav"].any()


@FF
def test_written_audio_is_dithered_16_bit(tmp_path):
    """Exact digital silence hangs ffmpeg's native AAC encoder: the denoised file never has it."""
    out = tmp_path / "a.wav"
    D.write_audio(np.zeros(D.SR, np.float32), out)
    x = D.read_audio(out)
    assert len(x) == D.SR and 0 < np.max(np.abs(x)) < 1e-3
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out), "-c:a", "aac", str(tmp_path / "a.m4a")], timeout=60)
    assert r.returncode == 0


# ── model fetching ──

def _fake_model(monkeypatch, tmp_path, data=b"onnx-bytes"):
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NVE_DPDFNET_DIR", raising=False)
    monkeypatch.setattr(resources, "_FAILED", {})
    monkeypatch.setitem(D.MODELS, "dpdfnet8", ("dpdfnet8-48khz-hr", "m.onnx", digest))
    monkeypatch.setattr(D, "retry_once", lambda fn, what, **kw: fn())
    return digest


def _mirror(monkeypatch, tmp_path, data=b"onnx-bytes"):
    repo = tmp_path / "repo"
    (repo / "dpdfnet8-48khz-hr" / "v1").mkdir(parents=True)
    (repo / "dpdfnet8-48khz-hr" / "v1" / "m.onnx").write_bytes(data)
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    g("init", "-q"); g("add", "-A"); g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "m")
    rj = tmp_path / "resources.json"
    rj.write_text(json.dumps({"dpdfnet8-48khz-hr": {"version": "v1", "repo": f"file://{repo}", "path": "dpdfnet8-48khz-hr/v1",
                                                     "files": {"m.onnx": hashlib.sha256(data).hexdigest()}}}))
    monkeypatch.setattr(resources, "CATALOG", rj)


def test_model_comes_from_hugging_face_first_with_a_checksum(monkeypatch, tmp_path):
    _fake_model(monkeypatch, tmp_path)
    _mirror(monkeypatch, tmp_path)
    urls = []

    class Resp:
        def __init__(self, data):
            self.data = [data, b""]

        def read(self, n):
            return self.data.pop(0)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(D.urllib.request, "urlopen", lambda url, timeout: (urls.append(url), Resp(b"onnx-bytes"))[1])
    p = D.model_path("dpdfnet8", Ctx(env={"network": {}}, workspace=None))
    assert p.read_bytes() == b"onnx-bytes" and D.HF_REVISION in urls[0] and urls[0].endswith("/onnx/m.onnx")
    assert resources.is_cached("dpdfnet8-48khz-hr")
    assert D.model_path("dpdfnet8", Ctx(env={"network": {}}, workspace=None)) == p and len(urls) == 1   # cached


def test_wrong_bytes_from_hugging_face_fall_back_to_the_git_mirror(monkeypatch, tmp_path):
    _fake_model(monkeypatch, tmp_path)
    _mirror(monkeypatch, tmp_path)

    class Bad:
        def read(self, n, _d=[b"tampered", b""]):
            return _d.pop(0) if _d else b""

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(D.urllib.request, "urlopen", lambda url, timeout: Bad())
    p = D.model_path("dpdfnet8", Ctx(env={"network": {}}, workspace=None))
    assert p.read_bytes() == b"onnx-bytes"


def test_claude_ai_free_gets_the_model_from_the_git_mirror(monkeypatch, tmp_path):
    _fake_model(monkeypatch, tmp_path)
    _mirror(monkeypatch, tmp_path)
    monkeypatch.setattr(D.urllib.request, "urlopen", lambda *a, **k: pytest.fail("Hugging Face is blocked"))
    ctx = Ctx(env={"network": {"huggingface.co": False, "github.com": True}}, workspace=None)
    assert D.DPDFNet8().available(ctx)[0]
    assert D.model_path("dpdfnet8", ctx).read_bytes() == b"onnx-bytes"


def test_no_model_source_makes_dpdfnet_unavailable(monkeypatch, tmp_path):
    _fake_model(monkeypatch, tmp_path)
    rj = tmp_path / "empty.json"
    rj.write_text("{}")
    monkeypatch.setattr(resources, "CATALOG", rj)
    ok, why = D.DPDFNet8().available(Ctx(env={"network": {"huggingface.co": False}}, workspace=None))
    assert not ok and why.code == "no_network"
    monkeypatch.setenv("NVE_NO_PIP", "1")
    monkeypatch.setattr(D.resources, "is_cached", lambda rid: True)
    import importlib.util
    if importlib.util.find_spec("onnxruntime") is None:
        ok, why = D.DPDFNet8().available(Ctx(env={}, workspace=None))
        assert not ok and why.code == "missing_tool"


# ── fallback chain ──

def test_chain_falls_back_dpdfnet8_dpdfnet2_rnnoise(monkeypatch, tmp_path):
    calls = []

    def fail(self, job, ctx):
        calls.append(self.id)
        raise E.EngineError("no_network", "model download blocked")

    def ok(self, job, ctx):
        calls.append(self.id)
        return {"out": job["out"]}
    monkeypatch.setattr(D.DPDFNet, "available", lambda self, ctx: (True, ""))
    monkeypatch.setattr(D.RNNoise, "available", lambda self, ctx: (True, ""))
    monkeypatch.setattr(D.DPDFNet, "run", fail)
    monkeypatch.setattr(D.RNNoise, "run", ok)
    ctx = Ctx(env={}, workspace=None)
    res = E.run_capability("denoise", {"src": "a", "out": "b.wav", "work": "w", "mode": "reduce"}, ctx)
    assert res["engine"] == "rnnoise" and calls == ["dpdfnet8", "dpdfnet2", "rnnoise"]
    assert "dpdfnet8 [no_network]" in ctx.notes[0]


# ── ingest, plan, cut ──

def _clip(path: Path, audio: str, d: float = 4):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=gray:s=64x112:r=30:d={d}",
                    "-f", "lavfi", "-i", audio, "-t", str(d), "-c:v", "libx264", "-c:a", "aac", "-shortest", str(path)],
                   check=True)


def _speech_like(noise: float) -> str:
    """Bursts of tone (words) with pauses, plus pink noise at `noise` amplitude (0 = quiet room)."""
    words = "sine=f=220:d=4,volume='0.5*gt(sin(2*PI*1.3*t),0)':eval=frame"
    if not noise:
        return words
    return f"{words}[w];anoisesrc=c=pink:a={noise}:d=4[n];[w][n]amix=inputs=2:normalize=0"


@FF
def test_measure_noise_tells_a_noisy_clip_from_a_quiet_one(tmp_path):
    noisy, quiet = tmp_path / "noisy.mp4", tmp_path / "quiet.mp4"
    _clip(noisy, _speech_like(0.15))
    _clip(quiet, _speech_like(0))
    n, q = D.measure_noise(noisy), D.measure_noise(quiet)
    assert n["noisy"] and n["snr_db"] < D.NOISY_SNR_DB
    assert not q["noisy"]


def _project(tmp_path, audio):
    from nve.project import Project
    d = tmp_path / "p"
    _clip(d / "source" / "a.mp4", audio)
    (d / "project.json").write_text(json.dumps({"name": "p", "sources": [{"id": "a", "path": "source/a.mp4"}]}))
    return Project(d)


@FF
def test_ingest_turns_denoise_on_for_a_noisy_clip_and_the_storyboard_says_so(tmp_path, monkeypatch):
    from nve import storyboard as SB
    prj = _project(tmp_path, _speech_like(0.15))
    monkeypatch.setattr(stages, "refresh", lambda prj, ctx: {})
    out = stages.ingest(prj, Ctx(env={}, workspace=None), transcribe="no")
    assert out["denoise_sources"] == ["a"] and "do not ask" in out["hint_denoise"]
    assert out["sources"][0]["noise"]["noisy"]
    sb = stages.plan_draft(prj, Ctx(env={}, workspace=None))
    assert sb["sources"][0]["denoise"] == "reduce"
    assert SB.validate(sb) == []
    md = SB.to_markdown(prj.path, sb)
    assert "background noise on a: **clear voice, background ~18 dB quieter**" in md
    assert SB.validate({**sb, "sources": [{**sb["sources"][0], "denoise": "loud"}]})


@FF
def test_a_quiet_clip_keeps_its_sound(tmp_path, monkeypatch):
    prj = _project(tmp_path, _speech_like(0))
    monkeypatch.setattr(stages, "refresh", lambda prj, ctx: {})
    out = stages.ingest(prj, Ctx(env={}, workspace=None), transcribe="no")
    assert "denoise_sources" not in out
    assert "denoise" not in stages.plan_draft(prj, Ctx(env={}, workspace=None))["sources"][0]


@FF
def test_cut_reads_the_denoised_sound_once_and_off_keeps_the_original(tmp_path, monkeypatch):
    prj = _project(tmp_path, _speech_like(0.15))
    calls = []
    real = stages.run_capability

    def fake(cap, job, ctx, only=None):
        if cap != "denoise":
            return real(cap, job, ctx, only)
        calls.append(job["mode"])
        D.write_audio(np.zeros(D.SR * 4, np.float32), Path(job["out"]))
        return {"out": job["out"], "engine": "dpdfnet8", "seconds": 0.1}
    monkeypatch.setattr(stages, "run_capability", fake)
    sb = {"sources": [{"id": "a", "path": "source/a.mp4", "kind": "video", "denoise": "reduce"}]}
    segs = [{"src": "a", "kind": "video", "has_audio": True}, {"src": "a", "kind": "video", "has_audio": True}]
    ctx = Ctx(env={}, workspace=None)
    used = stages._denoise_segments(prj, ctx, sb, segs)
    assert used == {"a": {"mode": "reduce", "engine": "dpdfnet8"}} and calls == ["reduce"]
    assert segs[0]["audio_path"] == segs[1]["audio_path"] == str(prj.p("analysis", "denoise", "a.reduce.wav"))
    segs2 = [{"src": "a", "kind": "video", "has_audio": True}]
    stages._denoise_segments(prj, ctx, sb, segs2)
    assert calls == ["reduce"]                      # cached
    sb["sources"][0]["denoise"] = "remove"
    stages._denoise_segments(prj, ctx, sb, [{"src": "a", "kind": "video", "has_audio": True}])
    assert calls == ["reduce", "remove"]
    sb["sources"][0]["denoise"] = "off"
    segs3 = [{"src": "a", "kind": "video", "has_audio": True}]
    assert stages._denoise_segments(prj, ctx, sb, segs3) == {} and "audio_path" not in segs3[0]


@FF
def test_when_no_engine_can_denoise_the_clip_keeps_its_sound(tmp_path, monkeypatch):
    prj = _project(tmp_path, _speech_like(0.15))

    def none(cap, job, ctx, only=None):
        raise E.NoEngine("denoise", [{"engine": "dpdfnet8", "code": "no_network", "detail": "blocked", "hint": "x"}])
    monkeypatch.setattr(stages, "run_capability", none)
    ctx = Ctx(env={}, workspace=None)
    segs = [{"src": "a", "kind": "video", "has_audio": True}]
    sb = {"sources": [{"id": "a", "path": "source/a.mp4", "kind": "video", "denoise": "reduce"}]}
    assert stages._denoise_segments(prj, ctx, sb, segs) == {} and "audio_path" not in segs[0]
    assert "kept the original" in ctx.notes[0]


@FF
def test_ffmpeg_cut_takes_the_sound_from_audio_path(tmp_path):
    """The picture comes from the clip, the sound from the denoised file: a silent denoised file gives a silent cut."""
    from nve.engines.cut_ffmpeg import FfmpegCut
    src = tmp_path / "a.mp4"
    _clip(src, "sine=f=440:d=4")
    quiet = tmp_path / "a.reduce.wav"
    D.write_audio(np.zeros(D.SR * 4, np.float32), quiet)
    seg = {"src": "a", "in": 1.0, "out": 3.0, "out_dur": 2.0, "frames": 60, "speed": 1.0, "kind": "video",
           "path": str(src), "has_audio": True, "audio_path": str(quiet)}
    ctx = Ctx(env={"tools": {"ffmpeg": "x"}, "opencv": False}, workspace=None)
    out = tmp_path / "cut.mp4"
    FfmpegCut().run({"segments": [seg], "width": 64, "height": 112, "fps": 30, "work": str(tmp_path / "w"),
                     "out": str(out), "no_loudnorm": True}, ctx)
    r = subprocess.run(["ffmpeg", "-nostats", "-i", str(out), "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True)
    assert float(r.stderr.split("max_volume:")[1].split()[0]) < -60


@FF
def test_an_empty_transcript_is_retried_once_on_the_denoised_sound(tmp_path, monkeypatch):
    prj = _project(tmp_path, _speech_like(0.15))
    calls = []

    def fake(cap, job, ctx, only=None):
        calls.append((cap, Path(job["src"]).name))
        out = Path(job["out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        if cap == "denoise":
            D.write_audio(np.zeros(D.SR, np.float32), out)
            return {"out": str(out), "engine": "dpdfnet8"}
        heard = job["src"].endswith(".wav")       # nothing on the original, words on the denoised sound
        words = [{"type": "word", "text": "xin", "start": 0.5, "end": 0.8},
                 {"type": "word", "text": "chào", "start": 0.9, "end": 1.2}] if heard else []
        out.write_text(json.dumps({"engine": "faster-whisper", "language_code": "vi", "words": words}))
        return {"out": str(out), "words": len(words), "engine": "faster-whisper"}
    monkeypatch.setattr(stages, "run_capability", fake)
    ctx = Ctx(env={}, workspace=None)
    out = stages.ingest(prj, ctx, language="vi")
    src = out["sources"][0]
    assert calls == [("transcribe", "a.mp4"), ("denoise", "a.mp4"), ("transcribe", "a.reduce.wav")]
    assert src["words"] == 2 and src["transcript_audio"] == "denoised" and "transcript_missing" not in out
    data = json.loads(prj.p("analysis", "transcripts", "a.json").read_text())
    assert data["audio"] == "denoised" and data["denoise_engine"] == "dpdfnet8"
    calls.clear()
    stages.ingest(prj, ctx, language="vi")
    assert calls == []                              # transcript kept, nothing retried
