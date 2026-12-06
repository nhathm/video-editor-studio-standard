# Denoise engine eval (12/2026)

Scripts behind `docs/notes/denoise-eval.md`. Run from a scratch dir holding `wav/` (48 kHz mono clips),
`syn/` (TTS clean refs + mixes, texts in `texts.txt`) and `dl/` (rnnoise-models clone, `gtcrn_simple.onnx`),
with a scratch venv (deepfilternet-rs, dpdfnet, sherpa-onnx, pyrnnoise, soundfile, jiwer; torch venv for demucs/clearvoice).

1. `THREADS=1 python run_engines.py res dfn3,dpdfnet2,... wav/*.wav syn/SYN*.wav`
2. `TTHREADS=1 python run_torch.py res htdemucs,mossformer2 ...`
3. `python metrics.py res > metrics.json`
4. `PYTHONPATH=<repo>/core <repo>/.venv/bin/python tx.py tx_all.json res/*/*.wav` then `python wer.py tx_orig.json tx_all.json > wer.json`
5. `python export_ab.py res ~/Downloads/nve-denoise-ab summary.json`
