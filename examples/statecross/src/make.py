"""statecross — an MVVM state machine that crossfades between videos.

5 states, one per bundled Nature sample movie (Movie.1-5.mp4). Advance to the
next state (looping) by the Next button OR automatically after Holdtime
seconds; the active video crossfades over Fadetime seconds (default 1s).

    Model      logic:    ShowExt (promoted) + `state` table + `cues` table
                         (config: state -> video; add rows to add states)
    Command    commands: Next button (Pulse -> parchop -> chopexec -> Next())
    ViewModel  control:  Auto / Holdtime / Fadetime knobs
               signals:  state + per-video weights w0..w4 as CHOP channels
    View       screen:   5 movie sources x weight (level) -> additive mix ->
                         HUD -> out1

CROSSFADE DESIGN — a weighted N-layer mixer, not an A/B deck. The Model owns
one weight per video (always summing to 1); a transition captures the CURRENT
weight vector as the fade origin and interpolates linearly to the target's
one-hot vector:

    W(t) = (1-k) * W_captured + k * onehot(target)      k: 0->1 over Fadetime

Because the origin is whatever is on screen right now, interrupting a fade
(button mid-fade) just retargets the interpolation — the output is continuous
BY CONSTRUCTION. (A 2-deck crossfader can't do this: the on-screen blend of
two videos can't be loaded onto a single deck, so an interrupt always hard-
swaps some visible layer — measured as 20-36 luma jumps vs a 4-9 fade rate.)

Weights are computed in Python from absTime (not a Filter CHOP) — verifiable
headless in snaps AND identical live.

    /Users/tozangenki/Documents/dev/toeloom/.venv/bin/python src/make.py
"""
import json
import sys
from pathlib import Path

from toeloom import recipes as R
from toeloom.compose import compose
from toeloom.weave import build_and_verify

HERE = Path(__file__).resolve().parent          # src/
ROOT = HERE.parent                              # the delivered directory

N_VIDEOS = 5
SAMPLE = "app.installFolder + '/Contents/Resources/tfs/Samples/Map/Nature/Movie.%d.mp4'"

EXT_CODE = '''class ShowExt:
	"""Model: the show state machine. Promoted methods are the use cases;
	the current state persists in the `state` table; `cues` maps state ->
	video index. W(i) is video i's mix weight (all weights sum to 1)."""

	def __init__(self, o):
		self.ownerComp = o
		v = self._video(self.State)
		self._from = [1.0 if i == v else 0.0 for i in range(self.NumVideos)]
		self._target = v
		self._fade_start = absTime.seconds
		self._since = absTime.seconds
		run("args[0].Tick()", self, delayFrames=30)

	def _t(self):
		return self.ownerComp.op('state')

	def _ctl(self):
		return self.ownerComp.op('../control')

	def _video(self, st):
		return int(self.ownerComp.op('cues')[int(st) + 1, 1])

	def _k(self):
		fade = max(0.05, float(self._ctl().par.Fadetime))
		return min(1.0, (absTime.seconds - self._fade_start) / fade)

	@property
	def NumStates(self):
		return self.ownerComp.op('cues').numRows - 1      # minus header row

	@property
	def NumVideos(self):
		cues = self.ownerComp.op('cues')
		return max(int(cues[r, 1]) for r in range(1, cues.numRows)) + 1

	@property
	def State(self):
		return int(self._t()['index', 1])

	@property
	def StateName(self):
		return str(self.ownerComp.op('cues')[self.State + 1, 0])

	def W(self, i):
		"""Mix weight of video i, linearly fading from the captured vector
		toward the target's one-hot. Sum over i is always exactly 1."""
		k = self._k()
		tgt = 1.0 if int(i) == self._target else 0.0
		return self._from[int(i)] * (1.0 - k) + tgt * k

	def Goto(self, st):
		"""Switch to state st. Captures the CURRENT weights as the new fade
		origin, so a mid-fade call retargets the blend without any jump."""
		st = int(st) % self.NumStates
		self._from = [self.W(i) for i in range(self.NumVideos)]
		self._target = self._video(st)
		self._fade_start = absTime.seconds
		self._t()['index', 1] = st
		self._since = absTime.seconds

	def Next(self):
		self.Goto(self.State + 1)

	def Tick(self):
		# auto-advance heartbeat (~0.5s). Suppress by turning the Auto knob
		# off — never kill the run chain itself.
		try:
			if int(self._ctl().par.Auto) and \\
					absTime.seconds - self._since >= float(self._ctl().par.Holdtime):
				self.Next()
		finally:
			run("args[0].Tick()", self, delayFrames=30)
'''


