"""Export loudness-matched listening files (-18 LUFS, AAC 192k) + index.html into the A/B folder.
Usage: python export_ab.py res ~/Downloads/nve-denoise-ab summary.json
"""
import html, json, re, subprocess, sys, tempfile
import numpy as np
import soundfile as sf
from pathlib import Path

res, dst, summ = Path(sys.argv[1]), Path(sys.argv[2]).expanduser(), json.loads(Path(sys.argv[3]).read_text())
dst.mkdir(parents=True, exist_ok=True)
TARGET = -18.0
MODE = {"reduce": "giam-nen", "remove": "bo-nen"}


def lufs(f):
    p = subprocess.run(["ffmpeg", "-nostdin", "-nostats", "-i", str(f), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", p.stderr)
    return float(m[-1]) if m else -30.0


def export(src, out):
    if out.exists() and out.stat().st_size > 1000:
        return
    # Cap the gain by the sample peak (no limiter). ffmpeg's native AAC encoder hangs forever on float32
    # digital silence (clean TTS refs), so feed it 16-bit PCM with -100 dBFS dither.
    x, _ = sf.read(src, dtype="float32")
    peak_db = 20 * np.log10(float(np.max(np.abs(x))) + 1e-9)
    g = 10 ** (min(TARGET - lufs(src), -1.0 - peak_db) / 20)
    y = x * g + np.random.default_rng(0).standard_normal(len(x)).astype(np.float32) * 1e-5
    with tempfile.TemporaryDirectory() as d:
        sf.write(f"{d}/in.wav", y, 48000, subtype="PCM_16")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-i", f"{d}/in.wav", "-c:a", "aac", "-b:a", "192k", str(out)],
                       check=True, timeout=300)


clips = summ["clips"]
rows = []
for clip, info in clips.items():
    cd = dst / clip
    cd.mkdir(exist_ok=True)
    src = Path("wav" if clip.startswith("IMG") else "syn") / f"{clip}.wav"
    items = [("00_original.m4a", "Gốc (original)", src)]
    if not clip.startswith("IMG"):
        items.append(("00_clean-reference.m4a", "Giọng sạch chuẩn (chỉ có ở clip tổng hợp)", Path("syn") / f"ref_{clip}.wav"))
    picks = summ.get("picks")  # optional shortlist: ["dpdfnet8_remove", ...]
    for eng in summ["engines"]:
        for mode in ("reduce", "remove"):
            f = res / clip / f"{eng}_{mode}.wav"
            if f.exists() and (not picks or f"{eng}_{mode}" in picks):
                items.append((f"{eng}_{MODE[mode]}.m4a", f"{summ['labels'][eng]} — {'giảm nền ~18 dB' if mode == 'reduce' else 'bỏ nền'}", f))
    for name, _, f in items:
        export(f, cd / name)
    keep = {name for name, _, _ in items}
    for old in cd.glob("*.m4a"):
        if old.name not in keep:
            old.unlink()  # dropped from the shortlist
    rows.append((clip, info, items))

css = """body{font:15px/1.5 -apple-system,system-ui,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#222;background:#fafafa}
h2{margin-top:32px;border-bottom:1px solid #ddd}table{border-collapse:collapse;width:100%}td{padding:4px 8px;border-bottom:1px solid #eee;vertical-align:middle}
audio{height:32px;width:320px}.n{color:#666;font-size:13px}code{background:#eee;padding:0 4px}
@media (prefers-color-scheme:dark){body{background:#161616;color:#ddd}td{border-color:#333}code{background:#333}}"""
h = [f"<!doctype html><meta charset=utf-8><title>nve denoise A/B</title><style>{css}</style>",
     "<h1>Nghe thử lọc ồn (A/B)</h1>",
     "<p>Mọi file đã chỉnh về cùng độ to (-18 LUFS) để so công bằng: to hơn không có nghĩa là tốt hơn. "
     "<b>giảm nền</b> = chế độ mặc định dự kiến (nền nhỏ đi ~18 dB, còn chút không khí); <b>bỏ nền</b> = lọc hết. "
     "Gợi ý nghe bằng tai nghe. Ghi chú kết quả đo ở <code>docs/notes/denoise-eval.md</code>.</p>"]
h.append(f"<p class=n>{html.escape(summ['engines_note'])}</p>")
if summ.get("picks_note"):
    h.append(f"<p><b>{html.escape(summ['picks_note'])}</b></p>")
for clip, info, items in rows:
    h.append(f"<h2>{clip}</h2><p class=n>{html.escape(info)}</p><table>")
    for name, label, _ in items:
        h.append(f"<tr><td>{html.escape(label)}<br><span class=n>{clip}/{name}</span></td>"
                 f"<td><audio controls preload=none src='{clip}/{name}'></audio></td></tr>")
    h.append("</table>")
(dst / "index.html").write_text("\n".join(h))
print("wrote", dst)
