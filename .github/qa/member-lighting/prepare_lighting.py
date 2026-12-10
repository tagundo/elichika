"""Install the member-lighting MV watcher into a disposable standalone GL toolkit checkout (QA only).

Derived from .github/qa/same-member/prepare_same_member.py; only the observer, the watcher module and
the self-checks differ. This reuses the verified standalone route at the pinned standalone QA commit (prepare_toolkit.py),
with four changes, applied as exact one-time anchor edits:
- the deck tab gate may select the Custom tab (deckType 2), not only the Original tab;
- the existing pre-Play exception arming also arms a generic managed-exception counter;
- the playback gate passes the device, deck tree and popup helper to the watcher;
- registered_replay.run_registered is replaced by same_member_watch.run_same_member.
"""

import argparse
import importlib.util
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
DECK_TYPE_OLD = "if (entry.deckType===1 && entry.toggle && entry.toggle.isOn===false)"
DECK_TYPE_NEW = "if ((entry.deckType===1 || entry.deckType===2) && entry.toggle && entry.toggle.isOn===false)"
MARKER_LINE = "                state['native_play_marker'] = read_entry_marker(context.get('host'), sh)\n"
ARM = MARKER_LINE + """                if not state.get('same_member_armed'):
                    state['same_member_armed'] = True
                    try:
                        result['same_member_arm'] = rpc(lambda: agent.exports_sync.samememberarm(), timeout=20)
                    except Exception as error:
                        result['same_member_arm'] = {'error': type(error).__name__, 'message': str(error)[:200]}
"""
GATE_OLD = "    exception_watch_attempted=state.get('exception_watch_attempted') is True))\n"
GATE_NEW = ("    exception_watch_attempted=state.get('exception_watch_attempted') is True,\n"
            "    device=device, evidence=evidence, host=context.get('host'), deck_tree=locals().get('tree'),\n"
            "    confirm_popup=confirm_popup))\n")
OVERRIDE = """

# Member-lighting MV QA (disposable copy only): select the scenario's deck tab and watch the lighting.
import lighting_watch as _same_member_watch
_original_tab = _same_member_watch.scenario_tab
run_registered = _same_member_watch.run_same_member
"""


def exact(text, old, new, label):
    if text.count(old) != 1 or text.count(new) != 0:
        raise SystemExit(f"{label}: anchor count {text.count(old)}, replacement count {text.count(new)}")
    return text.replace(old, new, 1)


def load_standalone(standalone_root):
    path = standalone_root / "qa/native-mv/standalone/prepare_toolkit.py"
    spec = importlib.util.spec_from_file_location("standalone_prepare_toolkit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def prepare(toolkit, standalone_root):
    pt = load_standalone(standalone_root)
    pt.DECK_TARGET_READ = exact(pt.DECK_TARGET_READ, DECK_TYPE_OLD, DECK_TYPE_NEW, "Custom tab hit target")
    pt.DECK_PLAY = exact(pt.DECK_PLAY, MARKER_LINE, ARM, "Exception counter arming")
    pt.PLAYBACK_GATE = exact(pt.PLAYBACK_GATE, GATE_OLD, GATE_NEW, "Playback gate context")
    observer = (HERE / "lighting_observer.js").read_text(encoding="utf-8")
    original_build = pt.build

    def build(qa, extension):
        text = extension.read_text(encoding="utf-8")
        text = exact(text, pt.OBSERVER_ANCHOR, observer + "\n" + pt.OBSERVER_ANCHOR, "Member-lighting observer")
        extension.write_text(text, encoding="utf-8")
        return original_build(qa, extension)

    pt.build = build
    pt.prepare(toolkit)
    qa = toolkit / "qa"
    if (qa / "lighting_watch.py").exists() or (qa / "same_member_watch.py").exists():
        raise SystemExit("Use a fresh disposable toolkit checkout.")
    shutil.copyfile(HERE / "lighting_watch.py", qa / "lighting_watch.py")
    replay = qa / "registered_replay.py"
    replay.write_text(replay.read_text(encoding="utf-8") + OVERRIDE, encoding="utf-8")
    bundle = (qa / "unity_ui.registered.bundle.js").read_text(encoding="utf-8")
    focus = (qa / "mv_export_focus.py").read_text(encoding="utf-8")
    checks = {"observer": bundle.count("rpc.exports.samemembermaterials") == 1,
              "lighting": all(bundle.count(f"rpc.exports.{name} = ") == 1
                              for name in ("lightingstatus", "lightingarm", "lightingmaterials")),
              "customTab": bundle.count(DECK_TYPE_NEW) == 1,
              "arm": focus.count("samememberarm") == 1,
              "gate": focus.count("confirm_popup=confirm_popup))") == 2}
    if not all(checks.values()):
        raise SystemExit(f"Member-lighting toolkit edits are incomplete: {checks}")
    print(f"member-lighting toolkit prepared: {checks}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolkit", type=Path, required=True)
    parser.add_argument("--standalone-root", type=Path, required=True,
                        help="Checkout of the pinned standalone QA commit (qa/native-mv/standalone, qa-mv, qa-mvdump).")
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    prepare(args.toolkit.resolve(strict=True), args.standalone_root.resolve(strict=True))


if __name__ == "__main__":
    main()
