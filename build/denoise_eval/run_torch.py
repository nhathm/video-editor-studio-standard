"""Torch-based candidates (HTDemucs vocals stem, ClearerVoice MossFormer2_SE_48K) through run_engines.main.
Usage: TTHREADS=1 python run_torch.py OUTDIR htdemucs,mossformer2 in.wav ...
"""
import os, sys
import numpy as np
os.environ["THREADS"] = "0"
import torch
T = int(os.environ.get("TTHREADS", "0"))
if T:
    torch.set_num_threads(T)
    torch.backends.mps.is_available = lambda: False  # CPU timing
import run_engines as R

_cache = {}


def e_htdemucs(x, mode):
    from demucs.pretrained import get_model
    from demucs.apply import apply_model
    import torchaudio.functional as F
    if "demucs" not in _cache:
        m = get_model("htdemucs"); m.eval(); _cache["demucs"] = m
    m = _cache["demucs"]
    w = torch.from_numpy(x)[None]
    w = F.resample(w, R.SR, m.samplerate)
    w = w.expand(2, -1)[None]
    with torch.no_grad():
        src = apply_model(m, w, device="cpu", split=True, overlap=0.25, progress=False)[0]
    voc = src[m.sources.index("vocals")].mean(0)
    voc = F.resample(voc[None], m.samplerate, R.SR)[0]
    return voc.numpy().astype(np.float32), False


def e_mossformer2(x, mode):
    import soundfile as sf, tempfile
    from clearvoice import ClearVoice
    if "cv" not in _cache:
        _cache["cv"] = ClearVoice(task="speech_enhancement", model_names=["MossFormer2_SE_48K"])
    d = tempfile.mkdtemp()
    sf.write(f"{d}/in.wav", x, R.SR)
    y = _cache["cv"](input_path=f"{d}/in.wav", online_write=False)
    y = np.asarray(y, np.float32).reshape(-1)
    return y, False


R.ENGINES.update({"htdemucs": e_htdemucs, "mossformer2": e_mossformer2})
R.THREADS = T
R.main()
