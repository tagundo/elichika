# Reuse a base live in a Live Addon

Open **Install Live / Song (zip)** in Asset Tools, choose your ZIP, and enter the installed song’s **Base live ID**. You can put `base_live_id` in the ZIP’s `modinstall.txt` to make the ZIP self-contained. The command-line Live Addon installer reads the same setting.

The installer creates a new song with a new live ID. It inherits the base’s difficulties, available charts, playback settings, daily schedule, performers and MV choices. Its 3D stage and timeline use the same assets as the base song. Supply just the fields and files you want to replace.

For example, put `modinstall.txt` and `cover.png` at the root of your ZIP to change the English title and jacket.

```python
base_live_id = 12035
music_name_en = "Nijigasaki Shuffle"
thumbnail_file = "cover.png"
```

| Optional setting | What it changes |
| --- | --- |
| `id_live` | ID of the new song. If omitted, the installer chooses an unused ID from `99000` to `99999`. |
| `region` | `gl` or `jp`. The installer searches GL first when omitted. Each install updates one region. |
| `music_file`, `music_awb_file` | Main audio ACB and its matching AWB if streamed. Use an unused internal cue name such as `music_99000`. |
| `music_sabi_file`, `music_sabi_awb_file` | SABI (song-select preview) ACB and its matching AWB if streamed. Use its own unused internal cue name. |
| `thumbnail_file` | A 400×400 PNG or JPEG, or a plaintext UnityFS jacket bundle. |
| `music_name_en`, `music_copyright_name_en` | Title and credits. Use suffixes `en`, `ko`, `zh` for GL, and `ja` for JP. Each omitted translation inherits the base text. |
| `difficulty_files` | Mapping of exact base difficulty IDs to replacement chart JSON paths, for example `{12035301: "charts/hard.json"}`. `easy_difficulty_file`, `normal_difficulty_file`, and `hard_difficulty_file` work when there is one matching base difficulty. |
| `member_group_live`, `attribute_live` | Song group and difficulty attribute. |

Use literal assignments and ZIP-relative file paths in `modinstall.txt`. For a new recording, use the same edit and timing as the base or supply a chart matched to that recording. Replacing the audio leaves the inherited chart and MV timing as authored.
