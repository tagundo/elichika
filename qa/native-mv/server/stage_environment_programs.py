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

Water and sea programs (r21 E1-E6): a material whose pixel program is water-00 / water-01 / water-11 / sea-1011 (or
another water / sea program) has the ModTools environment plan ``environment`` (sifac_stage_source.ENVIRONMENT_RULE:
bind a cube, a single-texel 2D constant, drop or open). Such a material is not on the stage emission shader (the
port has no water / sea shader), so it keeps its unchanged binding and the port draws none of its terms, its
environment term included: the plan is recorded in the receipt (``WATER_RULE``) and not claimed as drawn. The
ModTools plan of an ll3model material (a cube binds; a 2D or missing texture is dropped, coverage env_2d_reflection)
is recorded with its row.
"""

from hashlib import sha256

from stage_scene_fixture import require

RULE = ("a MAD material's environment texture (tEnvMap slot + gEnvironmentColor) is realized only when the pixel "
        "program it binds declares the sampler tEnvMap in every variant (shader/ps4/sh_custom.pac BlShaderGroup, "
        "OrbShdr sampler table); a program that declares it in no variant never samples it, so the binding is dropped")


WATER_RULE = ("SIFAC water / sea environment terms (r21 E1-E6, ModTools sifac_stage_source.ENVIRONMENT_RULE): a "
              "material on a water or sea pixel program keeps the ModTools environment plan (bind / constant / drop "
              "/ open) in this receipt; the port has no shader for these programs, so the material keeps its "
              "unchanged binding and the port draws none of its terms, the environment term included (ledgered as "
              "not drawn)")
_PLAN_FIELDS = ("program", "family", "texture", "textureKind", "environmentColor", "rimLight", "action", "exact",
                "reason", "premises", "rimFresnelF0", "maskFactor", "lightPrepass", "constantRgba8", "constantRgba")


def _plan_row(plan):
    return {key: plan[key] for key in _PLAN_FIELDS if key in plan}


FILELESS_RULE = ("a material whose bound pixel program samples tEnvMap (ModTools environment_program_samples) but "
                 "whose MAD gives that sampler no file sets sampler state only (0x462bf0..0x462bf9); what the program "
                 "then reads is open (ANALYSIS2 4.3), so the port draws no value for it: a material on the stage "
                 "emission shader is refused, any other keeps its unchanged binding and is listed")


def environment_without_file(sources, drawn, emission_names):
    """(receipt or None) for the drawn materials whose program samples tEnvMap without a MAD file (``FILELESS_RULE``).

    Refused when such a material is on the stage emission shader (``emission_names``): its environment term would be
    drawn as 0, a value the source does not prove. The others (their program is not on the stage emission shader, so
    the port draws none of its terms) are listed: {name: [programs]}."""
    from webtools.core.sifac_stage_source import environment_program_samples

    found, unbound = {}, {}
    for name in sorted(drawn):
        source = sources.get(name)
        if source is None or source.get("environmentTexture") or environment_program_samples(source) is not True:
            continue
        found[name] = sorted({row["shader"] for key in ("gEmissionByShader", "gEnvironmentByShader")
                              for row in source.get(key, ())})
        # A tEnvMap name whose file is missing is unbound like an absent name (ModTools UNBOUND_TEXTURE_RULE).
        named = sorted(row["texture"] for row in source.get("unboundTextures", ()) if row["slot"] == "tEnvMap")
        if named:
            unbound[name] = named
    bound = sorted(set(found) & set(emission_names))
    require(not bound, f"{', '.join(bound)} sample tEnvMap without a MAD file on the stage emission shader; the value "
                       "read is open (ANALYSIS2 4.3)"
                       + "".join(f"; {name} names {', '.join(unbound[name])}, unbound (no file)"
                                 for name in bound if name in unbound) + ".")
    if not found:
        return None
    return {"rule": FILELESS_RULE, "materials": found, **({"unboundNames": unbound} if unbound else {})}


def plan_environment_programs(sources, archive):
    """(sources without the unsampled environment textures, receipt) for stage['sourceMaterialEmission']."""
    from webtools.core import sifac_shader_archive

    water = {name: _plan_row(source["environment"]) for name, source in sorted(sources.items())
             if (source.get("environment") or {}).get("family") in ("water", "sea")}
    users = {name: source for name, source in sorted(sources.items())
             if source.get("environmentTexture") and name not in water}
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
                           "gEnvironmentColor": color[0] if len(color) == 1 else None, "realized": realized,
                           **({"environmentPlan": _plan_row(users[name]["environment"])}
                              if users[name].get("environment") else {})}
        if not realized:
            out[name] = {key: value for key, value in users[name].items() if key != "environmentTexture"}
    receipt = {"rule": RULE, "archive": {"sha256": sha256(archive).hexdigest(), "bytes": len(archive)},
               "materials": materials, "realized": sorted(n for n, m in materials.items() if m["realized"]),
               "dropped": sorted(n for n, m in materials.items() if not m["realized"])}
    if water:
        receipt["water"] = {"rule": WATER_RULE, "materials": water, "notDrawn": sorted(water)}
    return out, receipt
