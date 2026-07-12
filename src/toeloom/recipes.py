"""Verified building blocks — TD patterns that assemble correctly, with every
known trap encoded in code so it can't be re-made by hand.

Each function returns a spec node dict (or a list of them). All of these were
debugged against a real TD engine; the docstrings record WHY each non-obvious
parameter is what it is. Reach for these before hand-writing raw nodes.

Boundary principle: **never scatter cross-hierarchy references.** Pull a value
to the local network first, then reference it locally:
  - control values : local_ctrl() pulls a control COMP's custom params into
                     THIS network as a Parameter CHOP -> op('ctrl')['Spread']
  - data / images  : module->module goes through compose() wires (comp_inputs);
                     publish outputs with out_top()/out_chop()
  - 3D scene graph : co-locate the Render TOP with the scene and use local
                     names (render_top(camera='cam', ...))

tile: every function defaults tile to **None** = leave placement to the
auto-layout (build_toe applies it). Pass an explicit tuple only when a fixed
position matters.
"""
from . import compose as compose_mod


def _tiled(d, tile):
    if tile is not None:
        d["tile"] = list(tile)
    return d


# ---------------------------------------------------------------- control pull
def local_ctrl(target="../control", node="ctrl", tile=None):
    """Parameter CHOP pulling a control COMP's custom params into THIS network
    as channels; reference them LOCALLY as op('ctrl')['Spread'].
    (A Select CHOP has no `chop` path param — CHOPs can't be pulled by path;
    it's either a wire or this Parameter CHOP.)"""
    return _tiled({"node": node, "type": "CHOP:par",
                   "params": {"ops": target, "custom": 1, "builtin": 0},
                   "role": "pull control values locally (op('%s')[...])" % node}, tile)


def control_panel(node, params, page="Control", tile=None):
    """Control-panel COMP with custom params (+ a Parameter CHOP mirror for
    inspection). Consumers pull from here via local_ctrl(). `params` is a
    list of cparm dicts (see sidecar.py).

    Encoded trap (probed live): for a child watching its OWN parent COMP,
    `ops="."` silently watches the Parameter CHOP itself (zero channels) —
    '.' means the op, not the container. Use '../<parent name>' (both TD and
    spec.lint resolve it to the same node; bare '..' works in TD but lint
    reads it differently)."""
    bare = str(node).strip("/").split("/")[-1]
    return _tiled({"node": node, "type": "COMP:base",
                   "cparm_spec": {"page": page, "params": params},
                   "color": list(MVVM_COLORS["viewmodel"]),
                   "role": "control panel (cparm home)",
                   "children": [{"node": "cpout", "type": "CHOP:par", "tile": [0, 0],
                                 "params": {"ops": "../" + bare, "custom": 1, "builtin": 0},
                                 "role": "mirror own cparms as channels (inspection)"}]}, tile)


# ---------------------------------------------------------------- MVVM color rule
# One palette for both the COMP node color and its Annotate region box, so a
# network reads by role at a glance. Applied by default by the MVVM recipes;
# View modules (free-form dicts) set "color": MVVM_COLORS["view"] themselves.
MVVM_COLORS = {
    "model": (0.25, 0.42, 0.72),        # blue
    "command": (0.72, 0.35, 0.30),      # red
    "viewmodel": (0.32, 0.60, 0.38),    # green
    "view": (0.80, 0.52, 0.24),         # orange
}


# ---------------------------------------------------------------- network annotation
def annotate(node, title, body="", tile=(0, 0, 400, 200), color=None):
    """A network comment box (Annotate COMP) — the floating, resizable,
    titled box you place ON the network canvas to document a region.

    Encoded traps (all probed live):
      - an Annotate is a full panel COMP with ~70 internal files — it cannot
        be synthesized from grammar. This recipe GRAFTS a TD-authored
        template subtree (packaged with toeloom) and edits only the root's
        params, which is where the text lives in plain `.parm` lines
        (`Titletext`/`Bodytext` — capitalized built-in custom pars; the
        binary .cparm only holds their definitions, identical per instance).
      - non-ASCII text needs the UTF-8 BOM value convention (handled by the
        param encoder — Japanese titles/bodies are fine).
      - tile is (x, y, w, h): the box's position AND size on the canvas.
        `encloseops` defaults on, so ops inside the box move with it.
    color: (r, g, b) 0..1 — tints the box (node color; the template's
    Backcolor params follow it)."""
    # .parm is line-based: a literal newline in a constant breaks the file
    # (TD's own help: "Use an expression for newlines"). Collapse to spaces
    # and let Bodywordwrap (default on) handle the display.
    body = " ".join(str(body).split("\n"))
    d = {"node": node, "type": "COMP:annotate", "graft": "@annotate",
         "tile": list(tile),
         "params": {"Titletext": title, "Bodytext": body}}
    if color:
        d["color"] = list(color)
    return d          # no role: it would become an op comment under the box


