"""Source rule for the environment cube of SIFAC stage materials (R18c, review of R18b finding A).

The MAD shader row of a material can name an environment texture (texture slot tEnvMap) and gEnvironmentColor, and
the generic SIFAC import (ModTools sifac_stage_source ``environmentTexture``, overlay replace_sifac_stage) binds that
cube with the gEnvironmentColor coefficient whenever both are present. On the PS4 the term exists only when the
pixel program the material binds samples tEnvMap: st011 syanderia_mt binds ll3model-10000000 (sh_custom.pac
d96d2034..., name record 0x843c0, hash 0x4e7616a4), which declares no tEnvMap and no gEnvironmentColor in any of its
32 variants, so its MAD cube and 0.3 coefficient are never read; dairiseki_mt binds ll3model-00003000, which declares
both in 32 of 32.

plan_environment_programs keeps a material's ``environmentTexture`` only when its program declares the sampler
tEnvMap in every variant, drops it when no variant declares it, and refuses a partial declaration (not decided).
The program is the one the import keys the cube on: the single ``gEmissionByShader`` row of the material.
"""

from hashlib import sha256

from stage_scene_fixture import require

RULE = ("a MAD material's environment texture (tEnvMap slot + gEnvironmentColor) is realized only when the pixel "
        "program it binds declares the sampler tEnvMap in every variant (shader/ps4/sh_custom.pac BlShaderGroup, "
        "OrbShdr sampler table); a program that declares it in no variant never samples it, so the binding is dropped")


def plan_environment_programs(sources, archive):
    """(sources without the unsampled environment textures, receipt) for stage['sourceMaterialEmission']."""
    from webtools.core import sifac_shader_archive

    users = {name: source for name, source in sorted(sources.items()) if source.get("environmentTexture")}
    programs = {}
    for name, source in users.items():
        rows = source.get("gEmissionByShader", ())
        require(len(rows) == 1 and rows[0]["shader"].startswith("ll3model-"),
                f"The environment texture of {name} has no single ll3model pixel program.")
        programs[name] = rows[0]["shader"]
    inputs = sifac_shader_archive.read_program_inputs(archive, programs.values()) if programs else {}
    out, materials = dict(sources), {}
    for name, program in programs.items():
        info = inputs[program]
        samples = info["samplers"].get(sifac_shader_archive.ENV_SAMPLER, 0)
        require(samples in (0, info["variants"]),
                f"{program} declares {sifac_shader_archive.ENV_SAMPLER} in {samples} of {info['variants']} variants.")
        color = [row["rgba"] for row in users[name].get("gEnvironmentByShader", ()) if row["shader"] == program]
        realized = samples == info["variants"]
        materials[name] = {"program": program, "nameRecord": info["nameRecord"], "hash": info["hash"],
                           "data": info["data"], "groupSha256": info["sha256"], "variants": info["variants"],
                           "tEnvMapVariants": samples,
                           "gEnvironmentColorVariants": info["constants"].get(sifac_shader_archive.ENV_CONSTANT, 0),
                           "environmentTexture": users[name]["environmentTexture"],
                           "gEnvironmentColor": color[0] if len(color) == 1 else None, "realized": realized}
        if not realized:
            out[name] = {key: value for key, value in users[name].items() if key != "environmentTexture"}
    return out, {"rule": RULE, "archive": {"sha256": sha256(archive).hexdigest(), "bytes": len(archive)},
                 "materials": materials, "realized": sorted(n for n, m in materials.items() if m["realized"]),
                 "dropped": sorted(n for n, m in materials.items() if not m["realized"])}
