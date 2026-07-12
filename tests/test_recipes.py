"""Unit tests for recipes.py -- lock the gotchas that the builders encode.
Pure Python -- no TouchDesigner needed.
"""


import unittest

from toeloom import recipes as R


class TestInstancing(unittest.TestCase):
    def test_master_toggle_is_instancing(self):
        p = R.instancing("instIn")
        self.assertEqual(p["instancing"], 1)            # master toggle, NOT instanceactive
        self.assertNotIn("instanceactive", p)
        self.assertEqual(p["instanceop"], "instIn")
        self.assertEqual((p["instancetx"], p["instancety"], p["instancetz"]), ("tx", "ty", "tz"))

    def test_color_op_adds_per_instance_color(self):
        p = R.instancing("instIn", color_op="colIn")
        self.assertEqual(p["instancecolorop"], "colIn")
        self.assertEqual(p["instancecolormode"], "replace")
        self.assertEqual((p["instancer"], p["instanceg"], p["instanceb"]), ("tx", "ty", "tz"))

    def test_geo_instanced_has_render_flag_and_material(self):
        geo = R.geo_instanced("geo", "instIn",
                              shape={"node": "sph", "type": "SOP:sphere"},
                              material={"node": "look", "type": "MAT:pbr"})
        self.assertEqual(geo["type"], "COMP:geo")
        self.assertTrue(geo["flags"]["render"])         # geo COMP needs render flag
        self.assertEqual(geo["params"]["material"], "./look")   # own child -> './'
        self.assertEqual(geo["params"]["instancing"], 1)        # master toggle on
        sph = [c for c in geo["children"] if c["node"] == "sph"][0]
        self.assertTrue(sph["flags"]["render"])         # renderable SOP

    def test_geo_instanced_scale_and_color_op(self):
        geo = R.geo_instanced("geo", "instIn", color_op="colIn", scale_op="scaleIn")
        p = geo["params"]
        self.assertEqual(p["instancecolorop"], "colIn")
        self.assertEqual(p["instancesop"], "scaleIn")           # scale_op wired
        self.assertEqual((p["instancesx"], p["instancesy"], p["instancesz"]), ("tx", "ty", "tz"))


class TestFeedbackTrail(unittest.TestCase):
    def test_breaks_loop_via_top_param(self):
        nodes = R.feedback_trail("base", decay="op('ctrl')['Trail']")
        by = {n["node"]: n for n in nodes}
        self.assertEqual(by["fb"]["inputs"]["0"], "base")        # input = loop-external source
        self.assertEqual(by["fb"]["params"]["top"], "trailNull")  # top = loop target (breaks cook loop)
        self.assertEqual(by["trail"]["params"]["operand"], "maximum")  # bounded, not add/over
        self.assertEqual(by["trail"]["inputs"], {"0": "base", "1": "decay"})
        self.assertEqual(by["decay"]["params"]["brightness1"]["expr"], "op('ctrl')['Trail']")


class TestRefsLocal(unittest.TestCase):
    def test_local_ctrl_is_parameter_chop(self):
        c = R.local_ctrl()
        self.assertEqual(c["type"], "CHOP:par")
        self.assertEqual(c["params"]["ops"], "../control")
        self.assertEqual(c["params"]["custom"], 1)

    def test_control_panel_has_cparm_and_mirror(self):
        cp = R.control_panel("control", [{"name": "Spread", "type": "Float", "default": 5}])
        self.assertIn("cparm_spec", cp)
        self.assertEqual(cp["children"][0]["type"], "CHOP:par")
        # ops='.' watched the mirror CHOP itself (latent bug inherited from the
        # predecessor repo, exposed by the first real verify of this pattern)
        self.assertEqual(cp["children"][0]["params"]["ops"], "../control")

    def test_outputs_are_out_ops_not_null(self):
        self.assertEqual(R.out_chop("o", "x")["type"], "CHOP:out")   # comp_inputs source needs Out op
        self.assertEqual(R.out_top("o", "x")["type"], "TOP:out")

    def test_render_top_local_names(self):
        r = R.render_top(camera="cam", geometry="geo core", lights="key fill rim")
        self.assertEqual(r["params"]["camera"], "cam")              # local name (render co-located)
        self.assertEqual(r["params"]["bgcolora"], 0)               # transparent for compositing

    def test_tile_defaults_to_none(self):
        # auto-layout (layout.py) is the default; a fixed tile is opt-in only.
        self.assertNotIn("tile", R.out_chop("o", "x"))
        self.assertNotIn("tile", R.local_ctrl())
        self.assertNotIn("tile", R.control_panel("c", []))
        self.assertNotIn("tile", R.render_top())
        self.assertNotIn("tile", R.geo_instanced("g", "inst"))
        self.assertIn("tile", R.out_chop("o", "x", tile=(540, 0)))  # explicit override still works