# ---------------------------------------------------------------- MVVM: compose (house rules)
def mvvm_compose(name, model, views, commands=None, viewmodels=None,
                 wires=None, exports=None, base="project1", overview=None,
                 x_step=350, box=(220, 310)):
    """Compose an MVVM show following the house rules, so every generated
    .toe reads the same way:

      - modules hand-tiled in ONE ROW in MVVM flow order:
        Command -> Model -> ViewModel(s) -> View(s) -> exported outs
      - role colors (MVVM_COLORS) on each module COMP
      - an Annotate region box per module (text on top, node in the bottom
        area — nothing overlaps) in the same role color
      - an overview header box above the row

    Per-module text: set `note` (the box body; Japanese fine) and optionally
    `title` (box title; defaults to the role label, or 'Role: name' when a
    role has several modules). `title` is consumed here — it is not a spec
    key. overview: (title, body) for the header box.

    wires/exports/base pass through to compose()."""
    groups = []
    if commands is not None:
        groups.append(("command", "Command", [commands]))
    groups.append(("model", "Model", [model]))
    groups.append(("viewmodel", "ViewModel", list(viewmodels or [])))
    groups.append(("view", "View", list(views)))

    ordered, meta = [], []
    for role, label, mods in groups:
        multi = len(mods) > 1
        for m in mods:
            bare = str(m["node"]).strip("/").split("/")[-1]
            default_title = "%s: %s" % (label, bare) if multi else label
            title = m.pop("title", default_title)
            body = m.get("note") or m.get("role") or ""
            m.setdefault("color", list(MVVM_COLORS[role]))
            m["tile"] = [len(ordered) * x_step, 0]
            ordered.append(m)
            meta.append((bare, role, title, body))

    spec = compose_mod.compose(name, ordered, base=base, wires=wires, exports=exports)
    show = spec["add"][0]
    n = len(ordered)
    module_names = {bare for bare, _, _, _ in meta}
    outs = [c for c in show["children"]
            if c.get("type") == "TOP:out" and c["node"] not in module_names]
    for j, o in enumerate(outs):                # compose's default sits mid-row
        o["tile"] = [n * x_step, -j * 150]

    bw, bh = box
    for i, (bare, role, title, body) in enumerate(meta):
        show["children"].append(annotate(
            "note_" + bare, title, body,
            tile=(i * x_step - 35, -30, bw, bh), color=MVVM_COLORS[role]))

    o_title, o_body = overview if overview else (name, "")
    width = n * x_step + 130 + 70
    show["children"].append(annotate(
        "note_overview", o_title, o_body,
        tile=(-35, bh + 20, width, 130), color=(0.45, 0.45, 0.5)))
    return spec


# ---------------------------------------------------------------- code principles
def heartbeat(node="tick", method="Tick", every=30, target="..", tile=None):
    """Op-driven periodic caller: an Execute DAT firing op(target).<method>()
    every N frames — THE way to give an Extension periodic work (code
    principle 1: time belongs to ops; the extension never run()-reschedules
    itself. Self-scheduling multiplies on re-init: the orphaned instance
    keeps its own chain alive, mutating the SAME shared tables N times too
    fast — measured live before this recipe replaced the pattern).

    Op-driven, the CURRENT extension is looked up on every call, so re-init
    is safe by construction — no generation guard needed in the class.

    Probed facts baked in:
      - onFrameStart fires headless in non-realtime (94 calls / 90 frames)
        => auto-advance is visible in snaps.
      - even a frames=0 verify cooks a handful of frames during startup
        (~4 measured) => keep <method> cheap and time-guarded, not
        call-counted.
    Encoded traps: `framestart` defaults OFF; unused-callback stubs
    (checklist 6)."""
    stubs = "\n".join("def %s(%s): return" % (n, a) for n, a in [
        ("onStart", ""), ("onCreate", ""), ("onExit", ""),
        ("onFrameEnd", "frame"), ("onPlayStateChange", "state")])
    code = ("def onFrameStart(frame):\n"
            "\tif int(frame) %% %d:\n"
            "\t\treturn\n"
            "\top(%r).%s()\n\n" % (every, target, method)) + stubs + "\n"
    return _tiled({"node": node, "type": "DAT:execute",
                   "params": {"active": 1, "framestart": 1},
                   "code": code,
                   "role": "heartbeat: op('%s').%s() every %d frames (op-driven, "
                           "re-init safe)" % (target, method, every)}, tile)


