"""Runs inside the MatAnyone 2 venv (~/.nve/matte-venv); never imports nve.

    <matte-venv python> -I matte_worker.py <request.json>

request: {"src": video, "mask": first-frame mask png, "out": alpha video (gray, ffv1), "width", "height", "fps"}
Streams the video (frames scaled to width x height), so memory stays flat for long clips.
MatAnyone 2: https://github.com/pq-yang/MatAnyone2 (NTU S-Lab License 1.0, non-commercial; Pro edition only).
"""
import json
import subprocess
import sys


def main() -> None:
    req = json.loads(open(sys.argv[1], encoding="utf-8").read())
    import cv2
    import numpy as np
    import torch
    from matanyone2 import InferenceCore
    W, H = req["width"], req["height"]
    proc = InferenceCore("PeiqingYang/MatAnyone2")
    dev = proc.device
    mask = cv2.imread(req["mask"], cv2.IMREAD_GRAYSCALE)
    mask = cv2.resize(mask, (W, H), interpolation=cv2.INTER_NEAREST)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))   # as process_video: erode + dilate 10 px
    mask = cv2.erode(cv2.dilate(mask, k), k)
    mask_t = torch.from_numpy(mask).float().to(dev)
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-i", req["src"], "-vf", f"scale={W}:{H}", "-f", "rawvideo",
                           "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    wr = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}",
                           "-r", str(req["fps"]), "-i", "-", "-c:v", "ffv1", req["out"]], stdin=subprocess.PIPE)
    n_warmup, ti = 10, 0
    with torch.inference_mode():
        while True:
            buf = rd.stdout.read(W * H * 3)
            if len(buf) < W * H * 3:
                break
            img = torch.from_numpy(np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()).permute(2, 0, 1)
            img = (img.float() / 255).to(dev)
            if ti == 0:   # warm the memory on the first frame, as MatAnyone 2's own process_video does
                proc.step(img, mask_t, objects=[1])
                for _ in range(n_warmup):
                    prob = proc.step(img, first_frame_pred=True)
            else:
                prob = proc.step(img)
            pha = proc.output_prob_to_mask(prob)
            wr.stdin.write((pha.clamp(0, 1) * 255).byte().cpu().numpy().tobytes())
            ti += 1
    wr.stdin.close()
    wr.wait()
    rd.wait()
    print(json.dumps({"ok": ti > 0, "frames": ti}))
    sys.exit(0 if ti > 0 and wr.returncode == 0 else 1)


if __name__ == "__main__":
    main()
