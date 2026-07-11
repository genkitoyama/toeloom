def run(OUT):
    import json
    res, base = {}, '/project1/statecross'
    logic = op(base + '/logic')
    vm = op(base + '/signals/val')
    btns = op(base + '/commands/btns')

    # Model: initial state
    res['num_states'] = logic.NumStates
    res['state_initial'] = logic.State
    res['deck_a_video'] = logic.DeckA
    res['cross_initial'] = round(logic.Cross, 3)
    res['state_name'] = logic.StateName

    # use case: advance (button/timer both end up here)
    logic.Next()
    res['state_after_next'] = logic.State
    res['name_after_next'] = logic.StateName
    res['inactive_deck_loaded'] = logic.DeckB     # deck B got state 1's video
    res['cross_in_range'] = 0.0 <= logic.Cross <= 1.0

    logic.Next()
    res['state_2'] = logic.State
    res['deck_a_reloaded'] = logic.DeckA          # back to deck A, video 2
    logic.Next()
    res['loop_back_to_0'] = logic.State           # 3 states -> loops to 0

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
    for i in range(3):
        m = op(base + '/screen/mv%d' % i)
        res['mv%d_file_ok' % i] = bool(m.par.file.eval()) and not m.errors(recurse=False)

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