def extension_skeleton(class_name, tick=True):
    """Canonical starting point for Model Extension code (returns source to
    grow from / write to the `external` .py). Encodes the code principles
    (full text in the td-tool skill):

      1. state in ops, computation in Python, TIME in ops — the class never
         run()-reschedules itself; periodic work is a plain Tick() method
         driven by ``heartbeat()`` (or logic_comp(heartbeat=N)). Instance
         attributes are transient caches (they reset on re-init); durable
         state lives in a Table DAT.
      2. total at the boundary, fail-fast inside — pull-path APIs
         (properties / methods called from exprs every cook) return defaults
         for out-of-range input (an exception becomes a node error on every
         consumer); event-path commands clamp their inputs but may raise on
         programmer error; private helpers raise freely.
    """
    doc = ('\t"""Model: <one line on the domain>. Promoted methods are the\n'
           "\tuse cases; durable state lives in the `state` table (instance\n"
           '\tattributes reset when the extension re-initializes)."""\n')
    head = ("class %s:\n" % class_name) + doc + "\n"
    body = ("\tdef __init__(self, o):\n"
            "\t\tself.ownerComp = o\n")
    if tick:
        body += (
            "\n"
            "\tdef Tick(self):\n"
            "\t\t# periodic work (driven by the heartbeat DAT -- this class\n"
            "\t\t# never schedules itself; see the td-tool code principles)\n"
            "\t\tpass\n")
    return head + body


# ---------------------------------------------------------------- MVVM: model + commands
def logic_comp(node, class_name, code, external=None, state_rows=None,
               heartbeat_every=None, tile=None):
    """The MODEL of an MVVM-structured show: a COMP holding the domain logic
    as a promoted Extension class (+ an optional `state` Table DAT).

    MVVM mapping for TD (see the td-tool skill for the full picture):
      Model      = this COMP. Promoted methods (capitalized) are the use
                   cases; internal state lives in self / the state table.
                   It references NOTHING in the view modules.
      ViewModel  = a control_panel() (+ out_chop / 1x1 TOPs) exposing state
                   as bindable signals.
      View       = generator/mix/post modules that only BIND (local_ctrl,
                   wires, exprs) — they never call methods.
      Command    = command_buttons() (or OSC/MIDI -> chopexec) — the only
                   path from input back into the Model.

    `code` is the class body; big logic goes in `external` (a .py the DAT
    loads — testable without TD, which is the Clean-Architecture payoff:
    keep the pure logic TD-free and the TD-touching surface thin).
    Verification note: only promoted methods/properties are visible from
    outside (`op('logic').Tick()`); raw self attributes raise AttributeError."""
    dat = {"node": class_name, "type": "DAT:text", "code": code,
           "role": "extension class body (the domain logic)"}
    if external:
        dat["external"] = external
    kids = [dat]
    if state_rows is not None:
        kids.append({"node": "state", "type": "DAT:table",
                     "table_spec": {"rows": state_rows},
                     "role": "model state (persisted per save)"})
    if heartbeat_every:
        # code principle 1: time belongs to ops — the op drives Tick(), the
        # class never run()-reschedules itself (re-init safe by construction)
        kids.append(heartbeat(every=heartbeat_every))
    return _tiled({"node": node, "type": "COMP:base",
                   "extensions": [{"object": "op('./%s').module.%s(me)" % (class_name, class_name),
                                   "promote": True}],
                   "children": kids,
                   "color": list(MVVM_COLORS["model"]),
                   "role": "model: domain logic (promoted methods = use cases)"}, tile)


def command_buttons(node, buttons, target="../logic", page="Commands", tile=None):
    """MVVM COMMAND binding: custom Pulse buttons that dispatch to the Model's
    promoted methods. `buttons` = list of method names (each becomes a Pulse
    param calling `op(target).<Name>()`; names follow the cparm rule: leading
    capital, lowercase after). Encoded traps (all found live):
      - **DAT:parexec does NOT dispatch onPulse for custom buttons** (native
        or synthesized — the DAT type is the problem). The working pattern is
        CHOP:par (Pulse -> channel) + DAT:chopexec (onOffToOn -> method).
      - the Parameter CHOP watches its own parent COMP via
        **ops='../<name>'** — ops='.' is the CHOP itself (zero channels,
        probed live), and bare '..' resolves differently in TD vs lint.
      - chopexec's `valuechange` toggle defaults ON — an event toggle without
        its callback errors at runtime (invisible to load-verification), so
        it is forced off and every standard callback gets a stub.
      - the signal path IS headless-verifiable: `par.<Name>.pulse()` drives
        the CHOP channel 0->1 (only the final onOffToOn dispatch is GUI-only).
      - heavy I/O in a handler blocks the frame — defer with
        `run('...', delayFrames=N)` inside the method instead."""
    for b in buttons:
        if not (b[:1].isupper() and b[1:] == b[1:].lower()):
            raise ValueError("command_buttons: %r must be leading-capital, "
                             "lowercase after (TD rejects inner capitals)" % b)
    code = (
        "def onOffToOn(channel, sampleIndex, val, prev):\n"
        "\tgetattr(op(%r), channel.name)()\n"
        "\treturn\n\n"
        "def onWhileOn(channel, sampleIndex, val, prev):\n\treturn\n\n"
        "def onOnToOff(channel, sampleIndex, val, prev):\n\treturn\n\n"
        "def onWhileOff(channel, sampleIndex, val, prev):\n\treturn\n\n"
        "def onValueChange(channel, sampleIndex, val, prev):\n\treturn\n" % target)
    return _tiled({
        "node": node, "type": "COMP:base",
        "cparm_spec": {"page": page,
                       "params": [{"name": b, "type": "Pulse"} for b in buttons]},
        "color": list(MVVM_COLORS["command"]),
        "role": "commands: Pulse buttons -> Model methods (the only input->Model path)",
        "children": [
            {"node": "btns", "type": "CHOP:par",
             "params": {"ops": "../" + str(node).strip("/").split("/")[-1],
                        "parameters": " ".join(buttons),
                        "custom": 1, "builtin": 0},
             "role": "Pulse params as channels (headless-verifiable via .pulse())"},
            {"node": "dispatch", "type": "DAT:chopexec",
             "params": {"chop": "btns", "offtoon": 1, "valuechange": 0},
             "code": code,
             "role": "0->1 edge -> op(target).<ChannelName>() (stubs prevent runtime errors)"},
        ]}, tile)


