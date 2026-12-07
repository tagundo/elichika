"""Share the native stage clock with diffuse moving spotlight receivers."""

import numpy as np

from stage_scene_fixture import require
from stage_spotlight_samples import sample_spotlight_rows, spotlight_clock_times


CLOCK_PROPERTY = "_SifacSpotlightClock"
DATA_PROPERTY = "_SifacSpotlightData"
MATERIAL_PROPERTY = CLOCK_PROPERTY + ".r"
MAX_ATLAS_EDGE = 2048


def spotlight_atlas_shape(row_count, row_width):
    """Pack several authored rows on each GLES3 texture scanline as needed."""
    rows_per_scanline = (row_count + MAX_ATLAS_EDGE - 1) // MAX_ATLAS_EDGE
    atlas_height = (row_count + rows_per_scanline - 1) // rows_per_scanline
    atlas_width = row_width * rows_per_scanline
    require(atlas_width <= MAX_ATLAS_EDGE, "The moving stage spotlights exceed the trajectory texture size.")
    return (atlas_height, atlas_width, 4), rows_per_scanline


def prepare_spotlight_surface(nodes, curves, shafts, duration):
    """Pack two static profile rows and the timestamped source emitter rows."""
    times = spotlight_clock_times(shafts, duration)
    count = len(shafts["emitters"])
    width = 1 + 2 * count
    row_count = len(times) + 2
    require(count > 0, "The moving stage spotlights need source light emitters.")
    shape, rows_per_scanline = spotlight_atlas_shape(row_count, width)
    profiles, sampled = sample_spotlight_rows(nodes, curves, shafts, times, duration)
    atlas = np.zeros(shape, dtype=np.float32)
    rows = atlas.reshape(-1, width, 4)[:row_count]
    rows[2:, 0, 0] = times
    rows[2:, 1:] = sampled
    for index, profile in enumerate(profiles):
        column = 1 + 2 * index
        power, gain, bias = profile["radialCoefficients"]
        rows[0, column] = [*profile["rgb"], profile["intensity"]]
        rows[0, column + 1] = [*profile["coneCos"], power, gain]
        rows[1, column, 0] = bias
    active = np.any(sampled[:, ::2, 3] > 0, axis=1).nonzero()[0]
    require(active.size > 0, "The moving stage spotlights have no active samples.")
    return {"samples": atlas, "rowCount": row_count, "rowsPerScanline": rows_per_scanline,
            "lightCount": count, "firstActive": float(times[active[0]])}


def spotlight_clock_curves(materials, duration):
    """Bind the original Unity Timeline seconds to the spotlight data table."""
    return [{"material": name, "property": MATERIAL_PROPERTY, "keys": [[0., 0., 1., 1.], [duration, duration, 1., 1.]]}
            for name in sorted(materials)]


def verify_spotlight_surface(file, material_ids, names, surface):
    """Read back receiver properties and the one shared floating-point table."""
    from UnityPy.enums import TextureFormat
    from stage_trajectory_texture import _payload

    pointer, found = None, set()
    for identity in material_ids:
        material = file.objects[identity].read_typetree(check_read=True)
        if material["m_Name"] not in names:
            continue
        saved = material["m_SavedProperties"]
        clock = dict(saved["m_Colors"]).get(CLOCK_PROPERTY)
        texture = dict(saved["m_TexEnvs"]).get(DATA_PROPERTY)
        require(clock == dict.fromkeys("rgba", 0.) and texture is not None,
                "A stage spotlight receiver has incomplete saved bindings.")
        link = texture["m_Texture"]
        require(link["m_FileID"] == 0 and (pointer is None or pointer == link["m_PathID"]),
                "Stage spotlight receivers must share a local trajectory table.")
        pointer = link["m_PathID"]
        found.add(material["m_Name"])
    require(found == set(names) and pointer in file.objects, "A stage spotlight receiver is missing.")
    texture = file.objects[pointer].read_typetree(check_read=True)
    width, height, pixels = _payload(surface["samples"])
    require(texture["m_TextureFormat"] == int(TextureFormat.RGBAFloat)
            and texture["m_Width"] == width and texture["m_Height"] == height
            and texture["m_TextureSettings"]["m_FilterMode"] == 0
            and texture["image data"] == pixels, "The spotlight trajectory data did not round-trip.")


def spotlight_program(surface):
    """Return GLSL declarations and the source Lambert contribution."""
    count, first = surface["lightCount"], surface["firstActive"]
    height, rows_per_scanline = surface["rowCount"], surface["rowsPerScanline"]
    attempts = (height - 1).bit_length()
    lookup = f"""highp vec4 readSpotlightSample(highp int column, highp int row) {{
    highp int x = column + (row % {rows_per_scanline}) * {1 + 2 * count};
    highp int y = row / {rows_per_scanline};
    return texelFetch({DATA_PROPERTY}, ivec2(x, y), 0);
}}
"""
    vertex_declarations = f"""uniform highp vec4 {CLOCK_PROPERTY};
uniform highp sampler2D {DATA_PROPERTY};
flat out highp int sifacSpotlightRow;
{lookup}""".encode("ascii")
    vertex_sample = f"""    sifacSpotlightRow = -1;
    if ({CLOCK_PROPERTY}.r >= {first:.9e}) {{
        int lo = 2;
        int hi = {height};
        for (int iteration = 0; iteration < {attempts}; ++iteration) {{
            if (lo >= hi) break;
            int center = (lo + hi) / 2;
            float stamp = readSpotlightSample(0, center).r;
            if (stamp <= {CLOCK_PROPERTY}.r) lo = center + 1;
            else hi = center;
        }}
        sifacSpotlightRow = lo - 1;
    }}
""".encode("ascii")
    fragment_declarations = f"""uniform highp sampler2D {DATA_PROPERTY};
flat in highp int sifacSpotlightRow;
{lookup}""".encode("ascii")
    fragment_light = f"""    if (sifacSpotlightRow >= 2) {{
        vec3 movingSpotlightDiffuse = vec3(0.0);
        for (int lightIndex = 0; lightIndex < {count}; ++lightIndex) {{
            int column = 1 + 2 * lightIndex;
            vec4 lightOrigin = readSpotlightSample(column, sifacSpotlightRow);
            if (lightOrigin.a <= 0.0) continue;
            vec3 delta = lightOrigin.xyz - vs_TEXCOORD2;
            float distanceToLight = max(length(delta), 0.0001);
            vec3 directionToLight = delta / distanceToLight;
            float incidence = max(dot(stageN, directionToLight), 0.0);
            if (incidence <= 0.0) continue;
            vec3 shaftAxis = readSpotlightSample(column + 1, sifacSpotlightRow).xyz;
            vec4 shape = readSpotlightSample(column + 1, 0);
            float cone = shape.x > shape.y
                ? clamp((dot(-directionToLight, shaftAxis) - shape.y) / (shape.x - shape.y), 0.0, 1.0)
                : 1.0;
            if (cone <= 0.0) continue;
            float bias = readSpotlightSample(column, 1).r;
            float radial = clamp(pow(distanceToLight, shape.z) * shape.w + bias, 0.0, 1.0);
            vec4 color = readSpotlightSample(column, 0);
            movingSpotlightDiffuse += color.rgb * (color.a * incidence * cone * radial);
        }}
        SV_Target0.xyz += stageLight * stageDiffuse * movingSpotlightDiffuse;
    }}
""".encode("ascii")
    return vertex_declarations, vertex_sample, fragment_declarations, fragment_light
