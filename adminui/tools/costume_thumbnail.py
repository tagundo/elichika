"""Source-bound HQ 3D thumbnails for the existing costume ZIP installer.

The browser renders through the same SDK/3D pipeline as viewer Save and the
thumbnail updater. Installation consumes only those completed, verified images;
it never substitutes a texture thumbnail when rendering fails.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import zipfile

from adminui.tools.common import ensure_repo_on_path


def ensure_webtools():
    root = Path(ensure_repo_on_path()) / "modtools"
    if root.is_dir() and str(root) not in sys.path:
        sys.path.insert(0, str(root))


def _require(value, message):
    if not value:
        raise ValueError(message)


def _plain_copy(source, root, lang=None):
    """The ZIP itself, or a copy with the settings as plain values in one modinstall.txt.

    The renderer reads only that. The installer also takes a text of any name, names set earlier and the
    member as file extension, as the template of the SDK writes them. The path follows from the bytes
    of the ZIP, so the plan and the installation find the same copy, and a changed ZIP is another one.
    """
    from addon_zip import DAMAGED, AddonError, read_settings
    from adminui.tools.installers import _file_sha256
    from costume_installer_defaults import COSTUME_DEFAULTS, COSTUME_FILES, costume_settings, unused_costume_files
    from webtools.core import mod_thumbnail_replace
    try:
        mod_thumbnail_replace.inspect(source)
        return source
    except (ValueError, OSError) as error:
        refusal = error
    try:
        with zipfile.ZipFile(source) as archive:
            if any(info.filename.lower().endswith(".zip") for info in archive.infolist()):
                return source  # several costumes in one ZIP: the renderer says so
            values = read_settings(archive, COSTUME_DEFAULTS, ("costume_file",), log=lambda line: None)
            values = costume_settings({**values, **dict.fromkeys(unused_costume_files(values), "")})
            for field in COSTUME_FILES:
                values[field] = str(values[field] or "").removeprefix("./").removeprefix("assets/data/temp/")
            target = root / ("plain-" + _file_sha256(source)) / Path(source).name
            if not target.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_suffix(".part")
                with zipfile.ZipFile(temporary, "w") as plain:
                    plain.writestr(zipfile.ZipInfo("modinstall.txt"), "".join(
                        f"{name} = {value!r}\n" for name, value in values.items()
                        if name in COSTUME_DEFAULTS and value != COSTUME_DEFAULTS[name]))
                    for info in archive.infolist():
                        if not info.is_dir() and not info.filename.lower().endswith(".txt"):
                            with archive.open(info) as member, plain.open(info.filename, "w") as out:
                                shutil.copyfileobj(member, out, 1 << 20)
                os.replace(temporary, target)
            return str(target)
    except AddonError as error:
        raise _refused(source, error, lang) from error
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError):
        if not zipfile.is_zipfile(source):  # e.g. another kind of file renamed to .zip
            refusal = AddonError(DAMAGED)
        raise _refused(source, refusal, lang) from refusal


def _remove_plain_copies(root, age=0):
    for folder in root.glob("plain-*"):
        try:
            if folder.is_dir() and not folder.is_symlink() and folder.stat().st_mtime <= time.time() - age:
                shutil.rmtree(folder)
        except OSError:
            pass


def render_options(params, lang=None):
    """Resolve only actual installer choices; callers cannot supply model paths."""
    ensure_webtools()
    from adminui.tools.installers import _addon_list, _locate
    from webtools.core.sukusta import default_sukusta_dir
    _require(isinstance(params, dict), "Invalid costume installation options.")
    _require(type(params.get("auto_thumbnail", True)) is bool,
             "Choose whether to generate a high-quality 3D thumbnail.")
    _require(params.get("auto_thumbnail", True), "Enable automatic 3D thumbnails before rendering.")
    fit = params.get("thumbnail_fit_full", False)
    _require(type(fit) is bool, "Choose whether to fit the full character in its thumbnail.")
    names = _addon_list(params.get("addon"))
    _require(1 <= len(names) <= 128 and len(set(names)) == len(names),
             "Choose one to 128 different costume ZIPs to install.")
    paths = []
    for name in names:
        _require(Path(name).name == name and "\\" not in name and "\0" not in name and name.lower().endswith(".zip"),
                 "Choose a costume ZIP from the installer list.")
        source = _locate("costume", name)
        _require(source is not None, "The selected costume ZIP was not found: " + name)
        paths.append(str(Path(source).absolute()))
    root = Path(default_sukusta_dir(".installer-thumbnails")).resolve()
    _remove_plain_copies(root, age=24 * 3600)
    paths = [_plain_copy(path, root, lang) for path in paths]
    return {"mode": "multi", "in_paths": "\n".join(paths),
            "out_dir": str(root),
            "thumbnail_size": 256, "variant": "auto", "thumbnail_fit_full": fit}


def _words(error, lang):
    """The sentence of an error in the language of the page (an addon_zip.AddonError carries its parts)."""
    from adminui import i18n
    if hasattr(error, "text") and hasattr(error, "values"):
        return i18n.tr(error.text, lang).format(**error.values)
    return i18n.tr(str(error), lang)


def _refused(source, error, lang):
    """'<the name the user picked>: <why this file cannot be installed>'."""
    from adminui.tools.installers import shown_name
    return ValueError(shown_name(Path(source).name) + ": " + _words(error, lang))


def plan(params, lang=None, server_note=False):
    """`lang` is the language of the page that asked; the request's own parameters stay as they are.
    With `server_note` (the page) a refusal ends by saying that the server was left alone: this step comes
    before the installation, which is what stops it."""
    try:
        return _plan(params, lang)
    except ValueError as error:
        if not server_note:
            raise
        from adminui import i18n
        from adminui.tools.installers import SERVER_NOT_STOPPED, joined
        raise ValueError(joined(i18n.tr(str(error), lang), i18n.tr(SERVER_NOT_STOPPED, lang))) from error


def _plan(params, lang):
    ensure_webtools()
    from addon_zip import DAMAGED, AddonError
    from webtools.core import mod_thumbnail_replace, viewer_thumbnails
    options = render_options(params, lang)
    for source in options["in_paths"].splitlines():
        try:
            if not zipfile.is_zipfile(source):  # e.g. another kind of file renamed to .zip
                raise AddonError(DAMAGED)
            mod_thumbnail_replace.inspect(source)
        except (ValueError, OSError) as error:
            raise _refused(source, error, lang) from error
    return viewer_thumbnails.plan({"kind": "updater", "params": options})


@contextmanager
def install_inputs(job, params):
    """Prepare every selected ZIP before the first server stop or DB write."""
    ensure_webtools()
    from adminui.tools.installers import _addon_list, _dirs, _file_sha256, INSTALLERS
    from webtools.core import mod_thumbnail_replace, viewer_thumbnails
    options = render_options(params, getattr(job, "lang", None) or os.environ.get("SIFAS_LANG"))
    provider = viewer_thumbnails.updater_provider(dict(options, thumbnail_plan=params.get("thumbnail_plan")))
    root = Path(options["out_dir"])
    _require(not root.is_symlink(), "The thumbnail staging folder cannot be a symbolic link.")
    root.mkdir(parents=True, exist_ok=True)
    prepared = {}
    with tempfile.TemporaryDirectory(prefix="install-", dir=root) as temporary:
        try:
            sources = options["in_paths"].splitlines()
            for index, (name, source) in enumerate(zip(_addon_list(params.get("addon")), sources)):
                _require(not job.should_stop(), "Thumbnail preparation was cancelled before installation.")
                job.log("[costume] Preparing high-quality 3D thumbnail: " + name)
                try:
                    result = mod_thumbnail_replace.replace(source, temporary, provider(source),
                        size=256, variant="auto", should_stop=job.should_stop)
                except (ValueError, OSError) as error:
                    raise ValueError(name + ": " + str(error)) from error
                prepared[name] = result
                job.log("COSTUME_INSTALL_THUMBNAIL " + json.dumps({key: result[key] for key in
                    ("source_sha256", "thumbnail_sha256", "character_id", "quality", "originals_preserved")}, sort_keys=True))
                job.progress(index + 1, len(sources))
            _require(not job.should_stop(), "Thumbnail preparation was cancelled before installation.")
            for name, result in prepared.items():
                _require(not job.should_stop(), "Thumbnail preparation was cancelled before installation.")
                _require(_file_sha256(result["source_path"]) == result["source_sha256"],
                         "The selected costume ZIP changed after its thumbnail was rendered: " + name)
                _require(_file_sha256(result["output_path"]) == result["sha256"],
                         "The prepared thumbnail ZIP changed before installation: " + name)
            _require(not job.should_stop(), "Thumbnail preparation was cancelled before installation.")
            yield prepared
        finally:
            _remove_plain_copies(root)
            # Legacy installers scan their own folders. Remove only our unique,
            # byte-identical staging copies; uploaded ZIPs are never changed.
            for result in prepared.values():
                name = Path(result["output_path"]).name
                for folder in _dirs(INSTALLERS["costume"]):
                    copy = Path(folder) / name
                    try:
                        if not copy.is_symlink() and copy.is_file() and _file_sha256(copy) == result["sha256"]:
                            copy.unlink()
                    except OSError:
                        pass
