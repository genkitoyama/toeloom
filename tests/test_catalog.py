"""toeloom.catalog: offline type/param validation, build check, re-harvest diff.
Pure Python — synthetic catalogs, no TouchDesigner needed.

    python3 -m unittest discover -s tests
"""
import unittest

from toeloom import catalog as C

CAT = {"build": "2025.32460", "ops": {
    "TOP:comp": [
        ["operand", "Menu", "over", ["add", "over", "maximum", "minimum"], "Operation"],
        ["prefit", "Menu", "fill", ["fill", "fit"], "Pre-Fit"],
    ],
    "CHOP:constant": [
        ["const0name", "Str", "chan1", None, "Name"],
        ["const0value", "Float", 0.0, None, "Value"],
    ],
    "TOP:moviefilein": [
        ["file", "File", "", None, "File"],
        ["playmode", "Menu", "sequential", ["locked", "sequential"], "Play Mode"],
    ],
}, "create_to_n": {"compositeTOP": "TOP:comp"}}


class TestValidate(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(C.validate("TOP:comp", {"operand": "maximum"}, CAT), [])

    def test_unknown_param_warns_with_hint(self):
        iss = C.validate("TOP:comp", {"operan": "maximum"}, CAT)
        self.assertEqual(len(iss), 1)
        self.assertEqual(iss[0]["kind"], "unknown-param")
        self.assertIn("operand", iss[0]["detail"])    # close-match hint

    def test_bad_menu_value_warns_with_tokens(self):
        iss = C.validate("TOP:comp", {"operand": "max"}, CAT)
        self.assertEqual(len(iss), 1)
        self.assertEqual(iss[0]["kind"], "bad-menu-value")
        self.assertIn("maximum", iss[0]["detail"])

    def test_expr_value_skips_menu_check(self):
        iss = C.validate("TOP:comp", {"operand": {"expr": "op('x')[0]", "default": "over"}}, CAT)
        self.assertEqual(iss, [])

    def test_sequence_block_normalized(self):
        iss = C.validate("CHOP:constant", {"const3name": "x", "const3value": 1.0}, CAT)
        self.assertEqual(iss, [])

    def test_unknown_type_makes_no_claims(self):
        # low-level validate stays quiet; the fail-closed policy lives in spec.lint
        self.assertEqual(C.validate("TOP:doesnotexist", {"whatever": 1}, CAT), [])

    def test_menu_constant_ok(self):
        self.assertEqual(C.validate("TOP:moviefilein", {"playmode": "locked"}, CAT), [])


class TestQueries(unittest.TestCase):
    def test_names(self):
        self.assertEqual(C.names("TOP:comp", CAT), {"operand", "prefit"})

    def test_menu_tokens(self):
        self.assertEqual(C.menu_tokens("TOP:comp", "operand", CAT),
                         ["add", "over", "maximum", "minimum"])
        self.assertIsNone(C.menu_tokens("CHOP:constant", "const0name", CAT))

    def test_known(self):
        self.assertTrue(C.known("TOP:comp", CAT))
        self.assertFalse(C.known("TOP:doesnotexist", CAT))


class TestTypeResolution(unittest.TestCase):
    def test_token_passthrough(self):
        self.assertEqual(C.resolve_type("TOP:comp", CAT), "TOP:comp")

    def test_create_name_from_harvested_map(self):
        self.assertEqual(C.resolve_type("compositeTOP", CAT), "TOP:comp")

    def test_create_name_mechanical(self):
        self.assertEqual(C.resolve_type("levelTOP", CAT), "TOP:level")
        self.assertEqual(C.resolve_type("noiseCHOP", CAT), "CHOP:noise")

    def test_unknown(self):
        self.assertIsNone(C.resolve_type("nosuchthing", CAT))


class TestBuildMismatch(unittest.TestCase):
    def test_match_is_none(self):
        self.assertIsNone(C.build_mismatch("2025.32460", {"build": "2025.32460"}))

    def test_mismatch_warns(self):
        w = C.build_mismatch("2026.10000", {"build": "2025.32460"})
        self.assertIn("2026.10000", w)
        self.assertIn("harvest", w)

    def test_unknown_sides_are_silent(self):
        self.assertIsNone(C.build_mismatch(None, {"build": "2025.32460"}))
        self.assertIsNone(C.build_mismatch("2025.32460", {}))


class TestCatalogDiff(unittest.TestCase):
    OLD = {"build": "1", "ops": {
        "TOP:level": [["brightness1", "Float", 1, None, "Brightness", [0, 2]],
                      ["gamma1", "Float", 1, None, "Gamma", [0, 2]]],
        "TOP:gone": [["x", "Float", 0, None, "X", None]],
        "TOP:comp": [["operand", "Menu", "over", ["over", "add"], "Operand", None]],
        "CHOP:oscin": [["localaddress", "Menu", "", ["en0"], "Local Address", None]]},
        "create_to_n": {"compositeTOP": "TOP:comp"}}
    NEW = {"build": "2", "ops": {
        "TOP:level": [["brightness1", "Float", 1, None, "Brightness", [0, 2]],
                      ["shiny", "Float", 0, None, "Shiny", None]],
        "TOP:fresh": [["y", "Float", 0, None, "Y", None]],
        "TOP:comp": [["operand", "Menu", "over", ["over", "add", "glow"], "Operand", None]],
        "CHOP:oscin": [["localaddress", "Menu", "", ["en0", "en5"], "Local Address", None]]},
        "create_to_n": {"compositeTOP": "TOP:composite"}}

    def test_diff(self):
        d = C.catalog_diff(self.OLD, self.NEW)
        self.assertEqual(d["types_added"], ["TOP:fresh"])
        self.assertEqual(d["types_removed"], ["TOP:gone"])
        self.assertEqual(d["params_added"], {"TOP:level": ["shiny"]})
        self.assertEqual(d["params_removed"], {"TOP:level": ["gamma1"]})
        self.assertEqual(d["menus_changed"], [["TOP:comp", "operand"]])
        self.assertEqual(d["menus_changed_dynamic"], [["CHOP:oscin", "localaddress"]])
        self.assertEqual(d["create_to_n_changed"],
                         {"compositeTOP": ["TOP:comp", "TOP:composite"]})

    def test_no_diff(self):
        d = C.catalog_diff(self.OLD, self.OLD)
        self.assertTrue(C.format_diff(d).startswith("diff: no changes"))

    def test_format_mentions_changes(self):
        text = C.format_diff(C.catalog_diff(self.OLD, self.NEW))
        self.assertIn("TOP:fresh", text)
        self.assertIn("TOP:gone", text)


class TestShippedCatalog(unittest.TestCase):
    """The packaged paramcat.json.gz must load and self-describe its build."""

    def test_loads_and_has_build(self):
        cat = C.load(C.CAT_PATH)
        self.assertTrue(cat.get("ops"), "packaged catalog is empty")
        self.assertRegex(cat.get("build") or "", r"^\d{4}\.\d+")

    def test_require_passes_with_shipped_catalog(self):
        C.require()          # must not raise with the packaged catalog present


if __name__ == "__main__":
    unittest.main()