class TestBeatNovelty(unittest.TestCase):
    def test_all_top_novelty_core(self):
        # time-evolving CHOPs (lag/trigger) do not advance headlessly (checklist 27),
        # so baseline+diff must be TOPs: chopto -> feedback EMA -> subtract.
        b = R.beat_novelty("beat")
        by = {c["node"]: c for c in b["children"]}
        self.assertEqual(by["cur"]["type"], "TOP:chopto")
        self.assertEqual((by["cur"]["params"]["resolutionw"], by["cur"]["params"]["resolutionh"]), (1, 1))
        # mono grays out the downstream mix -> rgba pinned + R->RGB broadcast
        self.assertEqual(by["cur"]["params"]["format"], "rgba8fixed")
        self.assertEqual(by["curRgb"]["params"]["outputgreenchan"], "red")
        self.assertEqual(by["nov"]["inputs"]["0"], "curRgb")
        self.assertEqual(by["bfb"]["params"]["top"], "baseNull")      # feedback loop broken correctly
        self.assertEqual(by["nov"]["params"]["operand"], "subtract")
        self.assertEqual(by["beatNov"]["type"], "TOP:out")            # published as a TOP out

    def test_raw_energy_not_clamped_band(self):
        # clamped audio_bands output flattens at 1.0 and erases beats -- the recipe
        # cuts its own band from the raw spectrum instead.
        b = R.beat_novelty("beat", band=(0.0, 0.05), gain=40)
        by = {c["node"]: c for c in b["children"]}
        self.assertEqual(by["specIn"]["type"], "CHOP:in")
        self.assertEqual((by["low"]["params"]["start"], by["low"]["params"]["end"]), (0.0, 0.05))
        self.assertNotIn("lim_", "".join(by))                         # no clamp in this chain
        self.assertEqual(by["gain"]["params"]["gain"], 40)            # kept in 0..1 for 8bit TOPs

    def test_ema_weights_sum_to_one(self):
        b = R.beat_novelty("beat", ema_new=0.2)
        by = {c["node"]: c for c in b["children"]}
        self.assertAlmostEqual(by["wNew"]["params"]["brightness1"] + by["wOld"]["params"]["brightness1"], 1.0)


class TestOrbitCam(unittest.TestCase):
    def test_target_is_null_comp(self):
        t = R.orbit_target()
        self.assertEqual(t["type"], "COMP:null")

    def test_cam_moves_via_tx_tz_not_just_ry(self):
        # real bug (found via td_snap on all 3 examples): a fixed tz/ty camera
        # that only rotates `ry` in place loses the subject for most of the
        # "orbit" -- tx/tz must actually move.
        c = R.orbit_cam(radius=8, height=1)
        self.assertNotIn("ry", c["params"])              # no manual yaw calc
        self.assertIn("math.sin", c["params"]["tx"]["expr"])
        self.assertIn("math.cos", c["params"]["tz"]["expr"])
        self.assertEqual(c["params"]["ty"], 1)

    def test_lookat_points_at_target(self):
        c = R.orbit_cam(target="orbit_target")
        self.assertEqual(c["params"]["lookat"], "orbit_target")

    def test_spin_expr_is_customizable(self):
        c = R.orbit_cam(spin="5")
        self.assertIn("(5)", c["params"]["tx"]["expr"])


