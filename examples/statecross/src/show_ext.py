class ShowExt:
	"""Model: the show state machine. Promoted methods are the use cases;
	the current state persists in the `state` table; `cues` maps state ->
	video index. W(i) is video i's mix weight (all weights sum to 1).

	This file is the single source of truth: the Text DAT in the .toe loads
	it live (syncfile) when the .toe sits next to src/, and a byte-identical
	copy is baked into the .toe as a fallback for when it doesn't."""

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
		# off -- never kill the run chain itself.
		try:
			if int(self._ctl().par.Auto) and \
					absTime.seconds - self._since >= float(self._ctl().par.Holdtime):
				self.Next()
		finally:
			run("args[0].Tick()", self, delayFrames=30)
