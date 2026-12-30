"""Make installed costumes work in the Android and in the iOS game (costume_installed)."""
import costume_installed
import costume_prepare
from adminui import i18n
from adminui.serverctl import installation_server
from adminui.tools.common import capture_stdout
from adminui.tools.installers import CANCELLED, _language, _sentence, grouped, joined, restart_note, server_note
from addon_zip import AddonError
from costume_management import finish_versions
from unity_platforms import text

COMPLETED = "Installed costumes completed: {done} of {total} — {tail}"


def options(params):
    """The costumes that work in one game only; the page shows their number above the costume tools."""
    lang = params.get("lang")
    return [{"value": str(needed.suit.id), "label": _label(needed.suit, lang)} for needed in costume_installed.gaps() if needed]


def _label(suit, lang):
    from character_names import CHARACTERS
    return f"{CHARACTERS.get(suit.member, suit.member)} · {costume_installed.name(suit, lang)}"


def run(job, params):
    """The versions are made while the server still runs, then it stops for the few writes."""
    lang, chosen = _language(job), {str(number) for number in params.get("costumes") or () if number}
    finish_versions()  # what an interrupted run left
    found = [needed for needed in costume_installed.gaps(again=True) if not chosen or str(needed.suit.id) in chosen]
    lost = [costume_installed.name(needed.suit, lang) for needed in found if needed.lost and not needed]
    found, ready, made, told, lines, done = [needed for needed in found if needed], [], {}, [], [], set()
    with costume_prepare.session(language=lang) as versions:
        for number, needed in enumerate(found):
            if job.should_stop():
                return joined(i18n.tr(CANCELLED, lang), server_note(False, lang))
            label = _label(needed.suit, lang)
            job.log(f"[costume] Preparing {label} for the Android and the iOS game")
            with capture_stdout(job):  # it can download the original of a face
                ready.append((needed, label, *costume_installed.make(
                    needed, versions.folder, versions.original, room=versions.space(), done=made)))
            job.progress(number + 1, len(found))
        writes, restart = [item for item in ready if item[2] or item[0].card], bool(params.get("restart_server"))
        if writes:
            with installation_server(job.log, stop=params.get("stop_server", True), restart=restart) as server:
                if params.get("backup", True):
                    with capture_stdout(job):
                        costume_installed.back_up()
                for number, (needed, label, new, files, _) in enumerate(writes):
                    if job.should_stop():
                        server.restart_allowed = False
                        break
                    try:
                        costume_installed.put(needed.suit, new, files)
                    except AddonError as error:  # the game data is in use, or the disk is full
                        raise RuntimeError(f"{label}: {_sentence(error, job)}") from error
                    job.log(label)
                    job.progress(number + 1, len(writes))
                    done.add(needed)
            lines.append(i18n.tr(COMPLETED, lang).format(done=len(done), total=len(found), tail=restart_note(server, restart, lang)))
    for needed, label, new, _, notes in ready:
        if (new or needed.card) and needed not in done:
            continue  # cancelled
        told.append((label, costume_installed.verdict(needed.suit, notes)))
    lines += grouped(told, lang)
    if lost:
        lines.append(text("gone", lang, name=lost))
    return "\n".join(lines) or text("all_both", lang)
