# Original 0540 body and audio preparation

Run this step after the private source extraction and after capturing the initialized
GL Android catalogs from the APK under test. It reads the exact original 0540
BMARC, Nico rest BMARC, AWB, and score PAC from local runner storage. Keep the
input and output directories on private runner storage.

The Linux runner needs Python 3.11 or later, UnityPy 1.25.0, NumPy 2.2.6,
Blender 4.3.2, a C compiler, FFmpeg, and Git. Debian 13 supplies Blender
4.3.2 on arm64 and amd64. Use the ModTools checkout paired
with the APK source and the `noesis-llsifac` commit
`cf61a39c0d194742e1a52fb0ac608b84c0828921`. The entrypoint compiles the bundled
clHCA host decoder. Allocate at least 512 MiB of scratch space under the
output parent for the FBX, retargeted clip and decoded audio.

```sh
python qa/native-mv/server/prepare_sifac_0540_body_audio.py \
  --source "$private/initialized" \
  --motion "$source/mot_09_nico_0540_MTH.bmarc" \
  --rest "$source/mod_09_nico.bmarc" \
  --awb "$source/MUSIC_0540.awb" \
  --score "$source/score.pac" \
  --noesis-tools "$noesis/tools" \
  --modtools "$modtools" \
  --output "$private/body-audio"
```

The source directory supplies `assets/db/gl/masterdata.db` and the English
Android asset catalog. The normal game resolver reads the verified stock packs
from its cache or the configured stock CDN. Pass `--native-pack-root` to use an
existing Unity pack-cache directory. Pass `--stock-model` to reuse a local
decoded copy of stock pack `0nza78`. The entrypoint verifies that it matches
Nico’s Original-deck suit `400092002` and its bound Android Avatar.

Use `body.unity3d`, `stock-timeline.unity3d`, and `audio/` as the corresponding
inputs of `sifac_0540_fixture.py`. `nico-model.unity3d` is available for the
local prop preparation. `receipt.json` records the source and output hashes,
verified moving bone bindings and cue timings. The body starts at raw source
frame 749. The audio contains the full 110.700-second source soundtrack with
the original 200 BPM grid, plus a separate picker preview based on the native
preview cue template.