class TestAudioBands(unittest.TestCase):
    def test_spectrum_bins_are_pinned(self):
        a = R.audio_bands("audio")
        by = {c["node"]: c for c in a["children"]}
        # audiospect default is 22050 samples -> must pin via setmanually+outlength
        self.assertEqual(by["spec"]["params"]["outputmenu"], "setmanually")
        self.assertEqual(by["spec"]["params"]["outlength"], 1024)

    def test_band_chain_and_outputs(self):
        a = R.audio_bands("audio", bands=[("bLow", 0.0, 0.02, 400)])
        by = {c["node"]: c for c in a["children"]}
        self.assertEqual(by["trim_bLow"]["params"]["startunit"], "fraction")
        self.assertEqual(by["ana_bLow"]["params"]["function"], "rmspower")
        for out in ("specOut", "bLow", "bLvl"):                    # published as Out ops
            self.assertEqual(by[out]["type"], "CHOP:out")

    def test_bands_are_clamped_by_default(self):
        # real-world bug (found via td_snap on vj100): rmspower*gain has no
        # ceiling and overshoots 1.0 within seconds of real audio, blowing
        # consumer expressions (base + band*k) out to solid white.
        a = R.audio_bands("audio", bands=[("bLow", 0.0, 0.02, 400)])
        by = {c["node"]: c for c in a["children"]}
        self.assertEqual(by["lim_bLow"]["type"], "CHOP:limit")
        self.assertEqual(by["lim_bLow"]["params"]["type"], "clamp")
        self.assertEqual(by["lim_bLow"]["inputs"]["0"], "g_bLow")
        self.assertEqual(by["bLow"]["inputs"]["0"], "lim_bLow")     # out_chop reads the clamped node
        self.assertEqual(by["lim_bLvl"]["type"], "CHOP:limit")
        self.assertEqual(by["bLvl"]["inputs"]["0"], "lim_bLvl")

    def test_clamp_none_restores_old_unclamped_behavior(self):
        a = R.audio_bands("audio", bands=[("bLow", 0.0, 0.02, 400)], clamp=None)
        by = {c["node"]: c for c in a["children"]}
        self.assertNotIn("lim_bLow", by)
        self.assertEqual(by["bLow"]["inputs"]["0"], "g_bLow")

    def test_custom_clamp_range(self):
        a = R.audio_bands("audio", bands=[("bLow", 0.0, 0.02, 400)], clamp=(0, 2))
        by = {c["node"]: c for c in a["children"]}
        self.assertEqual((by["lim_bLow"]["params"]["min"], by["lim_bLow"]["params"]["max"]), (0, 2))

    def test_tiles_left_to_auto_layout(self):
        a = R.audio_bands("audio")
        self.assertNotIn("tile", a)
        for c in a["children"]:
            self.assertNotIn("tile", c)


class TestMovieIn(unittest.TestCase):
    def test_locked_playmode_by_default(self):
        # real bug (found via td_snap f30 vs f150 identical): 'sequential' is
        # wall-clock driven and does NOT advance headless/non-realtime. 'locked'
        # follows the timeline -- advances headless AND is deterministic.
        m = R.movie_in("mov")
        self.assertEqual(m["type"], "TOP:moviefilein")
        self.assertEqual(m["params"]["playmode"], "locked")
        self.assertIn("installFolder", m["params"]["file"]["expr"])  # default = sample MOVIE, not the still-image default

    def test_sequential_optin_sets_play(self):
        m = R.movie_in("mov", playmode="sequential")
        self.assertEqual(m["params"]["play"], 1)


