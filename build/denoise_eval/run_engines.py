"""Run denoise candidates on 48 kHz mono wavs. Two modes per engine:
  reduce = background down ~18 dB (native attenuation limit, else wet + dry at -18 dB)
  remove = full suppression
Usage: THREADS=1 python run_engines.py OUTDIR engine[,engine] in1.wav in2.wav ...
Writes OUTDIR/<clip>/<engine>_<mode>.wav and appends timings to OUTDIR/timings.jsonl.
"""
import ctypes, json, os, subprocess, sys, time
from pathlib import Path
import numpy as np
import soundfile as sf

THREADS = int(os.environ.get("THREADS", "0"))
LIMIT_DB = 18.0
DRY = 10 ** (-LIMIT_DB / 20)
SR = 48000
HERE = Path(__file__).parent

if THREADS:
    import onnxruntime as ort
    _IS = ort.InferenceSession
    def _patched(path, sess_options=None, *a, **k):
        so = sess_options or ort.SessionOptions()
        so.intra_op_num_threads = THREADS
        so.inter_op_num_threads = 1
        return _IS(path, so, *a, **k)
    ort.InferenceSession = _patched


def align(wet: np.ndarray, dry: np.ndarray, max_lag: int = 4800) -> np.ndarray:
    """Shift wet so it lines up with dry (engines add latency); same length as dry."""
    n = min(len(dry), SR * 10)
    a, b = dry[:n], wet[:n + max_lag] if len(wet) >= n + max_lag else np.pad(wet, (0, n + max_lag - len(wet)))[:n + max_lag]
    best, lag = -1e9, 0
    # coarse search on envelope-free correlation via FFT
    f = np.fft.rfft(np.pad(a, (0, max_lag)) , 2 * (n + max_lag))
    g = np.fft.rfft(b, 2 * (n + max_lag))
    cc = np.fft.irfft(np.conj(f) * g)[:max_lag + 1]
    lag = int(np.argmax(cc))
    out = wet[lag:]
    return np.pad(out, (0, max(0, len(dry) - len(out))))[:len(dry)].astype(np.float32)


def ffmpeg_filter(x: np.ndarray, af: str) -> np.ndarray:
    p = subprocess.run(["ffmpeg", "-v", "error", "-threads", "1", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                        "-af", af, "-f", "f32le", "-"], input=x.astype(np.float32).tobytes(), capture_output=True, check=True)
    return np.frombuffer(p.stdout, dtype=np.float32)


def e_afftdn(x, mode):
    # Stationary-noise filter: seed the noise floor from the quietest 10 % of 50 ms frames, then track it.
    n = 2400; k = len(x) // n
    db = 20 * np.log10(np.sqrt(np.mean(x[:k * n].reshape(k, n) ** 2, axis=1)) + 1e-9)
    nf = float(np.clip(np.percentile(db, 10), -80, -20))
    nr = 18 if mode == "reduce" else 40
    return ffmpeg_filter(x, f"afftdn=nr={nr}:nf={nf:.1f}:tn=1"), True


def e_arnndn(x, mode):
    m = HERE / "dl/rnnoise-models/conjoined-burgers-2018-08-28/cb.rnnn"
    return ffmpeg_filter(x, f"arnndn=m='{m}'"), False


def e_rnnoise(x, mode):
    import pyrnnoise
    lib = ctypes.CDLL(str(Path(pyrnnoise.__file__).parent / "librnnoise.dylib"))
    lib.rnnoise_create.restype = ctypes.c_void_p
    lib.rnnoise_create.argtypes = [ctypes.c_void_p]
    lib.rnnoise_process_frame.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float)]
    lib.rnnoise_destroy.argtypes = [ctypes.c_void_p]
    st = lib.rnnoise_create(None)
    s = (x * 32768).astype(np.float32)
    n = len(s) // 480 * 480 + 480
    s = np.pad(s, (0, n - len(s)))
    out = np.zeros_like(s)
    P = ctypes.POINTER(ctypes.c_float)
    for i in range(0, n, 480):
        fi = np.ascontiguousarray(s[i:i + 480]); fo = np.zeros(480, np.float32)
        lib.rnnoise_process_frame(st, fo.ctypes.data_as(P), fi.ctypes.data_as(P))
        out[i:i + 480] = fo
    lib.rnnoise_destroy(st)
    return out / 32768, False


def e_dfn3(x, mode):
    from deepfilternet_rs import DeepFilterNetRealtime
    d = DeepFilterNetRealtime(atten_lim=LIMIT_DB if mode == "reduce" else 100.0, compensate_delay=True, log_level="error")
    y = np.concatenate([d.process_chunk(x.astype(np.float32)), d.finalize()])
    return y, True


def _dpdf(model):
    def run(x, mode):
        from dpdfnet import api
        return api.enhance(x, SR, model=model, attn_limit_db=LIMIT_DB if mode == "reduce" else None), True
    return run


def e_gtcrn(x, mode):
    import sherpa_onnx, scipy.signal as ss
    cfg = sherpa_onnx.OfflineSpeechDenoiserConfig(
        model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
            gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(model=str(HERE / "dl/gtcrn_simple.onnx")),
            num_threads=THREADS or 4))
    den = sherpa_onnx.OfflineSpeechDenoiser(cfg)
    x16 = ss.resample_poly(x, 1, 3).astype(np.float32)
    y = den.run(x16, 16000)
    return ss.resample_poly(np.asarray(y.samples, np.float32), 3, 1).astype(np.float32), False


ENGINES = {"afftdn": e_afftdn, "arnndn": e_arnndn, "rnnoise": e_rnnoise, "dfn3": e_dfn3,
           "dpdfnet2": _dpdf("dpdfnet2_48khz_hr"), "dpdfnet8": _dpdf("dpdfnet8_48khz_hr"), "gtcrn": e_gtcrn}


WARM = {}


def main():
    out = Path(sys.argv[1]); names = sys.argv[2].split(","); files = sys.argv[3:]
    for f in files:
        x, sr = sf.read(f, dtype="float32")
        assert sr == SR and x.ndim == 1, f
        clip = Path(f).stem
        (out / clip).mkdir(parents=True, exist_ok=True)
        for name in names:
            if name not in WARM:
                t = time.perf_counter(); ENGINES[name](x[:SR], "remove"); WARM[name] = round(time.perf_counter() - t, 2)
                with open(out / "timings.jsonl", "a") as fh:
                    fh.write(json.dumps({"engine": name, "load_secs": WARM[name], "threads": THREADS or "all"}) + "\n")
            for mode in ("reduce", "remove"):
                t = time.perf_counter()
                y, native = ENGINES[name](x, mode)
                secs = time.perf_counter() - t
                y = align(np.asarray(y, np.float32), x)
                if mode == "reduce" and not native:
                    y = y + DRY * x
                peak = np.max(np.abs(y)) or 1
                if peak > 0.99:
                    y = y * (0.99 / peak)
                sf.write(out / clip / f"{name}_{mode}.wav", y, SR, subtype="PCM_16")
                rec = {"clip": clip, "engine": name, "mode": mode, "secs": round(secs, 3),
                       "dur": round(len(x) / SR, 2), "rtf": round(secs / (len(x) / SR), 4), "threads": THREADS or "all"}
                with open(out / "timings.jsonl", "a") as fh:
                    fh.write(json.dumps(rec) + "\n")
                print(rec, flush=True)


if __name__ == "__main__":
    main()
