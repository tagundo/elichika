"""Install a registered standalone playback gate into a disposable r8 checkout."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from textwrap import dedent, indent


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
R8 = "c04501f6ad25184dd63deadd9e976e835756ad2c"
sys.path.insert(0, str(REPO / "qa-mvdump"))
from apply_hooks import FOCUS_ANCHOR, hook_ocr, replace_once
from build_mvdump_agent import build


OBSERVER_ANCHOR = "  globalThis.QA_MVDUMP_EXT = Object.freeze("
DECK_TYPE_ANCHOR = 'mvNumber(mvBacking(vo,"LiveMvDeckType"))'
DECK_HELPER_ANCHOR = "function observeExistingMusicRowsAndMvTabs(screen,raycaster) {"
DECK_TARGET_ANCHOR = ";entry.target=mvUiTarget(button,screen,raycaster);}"
RAYCAST_ID_ANCHOR = 'firstName: text(maybe(hit, "get_name", null)), firstPath: hierarchy(transform(hit)) };'
CLIPPING_ANCHOR = 'function rectAndClipping(tr, screen) {\n    var canvas = canvasFor(tr), original = rawRect(tr, canvas, screen);'
UI_TARGET_ANCHOR = 'function mvUiTarget(object,screen,raycaster) {\n  var geometry = rectAndClipping(transform(object),screen), activity = active(object);'
STAGE_VO_ANCHOR = '    result.deckRoots.push(info);'
STAGE_VO_READ = """    info.selectedStageId=mvNumber(mvBacking(mvReadField(object,"selectedStage"),"StageId"));
    var options=mvBacking(mvBacking(vo,"StageVO"),"SelectableStageVOs");
    if (options && typeof options.length==="number" && options.length<=8) {
      info.stageOptions=[];
      for (var i=0;i<options.length;i++) info.stageOptions.push(mvNumber(mvBacking(options.get(i),"StageId")));
      if (info.liveMasterId===93000 && info.selectedStageId!==1000601)
        info.pickerTarget=standaloneStageTarget(object,info,options,screen,raycaster);
    }
"""
DECK_TARGET_READ = """;entry.target=mvUiTarget(button,screen,raycaster);
          entry.target.interactable=interactable(button);
          Object.assign(entry.target, standaloneDeckControl(button));
          if (entry.deckType===1 && entry.toggle && entry.toggle.isOn===false)
            entry.nativeArea=standaloneDeckArea(button,entry.target,screen,raycaster,info.path);
        }
