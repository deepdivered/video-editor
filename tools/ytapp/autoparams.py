"""The settings of the two VapourSynth auto tools (AutoAdjust, AutoLevels) as the Color Lab exposes them: one definition used by the page
(controls), the server (validation) and the runners (autotool.py for stills, grade_worker.py for the whole video).
Ranges and defaults are the plugins' own (their READMEs); Ed's defaults for the lab are marked (lab). Left out on purpose: debug and
performance switches (debug_view, asm_opt, threads_count), the frame-number lists (change_status, frameOverrides) and AutoLevels'
border / input_low / input_high (measured by the plugin)."""

SPEEDS = {"slow": 40, "medium": 20, "fast": 8}      # frames either side the tool averages over when it follows the video


def _p(key, label, kind, default, lo=None, hi=None, step=None, group="", help=""):
    return {"key": key, "label": label, "kind": kind, "default": default, "min": lo, "max": hi, "step": step, "group": group, "help": help}


SCHEMA = {
    "autoadjust": [
        _p("auto_gain", "Auto levels and contrast", "bool", True, group="Levels", help="Stretches black and white points and corrects gamma (lab: on)"),
        _p("dark_limit", "Dark limit", "float", 1.5, 1, 100, 0.1, "Levels", "How far the black point may move; 1 = not at all"),
        _p("bright_limit", "Bright limit", "float", 1.5, 1, 100, 0.1, "Levels", "How far the white point may move; 1 = not at all"),
        _p("gamma_limit", "Gamma limit", "float", 1.25, 1, 100, 0.05, "Levels", "Strength of the midtone correction; 1 = none"),
        _p("dark_exclude", "Ignore darkest %", "float", 0.5, 0, 1, 0.05, "Levels", "Darkest pixels ignored when measuring black"),
        _p("bright_exclude", "Ignore brightest %", "float", 0.5, 0, 1, 0.05, "Levels", "Brightest pixels ignored when measuring white"),
        _p("gain_mode", "Contrast method: levels (1) / expansion (0)", "int", 0, 0, 1, 1, "Levels", "0 stretches each side of the average; 1 is one linear stretch"),
        _p("chroma_process", "Colour follows contrast %", "int", 100, 0, 200, 5, "Levels", "How much of the contrast change is applied to saturation"),
        _p("avg_safety", "Cautious (vs. steady)", "float", 0.25, 0, 1, 0.05, "Levels", "0 = most stable, 1 = most conservative"),
        _p("input_tv", "Source is TV range (16-235)", "bool", True, group="Levels", help="Off for full-range sources"),
        _p("output_tv", "Keep output in TV range", "bool", True, group="Levels"),
        _p("auto_balance", "Auto colour balance", "bool", True, group="Colour", help="Shifts colour so the average becomes neutral grey (lab: on)"),
        _p("chroma_limit", "Colour balance limit", "float", 1.05, 1, 2, 0.01, "Colour", "Biggest allowed colour shift; 1 = none, 2 = no limit"),
        _p("balance_str", "Colour balance strength", "float", 0.75, 0, 1, 0.05, "Colour", "0 = none, 1 = full"),
        _p("temporal_radius", "Follow window (frames each side)", "int", 20, 0, 200, 1, "Over time", "Frames averaged either side; speed sets this unless you move it"),
        _p("scd_threshold", "Scene change sensitivity %", "int", 12, 0, 100, 1, "Over time", "Lower = cuts more often; 100 = never"),
        _p("use_interp", "Smooth the correction", "bool", True, group="Quality", help="Avoids banding"),
        _p("high_quality", "Smoothing: high quality", "bool", False, group="Quality"),
        _p("use_dither", "Dither", "bool", True, group="Quality"),
    ],
    "autolevels": [
        _p("autolevel", "Stretch black and white", "bool", True, group="Levels", help="The histogram stretch"),
        _p("ignore", "Ignore extreme pixels", "float", 1 / 512, 0, 0.45, 0.001, "Levels", "Fraction of darkest and brightest pixels ignored when measuring"),
        _p("ignore_low", "Ignore darkest only", "float", None, 0, 0.45, 0.001, "Levels", "Overrides the setting above for the dark end"),
        _p("ignore_high", "Ignore brightest only", "float", None, 0, 0.45, 0.001, "Levels", "Overrides the setting above for the bright end"),
        _p("coring", "Coring", "bool", False, group="Levels", help="Expand 16-235 to 0-255 before mapping"),
        _p("input_low", "Black point (fixed)", "int", None, 0, 254, 1, "Levels", "This brightness becomes black instead of the measured one; auto = measured"),
        _p("input_high", "White point (fixed)", "int", None, 1, 255, 1, "Levels", "This brightness becomes white instead of the measured one; auto = measured"),
        _p("output_low", "Darkest output", "int", None, 0, 255, 1, "Levels", "Default 16 (TV range)"),
        _p("output_high", "Brightest output", "int", None, 0, 255, 1, "Levels", "Default 235 (TV range)"),
        _p("autogamma", "Auto midtones", "bool", True, group="Midtones", help="Moves the average brightness toward the target below"),
        _p("midpoint", "Target brightness", "float", 0.5, 0.05, 0.95, 0.01, "Midtones", "0 darkest, 1 brightest; about 0.4 is often more pleasing"),
        _p("gamma", "Manual gamma (auto midtones off)", "float", 1.0, 0.1, 10, 0.05, "Midtones"),
        _p("gammax", "Biggest brightening", "float", 10.0, 1, 10, 0.1, "Midtones", "Upper limit of the automatic gamma"),
        _p("gammin", "Biggest darkening", "float", 0.1, 0.1, 1, 0.05, "Midtones", "Lower limit of the automatic gamma"),
        _p("filterRadius", "Follow window (frames each side)", "int", 20, 0, 200, 1, "Over time", "Frames averaged either side; speed sets this unless you move it"),
        _p("sceneChgThresh", "Scene change threshold", "int", 20, 0, 255, 1, "Over time", "Smaller = cuts more often; 255 = never"),
        _p("sc2th", "Second scene test: pixel change", "int", 12, 0, 256, 1, "Over time", "256 switches the second test off"),
        _p("sc2Perc", "Second scene test: % of pixels", "float", 33.33, 0, 99.9, 0.5, "Over time"),
    ],
}
RADIUS_KEY = {"autoadjust": "temporal_radius", "autolevels": "filterRadius"}
_BY = {t: {p["key"]: p for p in ps} for t, ps in SCHEMA.items()}