# ---------------------------------------------------------------- instancing
def instancing(instanceop, color_op=None, scale_op=None, tx="tx", ty="ty", tz="tz"):
    """Geo COMP instancing params. Encoded traps:
      - the master toggle is **`instancing`=1** (NOT `instanceactive`, which
        selects a per-instance Active channel — a different thing entirely).
      - instanceop + instancetx/ty/tz are channel names; instancecountmode
        defaults to 'oplength' (= instance count follows instanceop's length).
      - color_op adds per-instance color (instancecolorop + r/g/b, replace).
    The node also needs flags={"render":True,"display":True}, a renderable
    SOP, and a material. Prefer LOCAL names for instanceop/color_op (CHOPs
    pulled into the same network)."""
    p = {"instancing": 1, "instanceop": instanceop,
         "instancetx": tx, "instancety": ty, "instancetz": tz}
    if color_op:
        p.update({"instancecolorop": color_op, "instancecolormode": "replace",
                  "instancer": tx, "instanceg": ty, "instanceb": tz})
    if scale_op:
        p.update({"instancesop": scale_op, "instancesx": tx, "instancesy": ty, "instancesz": tz})
    return p


def geo_instanced(node, instanceop, color_op=None, scale_op=None, shape=None, material=None, tile=None):
    """A complete instanced Geo COMP (render flag included — the synthesized
    default is OFF, which renders pitch black with zero errors). shape: child
    SOP dict (renderable flags auto-added); material: child MAT dict (own
    child => referenced as './name')."""
    kids = []
    if shape:
        s = dict(shape); s.setdefault("flags", {"render": True, "display": True})
        kids.append(s)
    if material:
        kids.append(material)
        material_name = material["node"]
    else:
        material_name = None
    params = instancing(instanceop, color_op=color_op, scale_op=scale_op)
    if material_name:
        params["material"] = "./" + material_name        # own child MAT is './'-local
    return _tiled({"node": node, "type": "COMP:geo",
                   "flags": {"render": True, "display": True}, "params": params,
                   "role": "instanced Geo (master=instancing; local refs)",
                   "children": kids}, tile)


# ---------------------------------------------------------------- feedback trail
def feedback_trail(source, decay=0.9, prefix="", tile_x=None):
    """Feedback-trail node group (fb/decay/trail/trailNull). Encoded traps:
      - the Feedback TOP's **wired input = the loop-EXTERNAL source** (it only
        provides resolution/initial value).
      - its **`top` param = trailNull** (the loop target; the one-frame delay
        is what breaks the cook-dependency loop). Wiring the input inside the
        loop instead warns about a cook loop AND drops resolution to 128x128.
      - compositing is **Composite operand='maximum'** (over drops alpha,
        add diverges; max stays bounded in [0,1] and decays cleanly).
    decay: number or expr string. source: sibling node name. prefix avoids
    name clashes. tile_x default None = auto-layout."""
    fb, dc, tr, tn = prefix + "fb", prefix + "decay", prefix + "trail", prefix + "trailNull"
    dval = decay if isinstance(decay, (int, float)) else {"expr": decay, "default": 0.9}
    nodes = [
        {"node": fb, "type": "TOP:feedback", "inputs": {"0": source},
         "params": {"top": tn},
         "role": "previous frame (input=external source, top=loop target)"},
        {"node": dc, "type": "TOP:level", "inputs": {"0": fb},
         "params": {"brightness1": dval}, "role": "trail decay"},
        {"node": tr, "type": "TOP:comp", "inputs": {"0": source, "1": dc},
         "params": {"operand": "maximum"}, "role": "brighter of new frame vs trail (bounded)"},
        {"node": tn, "type": "TOP:null", "inputs": {"0": tr},
         "role": "trail result (feedback reference point)"},
    ]
    if tile_x is not None:
        for n, t in zip(nodes, ([tile_x, -160], [tile_x + 180, -160],
                                [tile_x + 200, 0], [tile_x + 400, 0])):
            n["tile"] = t
    return nodes


# ---------------------------------------------------------------- orbit camera
def orbit_target(node="orbit_target", tile=None):
    """orbit_cam()'s look-at point: a Null COMP at the origin. Add it to the
    same network as the camera."""
    return _tiled({"node": node, "type": "COMP:null",
                   "role": "orbit camera look-at point (origin)"}, tile)


