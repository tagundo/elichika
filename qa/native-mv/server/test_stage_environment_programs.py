"""A material keeps its MAD environment cube only when its pixel program samples tEnvMap (R18c, finding A)."""

from hashlib import sha256
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from stage_environment_programs import (
    FILELESS_RULE, RULE, WATER_RULE, environment_without_file, plan_environment_programs,
)
from webtools.core import sifac_shader_archive


def source(program, cube=None, env=None):
    row = {"vEmissionRgba": [0., 0., 0., 1.], "gEmissionByShader": [{"shader": program, "rgba": [0., 0., 0., 1.]}]}
    if cube is not None:
        row["environmentTexture"] = cube
    if env is not None:
        row["gEnvironmentByShader"] = [{"shader": program, "rgba": env}]
    return row


def inputs(**programs):
    """read_program_inputs result: {program: (variants, tEnvMap variants)}."""
    return {name: {"nameRecord": 0x100 + i, "hash": 0x1000 + i, "data": 0x200 + i, "size": 1, "sha256": "0" * 64,
                   "variants": variants, "samplers": {"tColorMap0": variants, **({"tEnvMap": env} if env else {})},
                   "constants": {"gEmissionColor": variants, **({"gEnvironmentColor": env} if env else {})}}
            for i, (name, (variants, env)) in enumerate(sorted(programs.items()))}


SOURCES = {"dairiseki_mt": source("ll3model-00003000", "cubemap", [0.4, 0.4, 0.4, 15.]),
           "syanderia_mt": source("ll3model-10000000", "cubemap", [0.3, 0.3, 0.3, 15.]),
           "kabe_mt": source("ll3model-00000000")}


class PlanTests(unittest.TestCase):
    def plan(self, programs, sources=SOURCES):
        with patch.object(sifac_shader_archive, "read_program_inputs", return_value=programs) as reader:
            out, receipt = plan_environment_programs(sources, b"archive")
        return out, receipt, reader

    def test_unsampled_cube_is_dropped_and_sampled_cube_kept(self):
        out, receipt, reader = self.plan(inputs(**{"ll3model-00003000": (32, 32), "ll3model-10000000": (32, 0)}))
        self.assertEqual(sorted(reader.call_args.args[1]), ["ll3model-00003000", "ll3model-10000000"])
        self.assertNotIn("environmentTexture", out["syanderia_mt"])
        self.assertEqual(out["dairiseki_mt"], SOURCES["dairiseki_mt"])
        self.assertIs(out["kabe_mt"], SOURCES["kabe_mt"])
        self.assertEqual({k: v for k, v in out["syanderia_mt"].items()},
                         {k: v for k, v in SOURCES["syanderia_mt"].items() if k != "environmentTexture"})
        self.assertIn("environmentTexture", SOURCES["syanderia_mt"])   # the input is not modified
        self.assertEqual((receipt["realized"], receipt["dropped"], receipt["rule"]),
                         (["dairiseki_mt"], ["syanderia_mt"], RULE))
        row = receipt["materials"]["syanderia_mt"]
        self.assertEqual((row["program"], row["variants"], row["tEnvMapVariants"], row["gEnvironmentColorVariants"],
                          row["gEnvironmentColor"], row["realized"]),
                         ("ll3model-10000000", 32, 0, 0, [0.3, 0.3, 0.3, 15.], False))
        self.assertEqual(receipt["archive"], {"sha256": sha256(b"archive").hexdigest(), "bytes": 7})

    def test_partial_declaration_is_refused(self):
        with self.assertRaises(ValueError):
            self.plan(inputs(**{"ll3model-00003000": (32, 31), "ll3model-10000000": (32, 0)}))

    def test_a_cube_without_a_single_program_is_refused(self):
        bad = {"x": {**source("ll3model-00003000", "cubemap"),
                     "gEmissionByShader": [{"shader": "a", "rgba": [0.] * 4}, {"shader": "b", "rgba": [0.] * 4}]}}
        with self.assertRaises(ValueError):
            self.plan(inputs(), bad)

    def test_no_cube_reads_nothing(self):
        out, receipt, reader = self.plan({}, {"kabe_mt": SOURCES["kabe_mt"]})
        reader.assert_not_called()
        self.assertEqual((out, receipt["materials"]), ({"kabe_mt": SOURCES["kabe_mt"]}, {}))