def clean(tool, params):
    """Validate Ed's settings -> {key: value} holding only what differs from the schema default. ValueError on anything unknown or out of range."""
    if params is None:
        return {}
    if not isinstance(params, dict) or tool not in _BY:
        raise ValueError("settings need a tool and a table of settings")
    out = {}
    for k, v in params.items():
        p = _BY[tool].get(k)
        if p is None:
            raise ValueError("unknown setting %r for %s" % (k, tool))
        if p["kind"] == "bool":
            if not isinstance(v, bool):
                raise ValueError("%s must be on or off" % k)
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError("%s must be a number" % k)
            if p["kind"] == "int" and v != int(v):
                raise ValueError("%s must be a whole number" % k)
            if not p["min"] <= v <= p["max"]:
                raise ValueError("%s must be between %g and %g" % (k, p["min"], p["max"]))
            v = int(v) if p["kind"] == "int" else float(v)
        if v != p["default"]:
            out[k] = v
    if tool == "autolevels" and "input_low" in out and "input_high" in out and out["input_low"] >= out["input_high"]:
        raise ValueError("the black point must be below the white point")
    return out


def _stages(tool, params, speed):
    """-> [(plugin function name, kwargs)] for a tool. Ed's lab defaults are applied; params are the cleaned differences."""
    p = dict(params or {})
    if tool == "autoadjust":
        kw = {q["key"]: q["default"] for q in SCHEMA[tool] if q["default"] is not None}
        kw.update(p)
        if speed and "temporal_radius" not in p:
            kw["temporal_radius"] = SPEEDS[speed]
        return [("autoadjust.AutoAdjust", {k: (int(v) if isinstance(v, bool) else v) for k, v in kw.items()})]
    if tool == "autolevels":
        d = {q["key"]: q["default"] for q in SCHEMA[tool]}
        d.update(p)
        if speed and "filterRadius" not in p:
            d["filterRadius"] = SPEEDS[speed]
        time = {k: d[k] for k in ("filterRadius", "sceneChgThresh", "sc2th", "sc2Perc")}
        lv = {k: d[k] for k in ("ignore", "ignore_low", "ignore_high", "coring", "input_low", "input_high", "output_low", "output_high") if d.get(k) is not None}
        lv.update(time, autolevel=int(d["autolevel"]), autogamma=0, gammax=1.5)
        gm = dict(time, autolevel=0, autogamma=int(d["autogamma"]), midpoint=d["midpoint"], gamma=d["gamma"], gammax=d["gammax"], gammin=d["gammin"])
        return [("autolevels.AutoLevels", lv), ("autolevels.AutoGamma", gm)]
    raise ValueError("%s has no settings" % tool)


def radius(tool, params=None, speed=None):
    """Frames the tool looks at on each side of the current frame (its follow window): the setting, else the speed, else the plugin default."""
    return int(_stages(tool, params, speed)[0][1][RADIUS_KEY[tool]])


def apply(core, clip, tool, params=None, speed=None):
    """Run the tool's VapourSynth chain on a clip."""
    for name, kw in _stages(tool, params, speed):
        ns, fn = name.split(".")
        clip = getattr(getattr(core, ns), fn)(clip, **kw)
    return clip
