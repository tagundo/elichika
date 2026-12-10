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

## Rebuild the verified 0540 installation pack

Once the original assets and the R7 installation pack are available locally,
build the corrected pack in one command. The R7 pack supplies the installed
body and megaphone templates, stage, camera, soundtrack and both catalogs.
Pass the verified ModTools checkout at `3f34487eddf79c6dbc3026d88e80a58c09e4e4e5`.

```sh
python qa/native-mv/server/build_sifac_0540_retarget_pack.py \
  --package "$private/SIFAC-0540-Mahoutsukai-Final.sifasmv" \
  --stock-model "$private/nico-model.unity3d" \
  --rest "$source/mod_09_nico.bmarc" \
  --motion "$source/mot_09_nico_0540_MTH.bmarc" \
  --prop-source "$accessory/acc_09_nico_003_mic.bmarc" \
  --dynamics "$accessory/dynamics_data_c09_nico_a003" \
  --noesis-tools "$noesis/tools" --modtools "$modtools" \
  --output "$private/SIFAC-0540-Mahoutsukai-Retarget.sifasmv"
```

The command reads the performer rig and take once, generates the native body
and ribbon tracks in memory, and writes a one-file update for both targets.
It reports the output hash and elapsed time per stage. A retry to the same
path verifies and reuses the exact tested output.

For additional songs, group the inputs into a per-song recipe with the source
take and audio alignment, source model, target Avatar and clip, stage assets,
and any prop socket and dynamics. Reuse the extracted source and stock assets.
For camera-only revisions, reuse the actor bundles and update the timeline
with `revise_sifac_0540_pack.py`. Use the signed Original Stage pass for a new
candidate and save the full stock-client playthrough for final verification.

## Native ribbon dynamics

The current pack uses the original ribbon's weight bindings and a sampled
spring simulation driven by the corrected hand motion. Runtime SwingBone
requires registration with the existing member manager. Stock Android
initializes one manager per member and allocates shared buffers from its
registered bones and colliders. `SwingBoneManager.Start` performs no setup.

A runtime trial can register one weighted ribbon chain after prop attachment
and before the member's job buffers are built. Remove the sampled rotation
bindings for that chain in the trial and observe its response to hand motion
in Original Stage. Verify seek, pause, reset and repeat playback before adding
collision behavior. The rigid handle remains attached to the hand.