def orbit_cam(node="cam", target="orbit_target", radius=8, height=1,
              spin="op('ctrl')['Spin']", tile=None):
    """Orbit camera that ACTUALLY moves along the orbit (tx/tz driven by
    sin/cos; `math` is available in TD exprs) and tracks `target` via the
    Camera COMP's **lookat** (no hand-computed rx/ry; a higher `height`
    automatically becomes a look-down angle).

    Encoded trap (found on the live engine, three projects in a row): fixing
    tz/ty and spinning only `ry` is a HEAD-TURN, not an orbit — the camera
    barely moves, the subject enters the frame for only a slice of each
    revolution and the rest is pitch black. It looks fine on frame 1; only
    snapping LATE frames exposes it.

    target: put an orbit_target() in the same network (bare name = sibling)."""
    ang = "absTime.seconds*(%s)" % spin
    cam = {"node": node, "type": "COMP:cam", "params": {
        "tx": {"expr": "%s*math.sin(math.radians(%s))" % (radius, ang), "default": 0},
        "ty": height,
        "tz": {"expr": "%s*math.cos(math.radians(%s))" % (radius, ang), "default": radius},
        "lookat": target,
    }, "role": "orbit camera (lookat tracks target; tx/tz really move)"}
    return _tiled(cam, tile)


# ---------------------------------------------------------------- 3D render (co-located)
def render_top(node="rndr", camera="cam", geometry="geo", lights="", w=1280, h=720,
               alpha0=True, tile=None):
    """Render TOP. **Co-locate the Render with its scene** and reference
    camera/geometry/lights by LOCAL name ('cam', 'geo core', 'key fill rim';
    whitespace-separated multi-refs OK). alpha0=True (bgcolora=0) keeps the
    background transparent for downstream compositing."""
    p = {"camera": camera, "geometry": geometry, "resolutionw": w, "resolutionh": h}
    if lights:
        p["lights"] = lights
    if alpha0:
        p["bgcolora"] = 0
    return _tiled({"node": node, "type": "TOP:render", "params": p,
                   "role": "3D render (local-name refs)"}, tile)


# ---------------------------------------------------------------- COMP outputs (wire sources)
def out_top(node, src, tile=None):
    """A COMP's TOP output. A comp_inputs wire source must be an **Out op** —
    pointing at an internal Null silently doesn't connect."""
    return _tiled({"node": node, "type": "TOP:out", "inputs": {"0": src},
                   "role": "COMP TOP output (wire source)"}, tile)


def out_chop(node, src, tile=None):
    """A COMP's CHOP output. Same rule: publish through CHOP:out, not a Null."""
    return _tiled({"node": node, "type": "CHOP:out", "inputs": {"0": src},
                   "role": "COMP CHOP output (wire source)"}, tile)


# ---------------------------------------------------------------- audio (named bands)
_DEFAULT_BANDS = [("bLow", 0.00, 0.02, 400), ("bMid", 0.02, 0.12, 300),
                  ("bHi", 0.12, 0.40, 60), ("bAir", 0.40, 1.00, 150)]
TD_SAMPLE_AUDIO = ("app.installFolder + "
                   "'/Contents/Resources/tfs/Samples/Audio/"
                   "JeremyCaulfield_www.dumb-unit.com.mp3'")


