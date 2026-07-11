"""statecross — an MVVM state machine that crossfades between videos.

3 states (intro/main/outro), each mapped to a different bundled sample movie.
Advance to the next state (looping) by the Next button OR automatically after
Holdtime seconds; the active video crossfades over Fadetime seconds.

    Model      logic:    ShowExt (promoted) + `state` table (runtime: index/
                         flip/deck videos) + `cues` table (config: state->video)
    Command    commands: Next button (Pulse -> parchop -> chopexec -> Next())
    ViewModel  control:  Auto / Holdtime / Fadetime knobs
               signals:  state/decka/deckb/cross as CHOP channels (exprs on
                         the Model's promoted properties)
    View       screen:   3 movie sources -> A/B deck (indices + cross bound
                         to the ViewModel) -> HUD -> out1

The crossfade is computed in Python from absTime (Model property `Cross`),
not a Filter CHOP — time-evolving CHOPs don't advance headless, absTime
exprs do, so the fade is verifiable in snaps AND identical live.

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

SAMPLE = "app.installFolder + '/Contents/Resources/tfs/Samples/Map/Nature/Movie.%d.mp4'"

EXT_CODE = '''class ShowExt:
	"""Model: the show state machine. Promoted methods are the use cases;
	state persists in the `state` table; `cues` maps state -> video index."""

	def __init__(self, o):
		self.ownerComp = o
		self._fade_start = absTime.seconds
		self._cross_from = float(int(self.ownerComp.op('state')['flip', 1]))
		self._since = absTime.seconds
		run("args[0].Tick()", self, delayFrames=30)

	def _t(self):
		return self.ownerComp.op('state')

	def _ctl(self):
		return self.ownerComp.op('../control')

	@property
	def NumStates(self):
		return self.ownerComp.op('cues').numRows - 1      # minus header row

	@property
	def State(self):
		return int(self._t()['index', 1])

	@property
	def StateName(self):
		return str(self.ownerComp.op('cues')[self.State + 1, 0])

	@property
	def DeckA(self):
		return int(self._t()['decka', 1])

	@property
	def DeckB(self):
		return int(self._t()['deckb', 1])

	@property
	def Cross(self):
		# absTime-driven fade: re-evaluated every cook via the ViewModel expr,
		# works identically live and headless (a Filter CHOP would not)
		fade = max(0.05, float(self._ctl().par.Fadetime))
		k = min(1.0, (absTime.seconds - self._fade_start) / fade)
		target = float(int(self._t()['flip', 1]))
		return self._cross_from + (target - self._cross_from) * k

	def Goto(self, st):
		"""Switch to state st: load its video on the INACTIVE deck, then fade
		the crossfader toward that deck. Mid-fade calls blend from wherever
		the fade currently is."""
		st = int(st) % self.NumStates
		t = self._t()
		self._cross_from = self.Cross
		self._fade_start = absTime.seconds
		flip = 1 - int(t['flip', 1])
		video = int(self.ownerComp.op('cues')[st + 1, 1])
		t['index', 1] = st
		t['flip', 1] = flip
		t['decka' if flip == 0 else 'deckb', 1] = video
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
                         state_rows=[["index", "0"], ["flip", "0"],
                                     ["decka", "0"], ["deckb", "1"]])
    logic["children"].append(
        {"node": "cues", "type": "DAT:table",
         "table_spec": {"rows": [["name", "video"],
                                 ["intro", "0"], ["main", "1"], ["outro", "2"]]},
         "role": "config: state -> video index (add rows to add states)"})

    commands = R.command_buttons("commands", ["Next"], target="../logic")

    control = R.control_panel("control", [
        {"name": "Auto", "type": "Toggle", "default": True,
         "label": "Auto Advance"},
        {"name": "Holdtime", "type": "Float", "default": 4.0, "min": 0.5, "max": 60,
         "label": "Hold Time (s)"},
        {"name": "Fadetime", "type": "Float", "default": 1.5, "min": 0.05, "max": 10,
         "label": "Fade Time (s)"},
    ])

    signals = {"node": "signals", "type": "COMP:base", "role": "ViewModel: model state as bindable channels",
               "children": [
                   {"node": "val", "type": "CHOP:constant", "params": {
                       "const0name": "state",
                       "const0value": {"expr": "op('../logic').State", "default": 0},
                       "const1name": "decka",
                       "const1value": {"expr": "op('../logic').DeckA", "default": 0},
                       "const2name": "deckb",
                       "const2value": {"expr": "op('../logic').DeckB", "default": 1},
                       "const3name": "cross",
                       "const3value": {"expr": "op('../logic').Cross", "default": 0}},
                    "role": "model properties -> channels (pull, re-evaluated per cook)"},
                   R.out_chop("vmOut", "val"),
               ]}

    movies = [dict(R.movie_in("mv%d" % i, file_expr=SAMPLE % (i + 1)),
                   role="video source %d" % i) for i in range(3)]
    screen = {"node": "screen", "type": "COMP:base", "role": "View: binds to the ViewModel only",
              "children": [
                  {"node": "vm", "type": "CHOP:in",
                   "role": "ViewModel signals (wired from signals/vmOut)"},
                  *movies,
                  *R.ab_deck("xf", sources=["mv0", "mv1", "mv2"],
                             index_a="int(op('vm')['decka'])",
                             index_b="int(op('vm')['deckb'])",
                             cross="op('vm')['cross']"),
                  {"node": "fit", "type": "TOP:fit", "inputs": {"0": "xfNull"},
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
          res["verify"].get("loop_back_to_0") == 0)
    sys.exit(0 if ok else 1)