"""
DECK_TYPE_HELPER = """function standaloneDeckType(vo) {
  var nullable = mvBacking(vo,"LiveMvDeckType");
  if (mvReadField(nullable,"has_value") !== true) return null;
  var type = numericField(nullable,"value");
  return Number.isInteger(type) ? type : null;
}
"""
DECK_INTERIOR_HELPER = """function standaloneDeckControl(button) {
  var colleague=mvReadField(button,"colleague");
  // OnPointerDown acquires the submit lock before the click handler can run.
  return {nativeClickable:maybe(button,"get_Clickable",null),
          nativeSubmitHeld:exists(colleague)?maybe(colleague,"get_IsEnable",null):null};
}
function standaloneDeckArea(button,target,screen,raycaster,tabGroupPath) {
  var area=mvReadField(button,"raycastArea");
  var result={present:exists(area),point:null,firstHit:"unavailable"};
  if (!result.present) return result;
  try {
    var receiverId=String(instanceId(gameObject(button)));
    result.graphicTarget=maybe(area,"get_raycastTarget",null);
    var conventional=mvUiTarget(area,screen,raycaster);
    var projection=standaloneAreaProjection(area);
    result.eventCameraKnown=projection!==null;
    result.target=projection ? mvUiTarget(area,screen,raycaster,projection) : conventional;
    if (projection) {
      result.eventCameraIsNull=!exists(projection.camera);
      var expected=conventional.center, actual=result.target.center;
      result.eventCameraCenterMatches=Math.abs(expected.x-actual.x)<=1 && Math.abs(expected.y-actual.y)<=1;
    }
    var areaTarget=result.target;
    if (!areaTarget.active || !areaTarget.enabled || !areaTarget.visible || !areaTarget.groupsInteractable ||
        !areaTarget.blocksRaycasts || result.graphicTarget!==true || typeof raycaster.inspect!=="function") return result;
    var execute=findClass("UnityEngine.EventSystems.ExecuteEvents",true);
    var down=findClass("UnityEngine.EventSystems.IPointerDownHandler",true);
    var click=findClass("UnityEngine.EventSystems.IPointerClickHandler",true);
    if (!execute || !down || !click) return result;
    var getHandler=execute.method("GetEventHandler",1);
    var box=areaTarget.visibleBounds, width=box.right-box.left, height=box.bottom-box.top;
    if (width<4 || height<4) return result;
    var fractions=[0.5,0.25,0.75];
    result.areaSamples=0;
    result.blockedSamples=0;
    for (var y=0;y<fractions.length;y++) for (var x=0;x<fractions.length;x++) {
      var point={x:Math.round(box.left+width*fractions[x]),y:Math.round(box.top+height*fractions[y])};
      if (!(point.x>box.left && point.x<box.right && point.y>box.top && point.y<box.bottom)) continue;
      result.areaSamples++;
      var query=raycaster.inspect(point), firstPath=String(query.proof.firstPath || "");
      var kind="empty";
      if (exists(query.hit)) {
        if (descendsFrom(query.hit,area)) {
          var downOwner=getHandler.inflate(down).invoke(query.hit);
          var clickOwner=getHandler.inflate(click).invoke(query.hit);
          if (exists(downOwner) && exists(clickOwner) && String(instanceId(downOwner))===receiverId &&
              String(instanceId(clickOwner))===receiverId) {
            result.firstHit="original-receiver";
            if (target.nativeClickable===true && target.nativeSubmitHeld===false) result.point=point;
            return result;
          }
          kind="area-without-button-receiver";
        } else if (/(popup|dialog)/i.test(firstPath)) kind="popup";
        else if (/(blocker|blocking|fade|loading)/i.test(firstPath)) kind="scene-blocker";
        else if (tabGroupPath && firstPath.indexOf(tabGroupPath+"/")===0) kind="other-deck-control";
        else kind="other-surface";
      }
      if (x===0 && y===0) {
        result.firstHit=kind;
        if (kind==="scene-blocker" || kind==="popup") {
          result.blockerId=String(instanceId(query.hit));
          var path=firstPath.toLowerCase().split("/"), name=path[path.length-1];
          result.blockerOwner={"inputblocker back":"back", "inputblocker transition":"transition",
            "inputblocker":"input", "screenblocker":"screen", "fade":"fade", "loading":"loading"}[name] || "other";
          result.blockerScope=tabGroupPath && firstPath.indexOf(tabGroupPath+"/")===0 ? "tab-group" :
            path.some(function(part){return /(?:popup|popupview|dialog|dialogview)$/.test(part);}) ? "popup" :
            path.some(function(part){return part.indexOf("livemvdeckselect")>=0;}) ? "deck" : "outside-deck";
        }
      }
      if (result.blockerId && exists(query.hit) && String(instanceId(query.hit))===result.blockerId)
        result.blockedSamples++;
    }
  } catch (_) { result.firstHit="unavailable"; result.point=null; }
  return result;
}
function standaloneAreaProjection(area) {
  try {
    var canvas=call(area,"get_canvas"), type=findClass("UnityEngine.UI.GraphicRaycaster",true);
    if (!exists(canvas) || !type) return null;
    var graphicRaycaster=component(gameObject(canvas),type);
    if (!exists(graphicRaycaster) || call(graphicRaycaster,"get_isActiveAndEnabled")!==true) return null;
    var camera=call(graphicRaycaster,"get_eventCamera");
    return {camera:exists(camera)?camera:nullObject()};
  } catch (_) { return null; }
}
function standaloneStageTarget(root,info,options,screen,raycaster) {
  var index=info.stageOptions.indexOf(1000601);
  if (options.length!==3 || index<0 || info.stageOptions.lastIndexOf(1000601)!==index) return {status:"options"};
  var locked=mvBacking(options.get(index),"IsLocked");
  if (locked!==false) return {status:locked===true?"locked":"unknown-lock"};
  var stages=mvReadField(root,"stageInformation"), settings=mvReadField(stages,"consumedSettings");
  if (!settings || settings.length!==options.length) return {status:"settings"};
  var settingButton=mvReadField(settings.get(index),"button");
  if (!exists(settingButton)) return {status:"setting-button"};
  var group=mvReadField(stages,"toggleGroup"), toggles=mvReadField(group,"toggles"), grouped=mvReadField(toggles,"_items");
  var toggle=grouped && grouped.length>index ? grouped.get(index) : null;
  if (!exists(toggle) || mvReadField(toggles,"_size")!==settings.length) return {status:"toggle-group"};
  var button=mvReadField(toggle,"button");
  if (!exists(button)) return {status:"group-button"};
  var settingId=String(instanceId(settingButton));
  if (settingId!==String(instanceId(toggle)) && settingId!==String(instanceId(button))) return {status:"different-button"};
  var target=mvUiTarget(button,screen,raycaster);
  Object.assign(target,standaloneDeckControl(button));
  return {status:"observed", index:index, toggle:{isOn:mvReadField(toggle,"isOn")}, target:target,
          nativeArea:standaloneDeckArea(button,target,screen,raycaster,info.path)};
}
"""
DECK_ANCHOR = "            if choose(tree, [r'^PlayButton$'], 'start-mv'):\n"
DECK_PLAY = """            native_picker_ready = (os.getenv('REGISTERED_EXPECT_NATIVE_PICKER') != '1'
                                   or (deck_observation['nativePickerVerified'] is True
                                       and (not prefer_same_scene or same_scene_selected
                                            or deck_observation['sameScenePickerFallback'])))
            native_play_ready = deck_live == TARGET and original is True and native_picker_ready
            if native_play_ready:
                from entry_diagnostics import native_catalog_receipt, read_catalog_probe, read_entry_marker
                if context.get('host') is not None and not state.get('exception_watch_attempted'):
                    state['exception_watch_attempted'] = True
                    expectation = read_catalog_probe(os.getenv('REGISTERED_STANDALONE_FIXTURE'))
                    if expectation:
                        try:
                            observed = rpc(lambda: agent.exports_sync.registeredassetcatalog(expectation), timeout=8)
                            result['native_asset_catalog'] = native_catalog_receipt(observed)
                        except Exception:
                            result['native_asset_catalog'] = {}
                    try:
                        rpc(lambda: agent.exports_sync.registeredarmexception(), timeout=6)
                    except Exception:
                        pass
                state['native_play_marker'] = read_entry_marker(context.get('host'), sh)
            if native_play_ready and choose(tree, [r'^PlayButton$'], 'start-mv'):