def audio_bands(node, bands=None, file_expr=TD_SAMPLE_AUDIO, bins=1024,
                level_gain=40, clamp=(0, 1), playmode="locked", tile=None):
    """The audio "brain" COMP: splits audio into NAMED bands (rms energy) +
    spectrum + overall level, published via out_chop. Encoded traps:
      - audiospect defaults to 22050 samples (Nyquist). Pin the bin count via
        **setmanually+outlength** (band trims are fractional so they're
        unaffected, and chopto-to-image stays within resolution clamps).
      - band extraction = Trim with **startunit/endunit='fraction'**
        (frequency as a 0..1 fraction) + Analyze 'rmspower'.
      - **clamp after gain with CHOP:limit** (live-engine find: rmspower x a
        fixed gain has no ceiling; real audio exceeds 1.0 within seconds and
        every consumer written as `base + band*k` blows out to white).
      - publish through out_chop (wire sources must be Out ops). Consumers
        wire the band into a CHOP:in via compose() wires and reference it
        locally — no cross-hierarchy exprs.
      - **playmode defaults to 'locked'** (timeline-synced): TD's default
        'sequential' is wall-clock driven and does NOT advance headless /
        non-realtime (same frame => different image per run; goldens become
        impossible). 'locked' is deterministic and advances headless. Note:
        the default 600f timeline loops every 10s — pass
        playmode='sequential' explicitly for long live playback.
    bands: [(name, lo, hi, gain)] with lo/hi as spectrum fractions.
    clamp: (min, max) per band/level, or None to disable (legacy, discouraged).
    Published outputs: specOut (spectrum) / each band name / bLvl (level)."""
    bands = _DEFAULT_BANDS if bands is None else bands

    def _clamped(name, src):
        if clamp is None:
            return src, []
        lim = "lim_" + name
        return lim, [{"node": lim, "type": "CHOP:limit", "inputs": {"0": src},
                      "params": {"type": "clamp", "min": clamp[0], "max": clamp[1]},
                      "role": "clamp %s to [%s, %s] (unclamped overshoots 1.0 -> white-out)"
                      % (name, clamp[0], clamp[1])}]

    ain_params = {"file": {"expr": file_expr, "default": ""}, "playmode": playmode, "repeat": 1}
    if playmode == "sequential":
        ain_params["play"] = 1
    kids = [
        {"node": "ain", "type": "CHOP:audiofilein",
         "params": ain_params,
         "role": "audio source (default: TD sample track, timeline-synced)"},
        {"node": "spec", "type": "CHOP:audiospect", "inputs": {"0": "ain"},
         "params": {"outputmenu": "setmanually", "outlength": bins},
         "role": "frequency spectrum (%d bins)" % bins},
        out_chop("specOut", "spec", tile=None),
    ]
    for nm, lo, hi, gain in bands:
        gnode = "g_" + nm
        final, extra = _clamped(nm, gnode)
        kids += [
            {"node": "trim_" + nm, "type": "CHOP:trim", "inputs": {"0": "spec"},
             "params": {"relative": "abs", "startunit": "fraction", "endunit": "fraction",
                        "start": lo, "end": hi}, "role": "cut band %s's frequency range" % nm},
            {"node": "ana_" + nm, "type": "CHOP:analyze", "inputs": {"0": "trim_" + nm},
             "params": {"function": "rmspower"}, "role": "band %s energy (rms)" % nm},
            {"node": gnode, "type": "CHOP:math", "inputs": {"0": "ana_" + nm},
             "params": {"gain": gain}, "role": "sensitivity gain=%s" % gain},
            *extra,
            out_chop(nm, final, tile=None),
        ]
    lvl_final, lvl_extra = _clamped("bLvl", "g_lvl")
    kids += [
        {"node": "ana_lvl", "type": "CHOP:analyze", "inputs": {"0": "spec"},
         "params": {"function": "rmspower"}, "role": "overall level"},
        {"node": "g_lvl", "type": "CHOP:math", "inputs": {"0": "ana_lvl"},
         "params": {"gain": level_gain}, "role": "sensitivity gain"},
        *lvl_extra,
        out_chop("bLvl", lvl_final, tile=None),
    ]
    return _tiled({"node": node, "type": "COMP:base",
                   "role": "brain: audio -> named bands (clamped, out_chop-published)",
                   "children": kids}, tile)


def aud_in(node="aud", tile=None):
    """CHOP:in on the consumer side of audio_bands. Wire a band output here
    via compose() wires, then reference it locally as op('aud')[0]."""
    return _tiled({"node": node, "type": "CHOP:in",
                   "role": "band input (wired from audio)"}, tile)


# ---------------------------------------------------------------- video input
TD_SAMPLE_MOVIE = ("app.installFolder + "
                   "'/Contents/Resources/tfs/Samples/Map/Nature/Movie.1.mp4'")


def movie_in(node="mov", file_expr=TD_SAMPLE_MOVIE, speed=1, playmode="locked", tile=None):
    """Movie file input (default: a TD sample movie). Encoded traps (live):
      - moviefilein's default file is a STILL image ('$TT/Map/Banana.tif') —
        "I thought it was a movie" bugs. Always set an actual movie.
      - **the default playmode 'sequential' is wall-clock driven and stays on
        frame 1 headless / non-realtime** (found when snap f30/f150 came out
        byte-identical). Default here is 'locked' (timeline-synced): advances
        headless, and the same frame number always gives the same image
        (golden-friendly). Pass playmode='sequential' (play=1 is then set)
        only for independent-clock live playback."""
    p = {"file": {"expr": file_expr, "default": ""}, "playmode": playmode, "speed": speed}
    if playmode == "sequential":
        p["play"] = 1
    return _tiled({"node": node, "type": "TOP:moviefilein", "params": p,
                   "role": "movie input (default: sample movie, timeline-synced)"}, tile)


def video_dev_in(node="camIn", device="", tile=None):
    """Camera / capture device input. Empty device = system default.
    Headless/CI hosts usually have no device (black image) — structure
    verifies, the picture needs a face-to-face check."""
    p = {}
    if device:
        p["device"] = device
    return _tiled({"node": node, "type": "TOP:videodevin", "params": p,
                   "role": "camera input (device is host-dependent)"}, tile)


