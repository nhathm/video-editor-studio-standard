"""WER of tx_*.json transcripts against refs.json (lower-case, punctuation stripped). Prints JSON {clip: {variant: {...}}}."""
import json, re, sys
from pathlib import Path
import jiwer

refs = json.loads(Path("refs.json").read_text())
tx = {}
for f in sys.argv[1:]:
    tx |= json.loads(Path(f).read_text())


def norm(s):
    return " ".join(re.sub(r"[^\w]+", " ", s.lower()).split())


out = {}
for path, r in tx.items():
    p = Path(path)
    clip = p.parent.name if p.parent.name not in ("wav", "syn") else p.stem
    variant = "original" if p.parent.name in ("wav", "syn") else p.stem
    rec = {"words": len(norm(r["text"]).split()), "secs": r["secs"], "text": r["text"], "dropped": r["dropped"]}
    if clip in refs:
        h = norm(r["text"])
        rec["wer"] = round(jiwer.wer(norm(refs[clip]), h), 3) if h else 1.0
    out.setdefault(clip, {})[variant] = rec
print(json.dumps(out, ensure_ascii=False, indent=1))