def planned(row, program, family, action, kind=None, **extra):
    """A source row with the ModTools environment plan (sifac_stage_source.ENVIRONMENT_RULE)."""
    return {**row, "environment": {"program": program, "family": family, "texture": row.get("environmentTexture"),
                                   "textureKind": kind, "action": action, "exact": True, "reason": "r", **extra}}


class WaterPlanTests(unittest.TestCase):
    """r21 E1-E6: water / sea materials keep the ModTools plan in the receipt and are not refused; the port draws none
    of their terms (WATER_RULE)."""

    SOURCES = {**SOURCES,
               "dairiseki_mt": planned(SOURCES["dairiseki_mt"], "ll3model-00003000", "ll3model", "bind", "cube"),
               "ocean": planned(source("water-01", "cubemap", [0.5, 0.5, 0.5, 1.]), "water-01", "water", "bind",
                                "cube"),
               "sea_mt": planned(source("sea-1011", "cubemap"), "sea-1011", "sea", "drop", "cube"),
               "kawazoko_mt": planned(source("water-00"), "water-00", "water", "open"),
               "river_bottom": planned(source("water-00", "tex2d"), "water-00", "water", "constant", "2d",
                                       constantRgba8=[1, 2, 3, 4])}

    def test_water_and_sea_rows_are_kept_and_ledgered_as_not_drawn(self):
        programs = inputs(**{"ll3model-00003000": (32, 32), "ll3model-10000000": (32, 0)})
        with patch.object(sifac_shader_archive, "read_program_inputs", return_value=programs) as reader:
            out, receipt = plan_environment_programs(self.SOURCES, b"archive")
        self.assertEqual(sorted(reader.call_args.args[1]), ["ll3model-00003000", "ll3model-10000000"])
        for name in ("ocean", "sea_mt", "kawazoko_mt", "river_bottom"):
            self.assertIs(out[name], self.SOURCES[name])
        water = receipt["water"]
        self.assertEqual((water["rule"], water["notDrawn"]),
                         (WATER_RULE, ["kawazoko_mt", "ocean", "river_bottom", "sea_mt"]))
        self.assertEqual({name: (row["program"], row["action"]) for name, row in water["materials"].items()},
                         {"ocean": ("water-01", "bind"), "sea_mt": ("sea-1011", "drop"),
                          "kawazoko_mt": ("water-00", "open"), "river_bottom": ("water-00", "constant")})
        self.assertEqual(water["materials"]["river_bottom"]["constantRgba8"], [1, 2, 3, 4])
        self.assertNotIn("ocean", receipt["materials"])
        self.assertEqual(receipt["materials"]["dairiseki_mt"]["environmentPlan"]["action"], "bind")
        self.assertNotIn("environmentPlan", receipt["materials"]["syanderia_mt"])
        _, plain = PlanTests.plan(self, programs)[:2]
        self.assertNotIn("water", plain)