# ---------------------------------------------------------------- OSC / MIDI
def osc_in(node="osc", port=10000, scope="*", tile=None):
    """OSC receive CHOP. Address -> channel name (leading '/' stripped:
    '/vj/low' -> 'vj/low'). Verified live: event-driven inputs DO work
    headless (unlike time-evolving CHOPs) — a float sent over local UDP shows
    up as a channel value within a few frames. Traps:
      - oscaddressscope defaults to '*' (receive everything); narrow with a
        pattern like '/vj/*'.
      - an address that never received has NO channel at all — consumers must
        guard op('osc')['vj/low'] or merge via a Math CHOP."""
    return _tiled({"node": node, "type": "CHOP:oscin",
                   "params": {"port": port, "oscaddressscope": scope},
                   "role": "OSC receive (port=%s; address=channel name)" % port}, tile)


def midi_in(node="midi", channel="[1-16]", simplified=1, tile=None):
    """MIDI input CHOP (device comes from /local/midi/device). simplified=1
    gives sane channel names. Headless hosts have no MIDI device ("Could not
    open the MIDI interface" warning is normal) — structure verifies only."""
    return _tiled({"node": node, "type": "CHOP:midiin",
                   "params": {"channel": channel, "simplified": simplified},
                   "role": "MIDI input (real device needs a live check)"}, tile)


# ---------------------------------------------------------------- GLSL
_GLSL_DEFAULT_FRAG = """out vec4 fragColor;
void main() {
    vec2 uv = vUV.st;
    fragColor = TDOutputSwizzle(vec4(uv.x, uv.y, 0.25, 1.0));
}
"""


def glsl_top(node="shader", frag=_GLSL_DEFAULT_FRAG, w=1280, h=720, inputs=None, tile=None):
    """GLSL pixel-shader TOP (+ its Text DAT body). Encoded traps (live):
      - the shader body lives in a Text DAT referenced by **pixeldat** (there
        is no inline param). TD prepends `#version` and the uniforms — start
        the source at **`out vec4 fragColor;`**. Input textures are
        sTD2DInputs[0], UVs are vUV.st, output goes through TDOutputSwizzle().
      - a GLSL TOP with NO inputs needs **outputresolution='custom' +
        resolutionw/h** (the 'useinput' default collapses to 256x256).
      - non-commercial TD silently clamps above 1280x720.
    inputs: {"0": "src"} makes sTD2DInputs[0] available (then resolution
    follows the input and w/h are ignored)."""
    dat = node + "_px"
    p = {"pixeldat": dat}
    d = {"node": node, "type": "TOP:glsl", "params": p,
         "role": "GLSL shader (body=%s)" % dat}
    if inputs:
        d["inputs"] = dict(inputs)
    else:
        p.update({"outputresolution": "custom", "resolutionw": w, "resolutionh": h})
    return [
        {"node": dat, "type": "DAT:text", "code": frag,
         "role": "pixel shader body (starts at `out vec4 fragColor;`)"},
        _tiled(d, tile),
    ]


# ---------------------------------------------------------------- text
def text_top(node="label", text="TD", size=60, color=(1, 1, 1), bg=None,
             w=1280, h=720, tile=None):
    """Text TOP. Encoded traps:
      - **outputresolution='custom' + resolutionw/h required** (default
        collapses to 256x256).
      - **bgalpha defaults to 0** (transparent): standalone it looks like
        "text on black", but in an `over` composite only the glyphs land —
        which is the normal use. Pass bg=(r,g,b) for an opaque background
        (bgalpha=1 is set automatically).
      - position via positionx/y (pixels); alignment defaults to center."""
    p = {"text": text, "fontsizex": size, "alignx": "center", "aligny": "center",
         "fontcolorr": color[0], "fontcolorg": color[1], "fontcolorb": color[2],
         "outputresolution": "custom", "resolutionw": w, "resolutionh": h}
    if bg is not None:
        p.update({"bgcolorr": bg[0], "bgcolorg": bg[1], "bgcolorb": bg[2], "bgalpha": 1})
    return _tiled({"node": node, "type": "TOP:text", "params": p,
                   "role": "text display (%r)" % text}, tile)


# ---------------------------------------------------------------- A/B deck
def ab_deck(node="deck", sources=None, index_a=0, index_b=1, cross=0.5, prefix=""):
    """VJ A/B deck: two TOP:switch decks each pick one of N sources, blended
    by a TOP:cross. Returns [swA, swB, xf, outputNull].
      sources : sibling node names (2+).
      index_a/index_b : per-deck selection (number or expr string, e.g.
                        "op('ctrl')['DeckA']").
      cross   : 0=A only, 1=B only (number or expr string).
    Encoded traps: a switch index is a Float (fractions blend neighbors) —
    wrap in int() for hard cuts. TOP:cross sizes to 'input2' (the B side) —
    fit A/B to the same resolution upstream. prefix avoids name clashes."""
    sources = sources or []
    if len(sources) < 2:
        raise ValueError("ab_deck: pass 2+ sibling node names as sources")
    swa, swb, xf, out = (prefix + "deckA", prefix + "deckB",
                         prefix + node, prefix + node + "Null")

    def _val(v):
        return v if isinstance(v, (int, float)) else {"expr": v, "default": 0}

    ins = {str(i): s for i, s in enumerate(sources)}
    return [
        {"node": swa, "type": "TOP:switch", "inputs": dict(ins),
         "params": {"index": _val(index_a)}, "role": "deck A (source select)"},
        {"node": swb, "type": "TOP:switch", "inputs": dict(ins),
         "params": {"index": _val(index_b)}, "role": "deck B (source select)"},
        {"node": xf, "type": "TOP:cross", "inputs": {"0": swa, "1": swb},
         "params": {"cross": _val(cross)}, "role": "A/B crossfade (0=A, 1=B)"},
        {"node": out, "type": "TOP:null", "inputs": {"0": xf},
         "role": "deck output (reference point)"},
    ]


