"""cut socket, ffmpeg engine. Follows the video-use hard rules:
per-segment extract (near-lossless, ADR 051) then stream-copy concat, 30 ms audio fades at every boundary, frame-exact
segment lengths shared with nve.timeline, HDR -> SDR tonemap, loudnorm to -14 LUFS."""
from __future__ import annotations

import subprocess
from pathlib import Path

from nve import effects, encode
from nve.engines import Ctx, Engine, EngineError
from nve.looks import ffmpeg_filter, numpy_pipeline
from nve.util import log, run

TONEMAP = "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"


def atempo_chain(speed: float) -> str:
    parts, s = [], speed
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 1e-6:
        parts.append(f"atempo={s:.5f}")
    return ",".join(parts)


class FfmpegCut(Engine):
    id, capability = "ffmpeg", "cut"

    def available(self, ctx: Ctx) -> tuple[bool, str | EngineError]:
        return (True, "") if ctx.env["tools"].get("ffmpeg") else (False, EngineError("missing_tool", "ffmpeg missing"))

    def run(self, job: dict, ctx: Ctx) -> dict:
        W, H, FPS = job["width"], job["height"], job["fps"]
        proxy = job.get("proxy", False)
        codec = encode.PROXY if proxy else encode.INTERMEDIATE   # compose is the one lossy encode (ADR 051)
        work = Path(job["work"])
        work.mkdir(parents=True, exist_ok=True)
        grade = numpy_pipeline(job.get("look", "none"), job.get("skin", False), ctx.env.get("opencv", False))
        if grade is None and job.get("skin") and not ctx.env.get("opencv"):
            ctx.notes.append("skin retouch skipped: opencv not available")
        fit = f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1"
        if job.get("flip"):  # front camera mirrors the picture (text on products reads backwards)
            fit += ",hflip"
        vlist, alist = [], []
        for i, s in enumerate(job["segments"]):
            # photos that cross-fade into a neighbour are held longer on that side (half the crossing each)
            n, d, sp = s["frames"] + s.get("pad_in", 0) + s.get("pad_out", 0), s["out_dur"], s["speed"]
            src_d = s["out"] - s["in"]
            vo, ao = work / f"v{i:03d}.mp4", work / f"a{i:03d}.wav"
            pre = TONEMAP if s.get("hdr") else ""
            if s["kind"] == "image":
                inp = ["-loop", "1", "-t", f"{n / FPS + 0.2:.3f}", "-i", s["path"]]
                vf = f"{fit},fps={FPS}"
            elif s.get("hold"):   # freeze frame (ADR 057): the frame at `in`, repeated
                inp = ["-ss", f"{s['in']:.3f}", "-t", "0.5", "-i", s["path"]]
                vf = f"{pre}trim=end_frame=1,setpts=PTS-STARTPTS,{fit},loop=loop={n}:size=1:start=0,setpts=N/{FPS}/TB"
            elif s.get("smooth") and sp < 1:   # motion-interpolated slow motion instead of repeated frames
                inp = ["-ss", f"{s['in']:.3f}", "-t", f"{src_d + 0.15:.3f}", "-i", s["path"]]
                vf = (f"{pre}setpts=PTS-STARTPTS,{fit},minterpolate=fps={FPS / sp:.4f}:mi_mode=mci:mc_mode=aobmc:"
                      f"me_mode=bidir:vsbmc=1,setpts=PTS/{sp:.5f},fps={FPS}")
            else:
                # Seek a little before `in` and keep the input clock: PTS-STARTPTS would put the first frame *after*
                # `in` at 0, and on variable-frame-rate phone footage (gaps of 50-150 ms) the whole segment's
                # picture then runs ahead of its sound. fps picks, for each output tick, the frame on screen then.
                ss = max(0.0, s["in"] - 0.5)
                lead = s["in"] - ss
                inp = ["-ss", f"{ss:.3f}", "-t", f"{lead + src_d + 0.15:.3f}", "-i", s["path"]]
                vf = f"{pre}setpts=(PTS-{lead:.4f}/TB)/{sp:.5f},fps={FPS}:start_time=0,{fit}"
            enc = [*codec, "-r", str(FPS)]
            fx = s.get("fx") or []
            ffx = effects.ffmpeg_chain(fx, FPS)          # filter effects run in ffmpeg, after the colour look
            pfx = effects.frame_fn(fx, W, H, FPS)        # frame effects need the frame pipe
            if grade is None and pfx is None:
                look = ffmpeg_filter(job.get("look", "none"))
                run(["ffmpeg", "-v", "error", "-y", *inp, "-vf", vf + (f",{look}" if look else "") + (f",{ffx}" if ffx else "") + f",{encode.TO_709}",
                     "-frames:v", str(n), "-an", *enc, str(vo)])
                got = int(run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                               "stream=nb_read_frames", "-of", "csv=p=0", str(vo)]).stdout.strip() or 0)
                if got < n:  # source ended early: hold the last frame (tpad) so A/V lengths match
                    tmp = vo.with_suffix(".pad.mp4")
                    run(["ffmpeg", "-v", "error", "-y", "-i", str(vo), "-vf", f"tpad=stop_mode=clone:stop={n - got}",
                         "-frames:v", str(n), *enc, str(tmp)])
                    tmp.replace(vo)
            else:
                look = "" if grade else ffmpeg_filter(job.get("look", "none"))
                pvf = vf + (f",{look}" if look else "") + (f",{ffx}" if ffx else "")

                def fn(frame, k, grade=grade, pfx=pfx):
                    if grade:
                        frame = grade(frame)
                    return pfx(frame, k) if pfx else frame
                self._pipe(inp, pvf, n, W, H, FPS, enc, vo, fn)
            if s.get("has_audio") and s["kind"] != "image":
                af = ",".join(x for x in (atempo_chain(sp), "aresample=48000", "aformat=channel_layouts=stereo",
                                          "afade=t=in:d=0.03", f"afade=t=out:st={max(0, d - 0.03):.3f}:d=0.03",
                                          "apad", f"atrim=0:{d:.4f}") if x)
                # audio_path: the clip's denoised sound (denoise socket, same timeline as the clip), else the clip
                run(["ffmpeg", "-v", "error", "-y", "-ss", f"{s['in']:.3f}", "-t", f"{src_d + 0.15:.3f}",
                     "-i", s.get("audio_path") or s["path"], "-vn", "-af", af, str(ao)])
            else:
                run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{d:.4f}", str(ao)])
            vlist.append(vo.name)
            alist.append(ao.name)
            log(f"cut segment {i + 1}/{len(job['segments'])}: {s['src']} {s['in']:.2f}-{s['out']:.2f} -> {d:.2f}s")
        (work / "v.txt").write_text("".join(f"file '{v}'\n" for v in vlist))
        (work / "a.txt").write_text("".join(f"file '{a}'\n" for a in alist))
        a_all = work / "a_all.wav"
        anorm = [] if job.get("no_loudnorm") else ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(work / "a.txt"), *anorm, "-ar", "48000", str(a_all)])
        out = Path(job["out"])
        xf = {x["i"]: x for x in job.get("xfades") or []}
        if xf:  # photo crossings: one filter graph (concat where there is none), re-encoded once
            inputs, fc, cur, length = [], [], "[0:v]", job["segments"][0]["frames"] + job["segments"][0].get("pad_in", 0) + job["segments"][0].get("pad_out", 0)
            for k, v in enumerate(vlist):   # one timebase for all, or xfade refuses to join concat output and a segment
                inputs += ["-i", v]
                fc.append(f"[{k}:v]setpts=PTS-STARTPTS,fps={FPS},settb=AVTB[s{k}]")
            cur = "[s0]"
            for i in range(1, len(vlist)):
                s = job["segments"][i]
                n = s["frames"] + s.get("pad_in", 0) + s.get("pad_out", 0)
                if i in xf:
                    k = xf[i]["frames"]
                    fc.append(f"{cur}[s{i}]xfade=transition={xf[i]['xfade']}:duration={k / FPS:.4f}:offset={(length - k) / FPS:.4f}[x{i}]")
                    length += n - k
                else:
                    fc.append(f"{cur}[s{i}]concat=n=2:v=1:a=0[x{i}]")
                    length += n
                cur = f"[x{i}]"
            vx = work / "v_x.mp4"
            run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", cur, "-frames:v", str(length),
                 *codec, "-r", str(FPS), str(vx)], cwd=work)
            vin = ["-i", str(vx)]
        else:
            vin = ["-f", "concat", "-safe", "0", "-i", str(work / "v.txt")]
        # apad: the video sets the length. Some ffmpeg builds (Ubuntu 6.1.1) end loudnorm's output a little early,
        # and -shortest would then drop the last video frames.
        run(["ffmpeg", "-v", "error", "-y", *vin, "-i", str(a_all),
             "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", "apad", "-c:a", "aac", "-b:a", "192k", "-shortest",
             "-movflags", "+faststart", str(out)])
        return {"out": str(out), "segments": len(vlist), "graded_with": "numpy" if grade else "ffmpeg"}

    @staticmethod
    def _pipe(inp, vf, n, W, H, FPS, enc, vo, fn) -> None:
        """Decode to raw BGR, run fn(frame, index) on every frame (colour look, frame effects), encode."""
        import numpy as np
        dec = subprocess.Popen(["ffmpeg", "-v", "error", *inp, "-vf", vf + ",format=bgr24", "-frames:v", str(n),
                                "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
        e = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                              "-r", str(FPS), "-i", "-", "-vf", encode.TO_709, *enc, str(vo)], stdin=subprocess.PIPE)
        k, last, size = 0, None, W * H * 3
        while k < n:
            b = dec.stdout.read(size)
            if len(b) < size:
                break
            last = np.ascontiguousarray(fn(np.frombuffer(b, np.uint8).reshape(H, W, 3), k)).tobytes()
            e.stdin.write(last)
            k += 1
        if last is None:
            dec.kill()
            e.stdin.close()
            e.wait()
            raise EngineError("bad_input", f"no frames decoded for {vo.name}")
        while k < n:
            e.stdin.write(last)
            k += 1
        e.stdin.close()
        e.wait()
        dec.stdout.close()
        dec.wait()
        if e.returncode != 0:
            raise EngineError("failed", f"encoder failed for {vo.name}")


ENGINES = [FfmpegCut]