class WithoutFileTests(unittest.TestCase):
    """FILELESS_RULE: a program that samples tEnvMap with no MAD file reads an open value (ANALYSIS2 4.3)."""

    def test_listed_off_the_emission_shader_and_refused_on_it(self):
        sources = {"water03_mt": source("water-00"), "river_mt": source("water-00", "cubemap"),
                   "kabe_mt": source("ll3model-00000000"), "mirror_mt": source("ll3model-00003000"),
                   "sea_mt": source("sea-1000"), "odd_mt": source("custom-1")}
        drawn = ["water03_mt", "river_mt", "kabe_mt", "sea_mt", "odd_mt", "missing_mt"]
        receipt = environment_without_file(sources, drawn, {"kabe_mt"})
        # water-00 samples tEnvMap (archive-checked); river_mt has its file; ll3model-00000000 and sea-1000 do not
        # sample it; an unknown program is not judged; mirror_mt samples it but is not drawn.
        self.assertEqual(receipt, {"rule": FILELESS_RULE, "materials": {"water03_mt": ["water-00"]}})
        self.assertIsNone(environment_without_file(sources, ["kabe_mt", "river_mt"], {"kabe_mt"}))
        with self.assertRaisesRegex(ValueError, "mirror_mt sample tEnvMap without a MAD file on the stage emission"):
            environment_without_file(sources, ["mirror_mt"], {"mirror_mt"})

    def test_a_named_tenvmap_without_a_file_is_named_unbound(self):
        """ModTools UNBOUND_TEXTURE_RULE (r21 M8 / M9): a tEnvMap name whose file is missing is unbound like an absent
        name, so FILELESS_RULE applies and the receipt or the refusal names it."""
        unbound = [{"material": "mirror_mt", "slot": "tEnvMap", "texture": "env.tga"},
                   {"material": "mirror_mt", "slot": "tSpecularMap", "texture": "spec.tga"}]
        sources = {"mirror_mt": {**source("ll3model-00003000"), "unboundTextures": unbound}}
        self.assertEqual(environment_without_file(sources, ["mirror_mt"], set()),
                         {"rule": FILELESS_RULE, "materials": {"mirror_mt": ["ll3model-00003000"]},
                          "unboundNames": {"mirror_mt": ["env.tga"]}})
        with self.assertRaisesRegex(ValueError, "mirror_mt names env.tga, unbound \\(no file\\)"):
            environment_without_file(sources, ["mirror_mt"], {"mirror_mt"})


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")


@unittest.skipUnless(_PACS and os.environ.get("SIFAC_TOOLS_DIR"), "stage PACs not set")
class SourceWithoutFileTests(unittest.TestCase):
    def test_st006_and_st109_list_their_water_and_st011_nothing(self):
        from stage_shader_emission import source_emission_rgba
        from webtools.core import sifac_stage_source

        for name, expected in (("st006", {"water03_mt": ["water-00"]}), ("st109", {"kawazoko_mt": ["water-00"]}),
                               ("st011", None)):
            with self.subTest(stage=name):
                stage = sifac_stage_source.load_native(Path(_PACS) / f"{name}.pac", skinned_draws=True)
                sources = stage["sourceMaterialEmission"]
                drawn = [row["name"] for row in stage["hierarchy"]["materials"]]
                receipt = environment_without_file(sources, drawn,
                                                   [m for m in drawn if source_emission_rgba(m, sources.get(m))])
                self.assertEqual(None if receipt is None else receipt["materials"], expected)


@unittest.skipUnless(os.environ.get("SIFAC_TEST_SH_CUSTOM_PAC") and _PACS and os.environ.get("SIFAC_TOOLS_DIR"),
                     "sh_custom.pac / stage PACs not set")
