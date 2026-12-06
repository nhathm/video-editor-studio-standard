"""Lip sync of the ffmpeg cut on variable-frame-rate footage: picture and sound of every segment start at the
same source instant. Source: a white flash and a 1 kHz beep both starting at t_k = 0.5 + 1.7k."""
import shutil
import subprocess
import wave

import pytest

from nve.engines import Ctx
from nve.engines.cut_ffmpeg import FfmpegCut
from nve.timeline import segments

np = pytest.importorskip("numpy")
pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")

FPS, SR, DUR, N = 30, 48000, 12, 6


def sh(*a):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, a)], check=True, stdin=subprocess.DEVNULL)


def test_vfr_cut_keeps_picture_on_the_sound(tmp_path):
    v, a, src = tmp_path / "v.mp4", tmp_path / "a.wav", tmp_path / "src.mp4"
    # ~20 fps on average with gaps up to several frames, like a phone; the flash's first frame is always kept
    sh("-f", "lavfi", "-i", f"color=black:s=180x320:r=60:d={DUR}",
       "-vf", "drawbox=c=white:t=fill:enable='gte(t,0.5)*lt(mod(t-0.5,1.7),0.2)',"
              "select='eq(n,0)+lt(random(0),0.34)+lt(mod(t-0.5+0.001,1.7),0.01)'",
       "-fps_mode", "vfr", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", v)
    t = np.arange(DUR * SR) / SR
    pcm = (0.5 * ((t >= 0.5) & (np.mod(t - 0.5, 1.7) < 0.2)) * np.sin(2 * np.pi * 1000 * t) * 32767).astype("<i2")
    with wave.open(str(a), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())
    sh("-i", v, "-i", a, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "pcm_s16le", src.with_suffix(".mov"))
    src = src.with_suffix(".mov")

    flashes = [0.5 + 1.7 * k for k in range(1, N + 1)]
    track = [{"in": round(tk - 0.3 - 0.07 * k, 3), "out": round(tk + 0.7, 3)} for k, tk in enumerate(flashes)]
    segs = segments(track, 1.0, FPS)
    for s in segs:
        s.update(kind="video", path=str(src), src="src", has_audio=True)
    out = tmp_path / "cut.mp4"
    FfmpegCut().run({"width": 180, "height": 320, "fps": FPS, "work": str(tmp_path / "work"), "segments": segs,
                     "out": str(out), "look": "none", "no_loudnorm": True}, Ctx(env={"tools": {"ffmpeg": True}}, workspace=None))

    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(out), "-vf", "scale=18:32,format=gray",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    luma = np.frombuffer(raw, np.uint8).reshape(-1, 18 * 32).mean(1)
    snd = np.abs(np.frombuffer(subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(out), "-ac", "1", "-ar",
                                               str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout, np.float32))
    for s, tk in zip(segs, flashes):
        f0 = round(s["out_start"] * FPS)
        pic = next(i for i in range(f0, f0 + s["frames"]) if luma[i] > 128) / FPS
        a0 = int(s["out_start"] * SR) + 2000
        sound = (a0 + int(np.argmax(snd[a0:] > 0.25))) / SR
        assert abs(pic - sound) <= 1 / FPS / 2 + 0.005, f"segment at {s['out_start']}s: picture {pic:.3f}s, sound {sound:.3f}s"