"""
DECK_PROOF = "                result['mv_selection']['deck'] = dict(deck, verified=deck_live == TARGET, t=round(time.monotonic() - started))\n"
CONFIRM_CONTROLS = "[r'^ButtonPositive[MLS]?$', r'^(?:OK|Ok|Yes|Close|Confirm|Download|Start|Skip|Next)$', r'^CloseButton$', r'^ButtonClose$']"
CONFIRM_ANCHOR = "        if choose(scoped, " + CONFIRM_CONTROLS + ",\n                  'generic-confirm', cooldown=12):\n"
CONFIRM_HELPER = "    def confirm_popup(tree):\n        return choose(tree, " + CONFIRM_CONTROLS + ", 'generic-confirm', cooldown=12)\n\n"
TEXT_CONTROL_ANCHOR = "    def text_control(tree, path, text):\n"
DECK_GATE = """            from registered_replay import (
                DECK_WAIT_SECONDS, SAME_SCENE_PICKER_WAIT_SECONDS, deck_evidence, deck_popup_controls, display_evidence, original_tab,
                original_tab_point, stable_tab_point, stage_tab_point,
            )
            original, _ = original_tab(mv, TARGET)
            now = time.monotonic()
            waiting = now - state.setdefault('registered_deck_entered', now)
            deck_observation = deck_evidence(mv, TARGET, original, waiting, tree['nodes'])
            result['registered_deck'] = deck_observation
            popup = deck_popup_controls(tree)
            deck_observation['popupVisible'] = any(node.get('visible') is True for node in popup['nodes'])
            deck_observation['popupConfirms'] = state.get('registered_deck_popup_confirms', 0)
            deck_observation['pointerTaps'] = state.get('registered_deck_pointer_taps', 0)
            deck_observation['initialOriginalSelected'] = state.setdefault('registered_deck_initial_original', original is True)
            deck_observation['pointerReceiverVerified'] = deck_observation['pointerTaps'] == 1
            deck_observation['stagePointerTaps'] = state.get('registered_stage_pointer_taps', 0)
            deck_observation['stagePointerReceiverVerified'] = deck_observation['stagePointerTaps'] == 1
            prefer_same_scene = os.getenv('REGISTERED_PREFER_SAME_SCENE_PICKER', '1') == '1'
            same_scene_selected = deck_observation['nativeSelectedStage'] == 1000601
            same_scene_needed = (original is True and deck_observation['nativePickerSlotsVerified'] is True
                                 and os.getenv('REGISTERED_EXPECT_NATIVE_PICKER') == '1' and not same_scene_selected
                                 and (prefer_same_scene or not deck_observation['nativePickerVerified']))
            default_unavailable = (not prefer_same_scene and deck_observation['nativePickerSlotsVerified'] is True
                                   and not deck_observation['nativePickerVerified'])
            if original is True:
                state.setdefault('registered_initial_stage', deck_observation['nativeSelectedStage'])
            deck_observation['nativeInitialPickerStage'] = state.get('registered_initial_stage')
            deck_observation['defaultStageUnavailable'] = default_unavailable or state.get('registered_default_stage_unavailable', False)
            state['registered_default_stage_unavailable'] = deck_observation['defaultStageUnavailable']
            stage_wait = now - state.setdefault('same_scene_picker_started', now) if same_scene_needed else 0
            deck_observation['sameScenePickerWaitSeconds'] = stage_wait
            deck_observation['sameScenePickerFallback'] = same_scene_needed and stage_wait >= SAME_SCENE_PICKER_WAIT_SECONDS
            if waiting >= DECK_WAIT_SECONDS:
                result.update(status='BLOCKED_BEFORE_MV', blocked_reason='Native Original deck or Play control did not resolve')
                save()
                return result
            if deck_observation['popupVisible'] and confirm_popup(popup):
                state['registered_deck_popup_confirms'] = deck_observation['popupConfirms'] + 1
                deck_observation['popupConfirms'] = state['registered_deck_popup_confirms']
                save()
                time.sleep(4)
                continue
            select_original = original is not True and deck_observation['pointerTaps'] == 0
            select_stage = (same_scene_needed and not deck_observation['sameScenePickerFallback']
                            and deck_observation['stagePointerTaps'] == 0)
            if deck_live == TARGET and not deck_observation['popupVisible'] and (select_original or select_stage):
                resolve_point = stage_tab_point if select_stage else original_tab_point
                first = resolve_point(tree, TARGET)
                geometry = state.get('registered_deck_geometry')
                if first or geometry is None:
                    deck_screen = tree.get('screen') or {}
                    geometry = display_evidence(deck_screen, context['native'], device, semantics.unity_surface_bounds)
                    state['registered_deck_geometry'] = geometry
                deck_observation.update(geometry)
                if first and geometry['nativeSurfaceMatches'] and geometry['screenshotMatches']:
                    save()
                    second = rpc(lambda: agent.exports_sync.snapshot({'maxNodes': 1500, 'featureRegion': 'GL'}), timeout=8)
                    point = stable_tab_point(first, resolve_point(second, TARGET))
                    captured = time.monotonic()
                    if point is not None and captured - now < 20:
                        lifetime_check(identity, 'verify-native-stage-receiver' if select_stage else 'verify-original-tab-raycast-receiver')
                        if time.monotonic() - captured < 5:
                            if select_stage:
                                tap(*point, 'select-original-stage-pointer')
                                state['registered_stage_pointer_taps'] = 1
                                deck_observation.update(stagePointerTaps=1, stagePointerReceiverVerified=True)
                            else:
                                tap(*point, 'select-original-deck-pointer')
                                state['registered_deck_pointer_taps'] = 1
                                deck_observation.update(pointerTaps=1, pointerReceiverVerified=True)
                            save()
                            time.sleep(2)
                            continue
            elif 'registered_deck_geometry' in state:
                deck_observation.update(state['registered_deck_geometry'])
