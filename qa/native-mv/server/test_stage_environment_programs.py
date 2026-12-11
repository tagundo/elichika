"""A material keeps its MAD environment cube only when its pixel program samples tEnvMap (R18c, finding A)."""

from hashlib import sha256
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from stage_environment_programs import RULE, plan_environment_programs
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