class TestOscMidiIn(unittest.TestCase):
    def test_osc_port_and_scope(self):
        o = R.osc_in("osc", port=7788, scope="/vj/*")
        self.assertEqual(o["type"], "CHOP:oscin")
        self.assertEqual(o["params"]["port"], 7788)
        self.assertEqual(o["params"]["oscaddressscope"], "/vj/*")

    def test_midi_simplified(self):
        m = R.midi_in()
        self.assertEqual(m["type"], "CHOP:midiin")
        self.assertEqual(m["params"]["simplified"], 1)


class TestGlslTop(unittest.TestCase):
    def test_shader_lives_in_text_dat(self):
        dat, top = R.glsl_top("shader")
        self.assertEqual(dat["type"], "DAT:text")
        self.assertIn("fragColor", dat["code"])              # body starts at `out vec4 fragColor;`
        self.assertEqual(top["params"]["pixeldat"], "shader_px")

    def test_no_input_needs_custom_resolution(self):
        # a generator TOP with no input needs outputresolution='custom' (default collapses to 256x256)
        _, top = R.glsl_top("shader", w=640, h=360)
        self.assertEqual(top["params"]["outputresolution"], "custom")
        self.assertEqual((top["params"]["resolutionw"], top["params"]["resolutionh"]), (640, 360))

    def test_with_input_uses_input_resolution(self):
        _, top = R.glsl_top("shader", inputs={"0": "src"})
        self.assertEqual(top["inputs"], {"0": "src"})
        self.assertNotIn("outputresolution", top["params"])


class TestTextTop(unittest.TestCase):
    def test_custom_resolution_required(self):
        t = R.text_top("label", text="X", w=640, h=360)
        self.assertEqual(t["params"]["outputresolution"], "custom")
        self.assertEqual(t["params"]["text"], "X")

    def test_bg_transparent_by_default_opaque_optin(self):
        t = R.text_top("label")
        self.assertNotIn("bgalpha", t["params"])             # bgalpha stays at its transparent default
        t2 = R.text_top("label", bg=(0, 0, 0.3))
        self.assertEqual(t2["params"]["bgalpha"], 1)
        self.assertEqual(t2["params"]["bgcolorb"], 0.3)


class TestAbDeck(unittest.TestCase):
    def test_two_switches_and_cross(self):
        nodes = R.ab_deck("xfade", sources=["a", "b", "c"], index_a=0, index_b=2, cross=0.25)
        by = {n["node"]: n for n in nodes}
        self.assertEqual(by["deckA"]["type"], "TOP:switch")
        self.assertEqual(by["deckA"]["inputs"], {"0": "a", "1": "b", "2": "c"})
        self.assertEqual(by["deckB"]["params"]["index"], 2)
        self.assertEqual(by["xfade"]["type"], "TOP:cross")
        self.assertEqual(by["xfade"]["inputs"], {"0": "deckA", "1": "deckB"})
        self.assertEqual(by["xfade"]["params"]["cross"], 0.25)
        self.assertEqual(by["xfadeNull"]["type"], "TOP:null")

    def test_exprs_allowed(self):
        nodes = R.ab_deck("xfade", sources=["a", "b"], cross="op('ctrl')['Cross']")
        by = {n["node"]: n for n in nodes}
        self.assertEqual(by["xfade"]["params"]["cross"]["expr"], "op('ctrl')['Cross']")

    def test_needs_two_sources(self):
        with self.assertRaises(ValueError):
            R.ab_deck("xfade", sources=["only"])


class TestNewRecipesTileNone(unittest.TestCase):
    def test_tile_defaults_to_none(self):
        # every recipe defaults tile to None (auto-layout) — regression guard for a real bug
        self.assertNotIn("tile", R.movie_in())
        self.assertNotIn("tile", R.osc_in())
        self.assertNotIn("tile", R.midi_in())
        self.assertNotIn("tile", R.text_top())
        for n in R.glsl_top("s"):
            self.assertNotIn("tile", n)
        for n in R.ab_deck("x", sources=["a", "b"]):
            self.assertNotIn("tile", n)


if __name__ == "__main__":
    unittest.main()