"""
DECK_PLAY_RECEIPT = "                write_json('mv-deck-select-play.json', tree)\n"
DECK_PLAY_WAIT = DECK_PLAY_RECEIPT + "                time.sleep(8)\n                continue\n"
PLAYBACK_GATE = dedent("""\
    from registered_replay import run_registered
    return run_registered(dict(agent=lambda: agent, rpc=rpc, release_observers=release_observers,
        lifetime=lambda where: lifetime_check(identity, where), identity=identity, result=result,
        save=save, sh=sh, package=package, entry_marker=state.get('native_play_marker', {}),
        exception_watch_attempted=state.get('exception_watch_attempted') is True))
""")
HOME_READY = "    result['native_download'] = reach_settled_home(context)\n"
HOME_STOP = "    return result['native_download']\n"
HOME_STATUS = "'NATIVE_HOME_CANDIDATE_FOR_READ_ONLY_SCENE_VERIFICATION',"
HOME_MAIN_ANCHOR = "    home_proof, home_build = native_main_proof('home')\n"
HOME_MAIN_RETRY = """    from unity_main_tid import TidProofError
    for attempt in range(1, 5):
        result['native_main_proof_attempts'] = attempt
        try:
            home_proof, home_build = native_main_proof('home')
            break
        except TidProofError:
            if attempt == 4:
                raise
            time.sleep(.8)
