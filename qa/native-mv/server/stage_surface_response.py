"""Stage surface terms verified against the two production PACs and their ll3model variants."""

from struct import unpack_from

GRASS_STAGE = "8b105f8f7206e80c0ae8c38cb7bb1b81648e012c36113017eb05d08f58803f60"
ARENA = "86ff80119d8a655ad9ff725fb2d1802477ef16903511461d5a7bdd34cdff5dd7"
DIRECTIONAL = "_SourceDirectional"
RIM = "_SourceRim"
MASK = "_SourceEmissionMask"
DEFAULTS = {DIRECTIONAL: 1.0, RIM: 0.0, MASK: 0.0}
DECLARATIONS = "".join(f"uniform \tfloat {name};\n" for name in DEFAULTS).encode("ascii")
# ll3model-00000100: gRimLightParameter = (0,1,0,0), greyscale gRimLightColor.
# Specialize the exponent floor and the fifth power for these rows. The source normal
# and view direction are approximated with the stage world-space interpolants.
SURFACE_EMISSION = b"""    if (_SourceRim > 0.0) {
        float d = clamp(dot(stageN, stageV), -1.0, 1.0);
        float rim = pow(1.0 - abs(d), 0.01) * pow(1.0 - max(0.0, d), 5.0);
        SV_Target0.xyz += vec3(_SourceRim * rim * clamp(stageN.y, 0.0, 1.0));
    }
    float emissionMask = _SourceEmissionMask > 0.5 ? texture(_EmissiveTex, vs_TEXCOORD0.xy).g : 1.0;
    SV_Target0.xyz += _EmissiveColor.rgb * _EmissiveIntensity * emissionMask;
"""


def read_surface(stage, packed, codecs):
    """Enable only on known PACs. A material with no specular term can reuse that sampler."""
    from webtools.core import sifac_stage_source as source

    digest = stage.get("sha256")
    if digest not in (GRASS_STAGE, ARENA):
        return {}
    surface = {"rim": {}, "masks": {}, "ambientOnly": []}
    for name, data in stage["sourceMaterialEmission"].items():
        if not any(s["shader"] == "ll3model-00000000" for s in data.get("madPrograms", ())):
            continue
        surface["ambientOnly"].append(name)
    if digest == GRASS_STAGE:
        # Original MAD gRimLightColor.rgb. The importer exposes the parameter but not the colour.
        surface["rim"] = {"kaidan_mt": 0.2, "sakudark_mt": 1.0, "saku_A_mt": 1.0}
        native, _, btx, png = codecs
        files = source._texture_files(source._arc(packed, native), native)
        row = stage["sourceMaterialEmission"]["stndgrass_mt"]
        (slot,) = [r for r in row["madTextures"] if r["slot"] == "tMaskMap" and r["shader"] == "ll3model-00000010"]
        key = source._texture_name(slot["texture"])
        raw = files[key]
        width, height = unpack_from("<HH", raw, 8)
        decoded = source._decode_texture(raw, width, height, btx, png)
        if not decoded:
            raise ValueError("Missing source emission mask.")
        stage["specularTextures"] = {**stage.get("specularTextures", {}), key: decoded}
        surface["masks"]["stndgrass_mt"] = key
    return surface


def resolve(surface, routes, specular, colors):
    if not surface:
        return {}
    ambient = sorted(n for n in surface["ambientOnly"] if n in colors and routes.get(n) == "unlit")
    for name, key in surface["masks"].items():
        color, texture = specular[name]
        if any(color[:3]) or texture is not None:
            raise ValueError("Cannot replace an active specular channel with an emission mask.")
        specular[name] = (color, key)
    return {**surface, "ambientOnly": ambient}