class SourceWaterPlanTests(unittest.TestCase):
    """The water / sea stages plan without a refusal (before r21 every non-ll3model environment row was refused)."""

    EXPECTED = {"st003": {"ocean": ("water-01", "bind"), "ocean2": ("water-01", "bind")},
                "st006": {"water01_mt": ("water-11", "drop"), "water02_mt": ("water-01", "bind"),
                          "water03_mt": ("water-00", "drop")},
                "st106": {"sea_mt": ("sea-1011", "drop")},
                "st109": {"kawazoko_mt": ("water-00", "open")},
                "st110": {"water_mt": ("water-11", "bind")}}

    def test_water_stages_ledger_their_plans(self):
        from webtools.core import sifac_stage_source

        archive = Path(os.environ["SIFAC_TEST_SH_CUSTOM_PAC"]).read_bytes()
        for name, expected in self.EXPECTED.items():
            with self.subTest(stage=name):
                stage = sifac_stage_source.load_native(Path(_PACS) / f"{name}.pac", skinned_draws=True)
                out, receipt = plan_environment_programs(stage["sourceMaterialEmission"], archive)
                water = receipt["water"]["materials"]
                self.assertEqual({key: (row["program"], row["action"]) for key, row in water.items()
                                  if row["family"] == "water" or row["family"] == "sea"}, expected)
                self.assertEqual(receipt["water"]["notDrawn"], sorted(expected))
                self.assertFalse(set(expected) & set(receipt["materials"]))
        # st006 pole_base_mt: an ll3model 2D environment texture, dropped by the ModTools plan (env_2d_reflection).
        stage = sifac_stage_source.load_native(Path(_PACS) / "st006.pac", skinned_draws=True)
        _, receipt = plan_environment_programs(stage["sourceMaterialEmission"], archive)
        plan = receipt["materials"].get("pole_base_mt", {}).get("environmentPlan")
        self.assertEqual(None if plan is None else (plan["textureKind"], plan["action"]), ("2d", "drop"))


@unittest.skipUnless(os.environ.get("SIFAC_TEST_SH_CUSTOM_PAC") and os.environ.get("SIFAC_TEST_STAGE_PAC_DIR"),
                     "sh_custom.pac / stage PACs not set")
class St011Tests(unittest.TestCase):
    def test_st011_drops_only_syanderia(self):
        from webtools.core import sifac_stage_source

        stage = sifac_stage_source.load_native(Path(os.environ["SIFAC_TEST_STAGE_PAC_DIR"]) / "st011.pac",
                                               skinned_draws=True)
        archive = Path(os.environ["SIFAC_TEST_SH_CUSTOM_PAC"]).read_bytes()
        sources = stage["sourceMaterialEmission"]
        # ModTools (889ee84) already drops these bindings at load, by the ll3model program-name rule that this gate
        # checks against sh_custom.pac; the gate then keeps dairiseki_mt and has nothing left to drop.
        self.assertIn("Environment cubes dropped because the bound pixel program does not sample tEnvMap: "
                      "stndgrass_mt, syanderia_mt", stage["notes"])
        cube, = stage["cubeTextures"]
        self.assertEqual(cube, "cubemap")  # the cube both materials bind in the source MAD
        self.assertEqual(sorted(name for name, row in sources.items() if "environmentTexture" in row), ["dairiseki_mt"])
        self.assertEqual(sources["dairiseki_mt"]["environmentTexture"], cube)
        out, receipt = plan_environment_programs(sources, archive)
        self.assertEqual((receipt["realized"], receipt["dropped"]), (["dairiseki_mt"], []))
        self.assertEqual(out, sources)
        # The archive gate reaches the same decision on the source binding: syanderia_mt bound to the stage cube.
        sources = {**sources, "syanderia_mt": {**sources["syanderia_mt"], "environmentTexture": cube}}
        out, receipt = plan_environment_programs(sources, archive)
        self.assertEqual(receipt["archive"]["sha256"],
                         "d96d2034123726698dfd9d1e3fe690837a0bf39a0a4b344c8f2268b6cfe83ad1")
        self.assertEqual(receipt["realized"], ["dairiseki_mt"])
        self.assertEqual(receipt["dropped"], ["syanderia_mt"])
        self.assertNotIn("environmentTexture", out["syanderia_mt"])
        row = receipt["materials"]["syanderia_mt"]
        self.assertEqual((row["program"], row["nameRecord"], row["hash"], row["variants"], row["tEnvMapVariants"]),
                         ("ll3model-10000000", 0x843c0, 0x4e7616a4, 32, 0))
        self.assertEqual(receipt["materials"]["dairiseki_mt"]["tEnvMapVariants"], 32)


if __name__ == "__main__":
    unittest.main()