"""
DECK_STATUS = "'NATIVE_ORIGINAL_DECK_VERIFIED',"
DECK_STOP = """            if deck_live == TARGET and original is True:
                result['mv_selection']['deck'] = dict(deck, verified=True, originalDeck=True)
                result['status'] = 'NATIVE_ORIGINAL_DECK_VERIFIED'
                save()
                return result
"""
DOWNLOAD_ANALYSIS = (
    "                    observed['observations']['settings_caption_ocr_transforms']="
    "metadata.get('settings_caption_ocr_transforms',[])\n"
)
DOWNLOAD_CAPTION_FALLBACK = """                if phase=='settings' and observed['state'] in (
                        'blocked-settings-caption-context','blocked-settings-regular-light-identity'):
                    from standalone_settings import recover_scroll, recover_settings_captions
                    observed=recover_settings_captions(image,metadata,observed,ocr_words,analyze)
                    if scrolls==1 and first_scroll is not None and 'choose-light' not in seen:
                        observed=recover_scroll(observed,first_scroll)
"""
DOWNLOAD_SETTINGS_START = "    settings_progress=SettingsProgress(began)\n"
DOWNLOAD_SCROLL_INPUT = "            scrolls+=1\n"


def registered_focus(focus, *, stop_at_home=False, stop_at_deck=False):
    focus, _ = replace_once(focus, TEXT_CONTROL_ANCHOR, CONFIRM_HELPER + TEXT_CONTROL_ANCHOR, "Native popup controls")
    focus, _ = replace_once(focus, CONFIRM_ANCHOR, "        if scene != 'LiveMvDeckSelect' and confirm_popup(scoped):\n",
                            "Normal popup controls outside the registered deck")
    if stop_at_deck:
        ordinary_play = DECK_ANCHOR + "                mv_clock['play_tap'] = time.monotonic()\n" + DECK_PROOF + DECK_PLAY_WAIT
        focus, _ = replace_once(focus, ordinary_play, DECK_GATE + DECK_STOP, "Native Original deck probe gate")
    else:
        focus, _ = replace_once(focus, DECK_ANCHOR, DECK_GATE + DECK_PLAY, "Original deck gate")
        focus, _ = replace_once(focus, DECK_PROOF, DECK_PROOF + "                result['mv_selection']['deck']['originalDeck'] = True\n",
                                "Original deck receipt")
        focus, _ = replace_once(focus, DECK_PLAY_WAIT, DECK_PLAY_RECEIPT + indent(PLAYBACK_GATE, " " * 16),
                                "Immediate registered playback gate")
        focus, _ = replace_once(focus, FOCUS_ANCHOR, indent(PLAYBACK_GATE, " " * 4) + FOCUS_ANCHOR,
                                "Standalone playback gate for an already active scene")
    if stop_at_home:
        focus, _ = replace_once(focus, HOME_READY, HOME_READY + HOME_STOP, "Stock Home candidate gate")
    focus, _ = replace_once(focus, HOME_MAIN_ANCHOR, HOME_MAIN_RETRY, "Retry the same strict UnityMain proof")
    compile(focus, "mv_export_focus.py", "exec")
    return focus


def standalone_download_driver(driver):
    driver, _ = replace_once(driver, DOWNLOAD_ANALYSIS, DOWNLOAD_ANALYSIS + DOWNLOAD_CAPTION_FALLBACK,
                             "Standalone settings caption fallback")
    driver, _ = replace_once(driver, DOWNLOAD_SETTINGS_START, DOWNLOAD_SETTINGS_START + "    first_scroll=None\n",
                             "Standalone settings scroll history")
    driver, _ = replace_once(driver, DOWNLOAD_SCROLL_INPUT,
                             "            if scrolls==0:first_scroll=second\n" + DOWNLOAD_SCROLL_INPUT,
                             "Remember the first verified settings scroll")
    compile(driver, "native_download_driver.py", "exec")
    return driver


def standalone_observer(bundle):
    source, _ = replace_once(bundle.decode("utf-8"), DECK_TYPE_ANCHOR, "standaloneDeckType(vo)", "Nullable deck type")
    source, _ = replace_once(source, DECK_TARGET_ANCHOR, DECK_TARGET_READ, "Current Original tab hit targets")
    source, _ = replace_once(source, DECK_HELPER_ANCHOR, DECK_TYPE_HELPER + DECK_INTERIOR_HELPER + DECK_HELPER_ANCHOR,
                             "Deck type and hit readers")
    source, _ = replace_once(source, RAYCAST_ID_ANCHOR, 'firstId: String(instanceId(hit)), '+RAYCAST_ID_ANCHOR,
                             "Private raycast object identity")
    source, _ = replace_once(source, STAGE_VO_ANCHOR, STAGE_VO_READ + STAGE_VO_ANCHOR, "Native selected stage and slots")
    source, _ = replace_once(source, CLIPPING_ANCHOR,
                             CLIPPING_ANCHOR.replace('tr, screen)', 'tr, screen, projection)', 1)
                             .replace('= canvasFor(tr)', '= projection || canvasFor(tr)', 1),
                             "Optional native GraphicRaycaster projection")
    source, _ = replace_once(source, UI_TARGET_ANCHOR,
                             UI_TARGET_ANCHOR.replace('screen,raycaster)', 'screen,raycaster,projection)', 1)
                             .replace('transform(object),screen)', 'transform(object),screen,projection)', 1),
                             "Pass the native GraphicRaycaster projection")
    return source.encode("utf-8")


def prepare(toolkit, *, stop_at_home=False, stop_at_deck=False):
    head = subprocess.check_output(["git", "-C", toolkit, "rev-parse", "HEAD"], text=True).strip()
    if head != R8:
        raise ValueError("Use the pinned standalone GL toolkit checkout.")
    qa = toolkit / "qa"
    focus = registered_focus((REPO / "qa-mv/mv_export_focus.py").read_text(encoding="utf-8"),
                             stop_at_home=stop_at_home, stop_at_deck=stop_at_deck)
    download_driver = qa / "native_download_driver.py"
    download = standalone_download_driver(download_driver.read_text(encoding="utf-8"))

    ocr_input = qa / "native_ocr_control.py"
    ocr, _ = hook_ocr(ocr_input.read_text(encoding="utf-8"))
    statuses = (HOME_STATUS if stop_at_home else DECK_STATUS if stop_at_deck else "")
    statuses += "'REGISTERED_STANDALONE_VERIFIED',"
    ocr, _ = replace_once(ocr, "'RUNTIME_DUMPED',", statuses, "Standalone success status")
    account = "        if report['status'] in ('PARTIAL_NATIVE_STARTUP_PROGRESS',"
    proof = "        if report['status'] in (" + statuses + "'PARTIAL_NATIVE_STARTUP_PROGRESS',"
    ocr, _ = replace_once(ocr, account, proof, "Standalone authentication proof")
    compile(ocr, "native_ocr_control.py", "exec")

    base = (REPO / "qa-mvdump/mv_runtime_dump.js").read_text(encoding="utf-8")
    observer = (HERE / "registered_observer.js").read_text(encoding="utf-8")
    extension, _ = replace_once(base, OBSERVER_ANCHOR, observer + "\n" + OBSERVER_ANCHOR, "Standalone observer extension")
    local_extension = qa / "private-registered-extension.js"
    with local_extension.open("x", encoding="utf-8") as temporary:
        temporary.write(extension)
    bundle, _ = build(qa, local_extension)
    local_extension.unlink()
    for name in ("mv_export_focus.py", "registered_replay.py", "entry_diagnostics.py", "standalone_settings.py",
                 "unity_ui.registered.bundle.js"):
        if (qa / name).exists():
            raise ValueError("Use a fresh disposable toolkit checkout.")
    (qa / "mv_export_focus.py").write_text(focus, encoding="utf-8")
    (qa / "unity_ui.registered.bundle.js").write_bytes(standalone_observer(bundle))
    shutil.copyfile(HERE / "registered_replay.py", qa / "registered_replay.py")
    shutil.copyfile(HERE / "entry_diagnostics.py", qa / "entry_diagnostics.py")
    shutil.copyfile(REPO / "qa-mvdump/mvdump_prefs.py", qa / "mvdump_prefs.py")
    shutil.copyfile(HERE / "standalone_settings.py", qa / "standalone_settings.py")
    download_driver.write_text(download, encoding="utf-8")
    ocr_input.write_text(ocr, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolkit", type=Path, required=True)
    parser.add_argument("--stop-at-home", action="store_true")
    parser.add_argument("--stop-at-deck", action="store_true")
    args = parser.parse_args()
    prepare(args.toolkit.resolve(strict=True), stop_at_home=args.stop_at_home, stop_at_deck=args.stop_at_deck)


if __name__ == "__main__":
    main()