# ---------------------------------------------------------------- beat (novelty, all-TOP)
def beat_novelty(node, band=(0.0, 0.02), gain=40, ema_new=0.12, out="beatNov", tile=None):
    """Beat-detection COMP: the novelty (positive difference vs an EMA
    baseline) of a band's RAW energy, published as a 1x1 TOP. Encoded traps:
      - **don't feed it audio_bands' clamped outputs** — they flatten at 1.0
        and the beat information disappears. This recipe cuts its own band
        from the raw spectrum.
      - **time-evolving CHOPs (lag/trigger) don't advance headless**, so the
        baseline and the diff are ALL TOPs (chopto -> feedback EMA ->
        subtract); TOPs in a composite chain are guaranteed to cook each
        frame.
      - 8-bit TOPs clamp at 1.0 — keep gain such that values sit in 0..1.
      - **chopto emits mono**, and compositing mono into a color image turns
        the WHOLE result mono (TOP:comp's output format follows its second
        input — found live: a pulse layer grayed out the final mix). Pin
        format='rgba8fixed' at the entrance.
      - but an rgba chopto puts a 1-channel CHOP's value in R ONLY (G/B=0 —
        found live: flashes came out pure red). A TOP:reorder immediately
        broadcasts R->RGB so the published image is gray (=intensity).
    Input: wire audio_bands' specOut into specIn (CHOP:in) via compose wires.
    Output: `out` (TOP:out, 1x1) — brightness = novelty (spikes on beats,
    negatives clip to 0). Consumers spread it with TOP:fit or use it as a
    multiply gate; add persistence with feedback_trail()."""
    lo, hi = band
    ema_old = round(1.0 - ema_new, 4)
    return _tiled({
        "node": node, "type": "COMP:base",
        "role": "beat detect (novelty of raw band energy as a 1x1 TOP)",
        "children": [
            {"node": "specIn", "type": "CHOP:in", "role": "spectrum input (wired from audio)"},
            {"node": "low", "type": "CHOP:trim", "inputs": {"0": "specIn"},
             "params": {"relative": "abs", "startunit": "fraction", "endunit": "fraction",
                        "start": lo, "end": hi}, "role": "cut the target band"},
            {"node": "energy", "type": "CHOP:analyze", "inputs": {"0": "low"},
             "params": {"function": "rmspower"}, "role": "band energy (raw, unclamped)"},
            {"node": "gain", "type": "CHOP:math", "inputs": {"0": "energy"},
             "params": {"gain": gain}, "role": "into 0..1 (8-bit TOPs clamp at 1.0)"},
            {"node": "cur", "type": "TOP:chopto",
             "params": {"chop": "gain", "outputresolution": "custom",
                        "resolutionw": 1, "resolutionh": 1, "format": "rgba8fixed"},
             "role": "current value as a 1x1 image (rgba pinned — mono grays the mix)"},
            {"node": "curRgb", "type": "TOP:reorder", "inputs": {"0": "cur"},
             "params": {"outputredchan": "red", "outputgreenchan": "red",
                        "outputbluechan": "red", "outputalphachan": "one"},
             "role": "broadcast R->RGB (1ch chopto fills R only)"},
            {"node": "wNew", "type": "TOP:level", "inputs": {"0": "curRgb"},
             "params": {"brightness1": ema_new}, "role": "new-value weight (EMA)"},
            {"node": "bfb", "type": "TOP:feedback", "inputs": {"0": "wNew"},
             "params": {"top": "baseNull"}, "role": "previous baseline (loop broken via top)"},
            {"node": "wOld", "type": "TOP:level", "inputs": {"0": "bfb"},
             "params": {"brightness1": ema_old}, "role": "old-value weight (EMA)"},
            {"node": "bsum", "type": "TOP:comp", "inputs": {"0": "wNew", "1": "wOld"},
             "params": {"operand": "add"}, "role": "EMA blend (base' = cur*a + base*(1-a))"},
            {"node": "baseNull", "type": "TOP:null", "inputs": {"0": "bsum"},
             "role": "baseline (feedback reference point)"},
            {"node": "nov", "type": "TOP:comp", "inputs": {"0": "curRgb", "1": "baseNull"},
             "params": {"operand": "subtract"},
             "role": "novelty = current - baseline (negatives clip to 0)"},
            out_top(out, "nov"),
        ],
    }, tile)