class TestMvvmRecipes(unittest.TestCase):
    def test_logic_comp_promotes_extension(self):
        m = R.logic_comp("logic", "ShowExt", "class ShowExt:\n\tpass\n",
                         state_rows=[["cue", "0"]])
        self.assertEqual(m["extensions"][0]["object"],
                         "op('./ShowExt').module.ShowExt(me)")
        self.assertTrue(m["extensions"][0]["promote"])
        by = {c["node"]: c for c in m["children"]}
        self.assertEqual(by["ShowExt"]["type"], "DAT:text")
        self.assertEqual(by["state"]["table_spec"]["rows"], [["cue", "0"]])

    def test_logic_comp_external_py(self):
        m = R.logic_comp("logic", "ShowExt", "class ShowExt:\n\tpass\n",
                         external="show_ext.py")
        by = {c["node"]: c for c in m["children"]}
        self.assertEqual(by["ShowExt"]["external"], "show_ext.py")

    def test_command_buttons_uses_parchop_not_parexec(self):
        # parexec never dispatches onPulse for custom buttons (live finding);
        # the working pattern is CHOP:par + DAT:chopexec
        c = R.command_buttons("commands", ["Fire", "Reset"], target="../logic")
        by = {k["node"]: k for k in c["children"]}
        self.assertEqual(by["btns"]["type"], "CHOP:par")
        # ops='.' is the CHOP itself (zero channels, probed live); the parent
        # COMP is '../<name>'
        self.assertEqual(by["btns"]["params"]["ops"], "../commands")
        self.assertEqual(by["btns"]["params"]["parameters"], "Fire Reset")
        self.assertEqual(by["dispatch"]["type"], "DAT:chopexec")
        self.assertEqual(by["dispatch"]["params"]["offtoon"], 1)
        # valuechange defaults ON and errors at runtime without its callback
        self.assertEqual(by["dispatch"]["params"]["valuechange"], 0)
        names = [p["name"] for p in c["cparm_spec"]["params"]]
        self.assertEqual(names, ["Fire", "Reset"])

    def test_command_buttons_stubs_all_callbacks(self):
        c = R.command_buttons("commands", ["Fire"])
        code = {k["node"]: k for k in c["children"]}["dispatch"]["code"]
        for cb in ("onOffToOn", "onOnToOff", "onWhileOn", "onWhileOff", "onValueChange"):
            self.assertIn(cb, code)
        self.assertIn("getattr(op('../logic'), channel.name)()", code)

    def test_command_buttons_rejects_bad_cparm_names(self):
        with self.assertRaises(ValueError):
            R.command_buttons("commands", ["fireNow"])     # no leading capital
        with self.assertRaises(ValueError):
            R.command_buttons("commands", ["FireNow"])     # inner capital


