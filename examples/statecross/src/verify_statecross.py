def run(OUT):
    import json
    res, base = {}, '/project1/statecross'
    logic = op(base + '/logic')
    vm = op(base + '/signals/val')
    btns = op(base + '/commands/btns')

    def weights():
        return [round(logic.Weight(i), 6) for i in range(logic.NumVideos)]

    # Model: initial state
    res['num_states'] = logic.NumStates
    res['num_videos'] = logic.NumVideos
    res['state_initial'] = logic.State
    res['state_name'] = logic.StateName
    res['weights_initial'] = weights()
    res['weights_sum_1'] = abs(sum(weights()) - 1.0) < 1e-9

    # THE fix under test: transitions must never jump the weight vector.
    # Headless absTime is frozen, so k stays ~0 and the captured origin is
    # exactly what W() returns — before/after every Goto the weights must be
    # identical (any discontinuity here was the reported hard cut).
    continuous = True
    for _ in range(2):                       # 2nd call = interrupt mid-"fade"
        before = weights()
        logic.Next()
        continuous = continuous and (weights() == before)
    res['weights_continuous_at_interrupt'] = continuous
    res['state_after_two_next'] = logic.State
    res['weights_sum_still_1'] = abs(sum(weights()) - 1.0) < 1e-9

    for _ in range(3):
        logic.Next()
    res['loop_back_to_0'] = logic.State      # 5 states -> loops to 0

    # ViewModel channels follow the Model (cook: uncooked CHOPs read None)
    vm.cook(force=True)
    res['vm_chans'] = {c.name: round(float(c), 3) for c in vm.chans()}

    # View binding (param pull cooks the chain)
    res['hud_text'] = op(base + '/screen/label').par.text.eval()

    # Command signal path: pulse -> channel 0->1 (dispatch itself is GUI-only)
    op(base + '/commands').par.Next.pulse()
    btns.cook(force=True)
    res['btn_during_pulse'] = float(btns['Next'])

    # movies actually resolved to real files?
    for i in range(5):
        m = op(base + '/screen/mv%d' % i)
        res['mv%d_file_ok' % i] = bool(m.par.file.eval()) and not m.errors(recurse=False)

    # MVVM role colors on the module COMPs (rule: blue=Model / red=Command /
    # green=ViewModel / orange=View); op comments were retired in favor of
    # the Annotate boxes
    expect = {'logic': (0.25, 0.42, 0.72), 'commands': (0.72, 0.35, 0.3),
              'control': (0.32, 0.6, 0.38), 'signals': (0.32, 0.6, 0.38),
              'screen': (0.8, 0.52, 0.24)}
    res['colors_ok'] = all(
        all(abs(op(base + '/' + n).color[i] - c[i]) < 0.005 for i in range(3))
        for n, c in expect.items())
    res['op_comments_removed'] = not any(
        op(base + '/' + n).comment for n in expect)

    # network comment boxes (grafted Annotate COMPs): title text readable,
    # internal panel subtree alive
    notes = {}
    for name in ('note_logic', 'note_commands', 'note_control',
                 'note_signals', 'note_screen', 'note_overview'):
        a = op(base + '/' + name)
        notes[name] = {'title': a.par.Titletext.eval() if a else None,
                       'body_ok': bool(a and a.par.Bodytext.eval()),
                       'internals': bool(a and a.op('annotation'))}
    res['annotates'] = notes
    res['all_annotates_ok'] = all(v['title'] and v['body_ok'] and v['internals']
                                  for v in notes.values())

    # Extension code is externalized: the DAT points at src/show_ext.py and
    # its body (from the baked .text cache when the file isn't beside a temp
    # copy) is the real class
    dat = op(base + '/logic/ShowExt')
    res['ext_file_par'] = dat.par.file.eval()
    res['ext_code_loaded'] = 'class ShowExt' in dat.text

    # promoted APIs called from exprs are TOTAL: out-of-range -> 0.0, no raise
    res['weight_out_of_range_is_zero'] = (logic.Weight(99) == 0.0
                                          and logic.Weight(-1) == 0.0)

    # zombie-tick guard: after a re-init the ORPHANED instance's Tick must
    # die quietly (no reschedule, no state mutation) — without the guard every
    # live file-save adds another heartbeat on the same state table
    old_ext = logic.ext.ShowExt
    logic.par.reinitextensions.pulse()
    new_ext = logic.ext.ShowExt
    res['reinit_swaps_instance'] = new_ext is not old_ext
    state_before = logic.State
    pending_before = len(runs)
    old_ext.Tick()
    res['zombie_tick_dies'] = (len(runs) == pending_before
                               and logic.State == state_before)

    errs = []
    def walk(o):
        for c in o.children:
            if c.name == 'td_run':
                continue
            try:
                e = c.errors(recurse=False)
            except Exception:
                e = ''
            if e:
                errs.append([c.path, e])
            walk(c)
    walk(op('/project1'))
    res['node_errors'] = errs
    json.dump(res, open(OUT, 'w'), indent=1, default=str)
