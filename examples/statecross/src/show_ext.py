class ShowExt:
	"""Model: the show state machine. Promoted methods are the use cases;
	the current state persists in the `state` table; `cues` maps state ->
	video index. Weight(i) is video i's mix weight (weights sum to 1).

	This file is the single source of truth: the Text DAT in the .toe loads
	it live (syncfile) when the .toe sits next to src/, and a byte-identical
	copy is baked into the .toe as a fallback for when it doesn't.

	NOTE: instance attributes (the fade origin/target) are TRANSIENT — a
	re-init (saving this file live, Re-Init Extensions) snaps the blend to
	the current state's video. Durable state lives in the `state` table."""

	TICK_FRAMES = 30                    # heartbeat period (~0.5s at 60fps)
	MIN_FADE_SECONDS = 0.05             # floor for the Fadetime knob (no /~0)

	def __init__(self, o):
		self.ownerComp = o
		v = self._video_index(self.State)
		self._fade_from_weights = [1.0 if i == v else 0.0 for i in range(self.NumVideos)]
		self._target_video = v
		self._fade_start = absTime.seconds
		self._state_entered_at = absTime.seconds
		run("args[0].Tick()", self, delayFrames=self.TICK_FRAMES)

	def _is_current(self):
		"""False on instances orphaned by a re-init — their run() chains must
		die quietly (never runs.kill: see the td-tool checklist). Without this
		guard every live file-save adds another heartbeat mutating the SAME
		state table -> auto-advance fires N times too fast."""
		return self.ownerComp.ext.ShowExt is self

	def _state_table(self):
		return self.ownerComp.op('state')

	def _knobs(self):
		return self.ownerComp.op('../control')

	def _video_index(self, state):
		return int(self.ownerComp.op('cues')[int(state) + 1, 1])

	def _fade_progress(self):
		fade = max(self.MIN_FADE_SECONDS, float(self._knobs().par.Fadetime))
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
		return int(self._state_table()['index', 1])

	@property
	def StateName(self):
		return str(self.ownerComp.op('cues')[self.State + 1, 0])

	def Weight(self, i):
		"""Mix weight of video i, fading linearly from the captured vector
		toward the target's one-hot (the sum over live indices stays 1).

		TOTAL over any int i — out-of-range returns 0.0 instead of raising:
		this is called from ViewModel exprs, where an exception surfaces as
		a node error on every consumer (e.g. after removing `cues` rows)."""
		i = int(i)
		k = self._fade_progress()
		src = (self._fade_from_weights[i]
		       if 0 <= i < len(self._fade_from_weights) else 0.0)
		tgt = 1.0 if i == self._target_video else 0.0
		return src * (1.0 - k) + tgt * k

	def GotoState(self, state):
		"""Switch to `state`. Captures the CURRENT weights as the new fade
		origin, so a mid-fade call retargets the blend without any jump."""
		state = int(state) % self.NumStates
		self._fade_from_weights = [self.Weight(i) for i in range(self.NumVideos)]
		self._target_video = self._video_index(state)
		self._fade_start = absTime.seconds
		self._state_table()['index', 1] = state
		self._state_entered_at = absTime.seconds

	def Next(self):
		self.GotoState(self.State + 1)

	def Tick(self):
		# auto-advance heartbeat. Suppress via the Auto knob — never kill the
		# run chain itself.
		if not self._is_current():
			return
		try:
			if int(self._knobs().par.Auto) and \
					absTime.seconds - self._state_entered_at >= float(self._knobs().par.Holdtime):
				self.Next()
		finally:
			run("args[0].Tick()", self, delayFrames=self.TICK_FRAMES)
