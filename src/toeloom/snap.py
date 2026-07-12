"""Visual self-verification: run the woven .toe in a real TD for N frames and
save TOPs as PNGs — then measure them with png.py (or look at them).

Headless verify (frames=0) can only pin structure: at onStart nothing has
cooked on the GPU, so saves are inaccurate. This module runs the real engine:

  - ``frames`` may be a list: ``frames=[30, 150]`` shoots several points in
    ONE launch (audio-reactive / orbit-camera bugs only appear late — shoot
    early AND late).
  - non-realtime by default (project.realTime=False): frames cook in order
    with no wall-clock drops, so the same frame numbers give the same image
    (the precondition for golden comparisons).
  - firing is converted to ABSOLUTE frames: at onStart absTime.frame flutters
    between 0/1 across launches, and that ±1 jitter alone changes a
    spectrum-driven image (measured). delayFrames is computed from the
    actual current frame.
  - refuses to run while the user's TD is open.

    from toeloom.snap import snap
    snap("vj.toe", ["/project1/vj/out1"], frames=[30, 150])
    # -> {top: {"pngs": {"30": path, "150": path}, "w": w, "h": h}}
"""
import tempfile
from pathlib import Path

from . import td

# Scheduled via onStart + run(..., delayFrames=N): the run_in_td FRAMES>0 wrap
# (waiting in onFrameStart) hangs headless; delayFrames scheduling works.
_CODE = '''OUT = {out!r}
TARGETS = {targets!r}
FRAMES = {frames!r}
REALTIME = {realtime!r}
_res = {{}}
_done = []

def _snap(k):
    frame = FRAMES[k]
    for path, png in TARGETS:
        o = op(path)
        entry = _res.setdefault(path, {{"pngs": {{}}}})
        if o is None:
            entry["error"] = "op not found"
            continue
        try:
            dst = png if len(FRAMES) == 1 else png[:-4] + ("_f%d.png" % frame)
            saved = o.save(dst)
            entry["pngs"][str(frame)] = saved or dst
            entry["w"], entry["h"] = o.width, o.height
        except Exception as e:
            entry["error"] = str(e)
    if k == len(FRAMES) - 1:
        _finish()

def _finish():
    if _done:
        return
    _done.append(1)
    import json
    for entry in _res.values():                 # single point folds to "png": path
        if len(FRAMES) == 1 and entry.get("pngs"):
            entry["png"] = list(entry["pngs"].values())[0]
            del entry["pngs"]
    json.dump(_res, open(OUT, "w", encoding="utf-8"), default=str)
    try:
        project.quit(force=True)
    except Exception:
        try:
            project.quit()
        except Exception:
            pass

def onStart():
    if not REALTIME:
        project.realTime = False                # deterministic frame cooking
    # delayFrames means "N frames from NOW", and absTime.frame at onStart
    # flutters between 0/1 per launch (measured: the same frames produced
    # absframe 150/151 and a spectrum-driven image changed run to run).
    # Convert to absolute frames before scheduling.
    now = int(absTime.frame)
    for k, f in enumerate(sorted(set(FRAMES))):
        run("args[0](args[1])", _snap, k, delayFrames=max(1, f - now))

def onCreate(): return
def onExit(): return
def onFrameStart(frame): return
def onFrameEnd(frame): return
def onPlayStateChange(state): return
'''


def _png_name(top_path, outdir):
    stem = top_path.strip("/").replace("/", "_")
    return str(Path(outdir) / (stem + ".png"))


def snap(toe, tops, frames=60, outdir=None, timeout=120, realtime=False):
    """Run `toe` in a real TD; save each TOP path as PNG at each frame point
    (frames: int or list). Returns {top: {"png"|"pngs", "w", "h"} | {"error"}};
    {"skipped": ...} when the user's TD is already open."""
    if td.td_running():
        return {"skipped": "TouchDesigner is running; not launching a second instance"}
    toe = Path(toe)
    # default next to the .toe but under build/snaps — keep the delivered
    # directory free of intermediates. MUST be absolute: TD's save() resolves
    # relative paths against ITS OWN cwd, not ours ("Error creating file").
    outdir = (Path(outdir) if outdir else toe.parent / "build" / "snaps").resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    frame_list = sorted({int(f) for f in (frames if isinstance(frames, (list, tuple, set))
                                          else [frames])})
    out = Path(tempfile.mkdtemp(prefix="toeloom_snap_")) / "out.json"
    targets = [(t, _png_name(t, outdir)) for t in tops]
    code = _CODE.format(out=str(out), targets=targets, frames=frame_list,
                        realtime=bool(realtime))
    return td.run_in_td("", out=str(out), toe=str(toe),
                        timeout=max(timeout, 30 + frame_list[-1] // 2), code=code)