class TestMvvmCompose(unittest.TestCase):
    """mvvm_compose = the house rules as code: one-row flow order, role
    colors, per-module Annotate boxes, overview header."""

    def _spec(self):
        model = R.logic_comp("logic", "E", "class E:\n\tpass\n")
        model["note"] = "model body"
        cmd = R.command_buttons("commands", ["Go"])
        cmd["note"] = "command body"
        vm = R.control_panel("control", [])
        vm["title"] = "VM: knobs"
        vm["note"] = "vm body"
        view = {"node": "screen", "type": "COMP:base", "note": "binds only",
                "children": [{"node": "out1", "type": "TOP:out"}]}
        return R.mvvm_compose("show", model=model, commands=cmd,
                              viewmodels=[vm], views=[view],
                              exports=["screen/out1"],
                              overview=("show", "overview body"))

    def test_one_row_flow_order(self):
        by = {c["node"]: c for c in self._spec()["add"][0]["children"]}
        self.assertEqual([by[n]["tile"] for n in ("commands", "logic", "control", "screen")],
                         [[0, 0], [350, 0], [700, 0], [1050, 0]])
        self.assertEqual(by["out1"]["tile"], [1400, 0])   # export out after the row

    def test_role_colors_applied(self):
        by = {c["node"]: c for c in self._spec()["add"][0]["children"]}
        self.assertEqual(by["commands"]["color"], list(R.MVVM_COLORS["command"]))
        self.assertEqual(by["logic"]["color"], list(R.MVVM_COLORS["model"]))
        self.assertEqual(by["control"]["color"], list(R.MVVM_COLORS["viewmodel"]))
        self.assertEqual(by["screen"]["color"], list(R.MVVM_COLORS["view"]))

    def test_annotate_boxes_and_titles(self):
        by = {c["node"]: c for c in self._spec()["add"][0]["children"]}
        self.assertEqual(by["note_commands"]["params"]["Titletext"], "Command")
        self.assertEqual(by["note_logic"]["params"]["Titletext"], "Model")
        self.assertEqual(by["note_control"]["params"]["Titletext"], "VM: knobs")
        self.assertEqual(by["note_screen"]["params"]["Titletext"], "View")
        self.assertEqual(by["note_logic"]["params"]["Bodytext"], "model body")
        self.assertEqual(by["note_overview"]["params"]["Bodytext"], "overview body")
        # box wraps its module: text top, node in the bottom area
        self.assertEqual(by["note_logic"]["tile"], [315, -30, 220, 310])

    def test_title_key_is_consumed_and_spec_lints_clean(self):
        from toeloom import spec as S
        spec = self._spec()
        self.assertNotIn("title", str(spec["add"][0]["children"]))
        errs = S.errors(S.lint(spec))
        self.assertEqual(errs, [], S.format_issues(errs))


class TestExtensionSkeleton(unittest.TestCase):
    """extension_skeleton + heartbeat = code principle 1 as code: time
    belongs to ops, the extension never run()-reschedules itself."""

    def test_parses_and_substitutes_class_name(self):
        import ast
        src = R.extension_skeleton("CueExt")
        ast.parse(src)
        self.assertIn("class CueExt:", src)

    def test_never_self_schedules(self):
        # the old pattern (run("args[0].Tick()", self, ...)) multiplied
        # heartbeats on every re-init — the skeleton must not contain it
        src = R.extension_skeleton("E")
        self.assertNotIn("run(", src)
        self.assertIn("def Tick(self):", src)

    def test_no_tick_variant_is_minimal(self):
        import ast
        src = R.extension_skeleton("E", tick=False)
        ast.parse(src)
        self.assertNotIn("Tick", src)
        self.assertIn("self.ownerComp = o", src)


class TestHeartbeat(unittest.TestCase):
    def test_op_driven_execute_dat(self):
        hb = R.heartbeat(every=30)
        self.assertEqual(hb["type"], "DAT:execute")
        self.assertEqual(hb["params"]["framestart"], 1)   # default OFF (checklist 6)
        self.assertEqual(hb["params"]["active"], 1)
        self.assertIn("if int(frame) % 30:", hb["code"])
        self.assertIn("op('..').Tick()", hb["code"])

    def test_all_callback_stubs_present(self):
        code = R.heartbeat()["code"]
        for cb in ("onStart", "onCreate", "onExit", "onFrameEnd", "onPlayStateChange"):
            self.assertIn(cb, code)               # missing stub = runtime error

    def test_custom_method_and_cadence(self):
        hb = R.heartbeat(method="Advance", every=60, target="../logic")
        self.assertIn("if int(frame) % 60:", hb["code"])
        self.assertIn("op('../logic').Advance()", hb["code"])

    def test_logic_comp_heartbeat_child(self):
        m = R.logic_comp("logic", "E", "class E:\n\tpass\n", heartbeat_every=30)
        by = {c["node"]: c for c in m["children"]}
        self.assertIn("tick", by)
        self.assertEqual(by["tick"]["type"], "DAT:execute")

    def test_logic_comp_without_heartbeat_unchanged(self):
        m = R.logic_comp("logic", "E", "class E:\n\tpass\n")
        self.assertNotIn("tick", {c["node"] for c in m["children"]})