def build_spec():
    logic = R.logic_comp("logic", "ShowExt", EXT_CODE,
                         state_rows=[["index", "0"]])
    logic["children"].append(
        {"node": "cues", "type": "DAT:table",
         "table_spec": {"rows": [["name", "video"],
                                 ["clip1", "0"], ["clip2", "1"], ["clip3", "2"],
                                 ["clip4", "3"], ["clip5", "4"]]},
         "role": "config: state -> video index (add rows to add states)"})

    commands = R.command_buttons("commands", ["Next"], target="../logic")

    control = R.control_panel("control", [
        {"name": "Auto", "type": "Toggle", "default": True,
         "label": "Auto Advance"},
        {"name": "Holdtime", "type": "Float", "default": 4.0, "min": 0.5, "max": 60,
         "label": "Hold Time (s)"},
        {"name": "Fadetime", "type": "Float", "default": 1.0, "min": 0.05, "max": 10,
         "label": "Fade Time (s)"},
    ])

    weight_chans = {"const0name": "state",
                    "const0value": {"expr": "op('../logic').State", "default": 0}}
    for i in range(N_VIDEOS):
        weight_chans["const%dname" % (i + 1)] = "w%d" % i
        weight_chans["const%dvalue" % (i + 1)] = {
            "expr": "op('../logic').W(%d)" % i, "default": 1 if i == 0 else 0}
    signals = {"node": "signals", "type": "COMP:base",
               "role": "ViewModel: model state as bindable channels",
               "children": [
                   {"node": "val", "type": "CHOP:constant", "params": weight_chans,
                    "role": "state + per-video weights (pull, re-evaluated per cook)"},
                   R.out_chop("vmOut", "val"),
               ]}

    layers = []
    for i in range(N_VIDEOS):
        layers.append(dict(R.movie_in("mv%d" % i, file_expr=SAMPLE % (i + 1)),
                           role="video source %d" % i))
        layers.append({"node": "lev%d" % i, "type": "TOP:level",
                       "inputs": {"0": "mv%d" % i},
                       "params": {"brightness1": {"expr": "op('vm')['w%d']" % i,
                                                  "default": 1 if i == 0 else 0}},
                       "role": "video %d x its mix weight" % i})
    screen = {"node": "screen", "type": "COMP:base",
              "role": "View: binds to the ViewModel only",
              "children": [
                  {"node": "vm", "type": "CHOP:in",
                   "role": "ViewModel signals (wired from signals/vmOut)"},
                  *layers,
                  {"node": "mixadd", "type": "TOP:comp",
                   "inputs": {str(i): "lev%d" % i for i in range(N_VIDEOS)},
                   "params": {"operand": "add"},
                   "role": "weighted sum (weights total 1 -> proper dissolve)"},
                  {"node": "fit", "type": "TOP:fit", "inputs": {"0": "mixadd"},
                   "params": {"outputresolution": "custom",
                              "resolutionw": 1280, "resolutionh": 720,
                              "outputaspect": "resolution"},
                   "role": "unify output resolution"},
                  dict(R.text_top("label", size=28, w=1280, h=720),
                       params={**R.text_top("label", size=28, w=1280, h=720)["params"],
                               "text": {"expr": "'STATE %d' % int(op('vm')['state'])",
                                        "default": "STATE 0"},
                               "positiony": -300}),
                  {"node": "mix", "type": "TOP:comp", "inputs": {"0": "label", "1": "fit"},
                   "params": {"operand": "over"}, "role": "HUD over video"},
                  R.out_top("out1", "mix"),
              ]}

    return compose("statecross", [logic, commands, control, signals, screen],
                   wires=[{"to": "screen", "in": "vm", "from": "signals/vmOut"}],
                   exports=["screen/out1"])


if __name__ == "__main__":
    out = str(ROOT / "statecross.toe")
    res = build_and_verify(build_spec(), out,
                           (HERE / "verify_statecross.py").read_text(encoding="utf-8"))
    print(json.dumps({"build": {k: res["build"][k] for k in
                                ("nodes", "survival", "cparms_authored",
                                 "tables_authored", "warnings")},
                      "verify": res["verify"]}, ensure_ascii=False, indent=1))
    ok = (res["verify"].get("node_errors") == [] and
          res["verify"].get("loop_back_to_0") == 0 and
          res["verify"].get("weights_continuous_at_interrupt") is True)
    sys.exit(0 if ok else 1)
