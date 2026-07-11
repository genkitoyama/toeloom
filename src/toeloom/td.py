"""Headless TouchDesigner runner — probe APIs, verify woven .toes.

``run_in_td(snippet)`` builds a throwaway boot.toe (a scaffold + one Execute
DAT wrapping the snippet), launches TD, waits for the snippet's ``run(OUT)``
to write its JSON result, and always terminates TD (even on timeout).

The GUI window opens for a few seconds and closes by itself. Refuse to run
while the user's TD is open (``td_running`` guard) — a second instance
clashes over licenses and preferences.
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import patch

# ---------------------------------------------------------------- platform
# Everything platform-specific lives in this block. v0.1 supports macOS;
# Windows support = replace these lookups (Program Files layout, .exe
# suffixes, tasklist instead of pgrep) — nothing below the line cares.
import os

TD_APP = os.environ.get("TD_APP", "/Applications/TouchDesigner.app")
TOEEXPAND = TD_APP + "/Contents/MacOS/toeexpand"
TOECOLLAPSE = TD_APP + "/Contents/MacOS/toecollapse"
TDBIN = TD_APP + "/Contents/MacOS/TouchDesigner"
# TD ships a pristine project scaffold — no need to bundle a .toe of our own
SCAFFOLD = os.environ.get(
    "TD_SCAFFOLD", TD_APP + "/Contents/Resources/tfs/Samples/Setup/Base/NewProject.toe")


def app_build():
    """Build number of the installed TD (e.g. '2025.32460') WITHOUT launching
    it (Info.plist CFBundleVersion). None when unavailable."""
    try:
        import plistlib
        with open(TD_APP + "/Contents/Info.plist", "rb") as fh:
            return str(plistlib.load(fh).get("CFBundleVersion") or "") or None
    except Exception:
        return None


def td_running():
    """True when a TouchDesigner GUI process is up."""
    out = subprocess.run(["pgrep", "-f", "MacOS/TouchDesigner"],
                         capture_output=True, text=True)
    return bool(out.stdout.strip())


def require_tools(need_scaffold=True):
    """Fail-closed guard: raise with an actionable message when the toe* CLIs
    (or the scaffold) are missing, instead of failing later with '0 nodes'."""
    missing = [p for p in (TOEEXPAND, TOECOLLAPSE) if not Path(p).exists()]
    if need_scaffold and not Path(SCAFFOLD).exists():
        missing.append(SCAFFOLD)
    if missing:
        raise RuntimeError(
            "TouchDesigner tools not found:\n  " + "\n  ".join(missing)
            + "\nSet TD_APP to your TouchDesigner.app "
              "(current: %s), or TD_SCAFFOLD for the scaffold." % TD_APP)
# ---------------------------------------------------------------- /platform


def expand(toe):
    """toeexpand with output checking. Returns the .dir path.
    toe* tools return exit 1 even on success — judge by the artifacts."""
    require_tools(need_scaffold=False)
    res = subprocess.run([TOEEXPAND, str(toe)], capture_output=True, text=True)
    dirpath = Path(str(toe) + ".dir")
    if not dirpath.is_dir():
        raise RuntimeError("toeexpand produced no %s\nstderr: %s"
                           % (dirpath.name, (res.stderr or "").strip()[:500]))
    return dirpath


def collapse(toe):
    """toecollapse with output checking. Reads <toe>.dir + <toe>.toc."""
    require_tools(need_scaffold=False)
    before = Path(toe).stat().st_mtime_ns if Path(toe).exists() else None
    res = subprocess.run([TOECOLLAPSE, str(toe)], capture_output=True, text=True)
    p = Path(toe)
    if not p.exists() or p.stat().st_mtime_ns == before:
        raise RuntimeError("toecollapse did not (re)write %s\nstderr: %s"
                           % (toe, (res.stderr or "").strip()[:500]))
    return p


# `run(OUT)` is the user's snippet; `_go` fires it once (whichever trigger hits
# first), captures any traceback, and quits.
_WRAP = '''OUT = {out!r}
FRAMES = {frames}
_done = []

{snippet}

def _go():
    if _done:
        return
    _done.append(1)
    try:
        run(OUT)
    except Exception:
        import traceback
        with open(OUT, "w") as fh:
            fh.write("ERROR:\\n" + traceback.format_exc())
    try:
        project.quit(force=True)
    except Exception:
        try:
            project.quit()
        except Exception:
            pass

def onStart():
    if FRAMES <= 0:
        _go()

def onFrameStart(frame):
    if FRAMES > 0 and frame >= FRAMES:
        _go()
    if frame > FRAMES + 1800:        # watchdog: never linger (~30s @ 60fps)
        try: project.quit(force=True)
        except Exception: pass

def onCreate(): return
def onExit(): return
def onFrameEnd(frame): return
def onPlayStateChange(state): return
'''


def run_in_td(snippet, frames=0, toe=None, timeout=90, code=None, out=None):
    """Run `snippet` (defining run(OUT)) in TD and return the JSON it wrote.

    toe=None -> fresh NewProject scaffold (for API probing).
    toe=<path> -> that existing .toe (for verifying a woven network); the
    injected Execute DAT is named 'td_run' so a verify snippet can skip it.
    code=<str> -> use this Execute-DAT code verbatim instead of wrapping
    `snippet` (caller must write OUT itself and call project.quit, and pass
    the matching `out` path; used by snap.py for delayFrames-based snapshots
    -- the FRAMES>0 wrap hangs headless).
    """
    require_tools(need_scaffold=toe is None)
    work = Path(tempfile.mkdtemp(prefix="toeloom_td_"))
    out = str(out or work / "out.json")
    boot = work / "boot.toe"
    shutil.copy(toe or SCAFFOLD, boot)
    expand(boot)
    code = code or _WRAP.format(out=out, frames=frames, snippet=snippet)
    spec = {"add": [{
        "node": "project1/td_run", "type": "DAT:execute", "tile": [0, 0],
        "params": {"active": 1, "start": 1, "framestart": 1}, "code": code}]}
    patch.patch_dir(str(boot) + ".dir", spec)
    collapse(boot)
    # Launch TD and ALWAYS terminate it -- even on timeout or if we're
    # interrupted, so a hung snippet never leaves a TD window lingering.
    proc = subprocess.Popen([TDBIN, str(boot)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if timed_out:
        return {"error": "TD did not quit within %ds (snippet hung -- avoid blocking "
                         "calls like cook(force=True)); TD was killed" % timeout}
    if not os.path.exists(out):
        return {"error": "no output written; TD failed to run the snippet"}
    text = Path(out).read_text()
    try:
        return json.loads(text)
    except Exception:
        return {"raw": text}
