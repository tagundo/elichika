"""Read the actual beam and stage draw state at the verified 0540 flare frame."""

import argparse
from pathlib import Path

from PIL import Image

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, forwarded, ready_tool, verify_catalog
from signed_original_post_observer import observe as observe_native
from verify_signed_0540_costume_selection import CLONE, save
from verify_signed_0540_shader_pair import matrix_delta, paused_capture, worker_ready
from verify_signed_0540_shared_lighting import package_files
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, stage_motion_receipt
from verify_signed_stage_document_picker import UPDATE_FILE, WEB_PREVIEW, install_through_picker, observe, registry, seed_document


FLARE_SECONDS = 5.917
EVEN_TICK_SECONDS = 5.908333
REFERENCE_SECONDS = 15.55


def white_fraction(path):
    with Image.open(path) as frame:
        rgb = frame.convert('RGB')
        left = rgb.crop((0, 0, rgb.width // 2, rgb.height))
        return sum(min(pixel) >= 245 for pixel in left.getdata()) / (left.width * left.height)


def run_samples(device, pid, args, report):
    worker, _ = wait_for('the signed Original Stage worker', lambda: worker_ready(device, pid), 150)
    device.require_same_apk_uid(pid, worker)
    args.frames.mkdir(mode=0o700)
    samples = report['samples']

    def stable_viewport():
        previous = None

        def current():
            nonlocal previous
            ensure(device.renderer_pid(pid) == worker, 'The Original worker changed during the held draw')
            viewport = device.worker_viewport(pid)
            settled = viewport and viewport == previous and any(APP in window for window in device.window_focus())
            previous = viewport
            return viewport if settled else None

        return wait_for('a stable visible Stage viewport for the same worker', current, 15, interval=.2)

    with observe_native(device, worker, args.apk, args.post_observer_toolkit, args.post_observer_server,
                        held_face=True) as native:
        def capture(label, seconds, mode):
            def controlled(operation, *values):
                if operation == 'arm':
                    return native(operation, *values, mode)
                result = native(operation, *values)
                if operation == 'read':
                    reading = next((row for row in reversed(result) if row.get('flare') and row.get('clock')), None)
                    if reading:
                        report.setdefault('nativeReadbacks', {})[label] = {
                            'clock': reading['clock'], 'flare': reading['flare'],
                        }
                return result
            frame = paused_capture(device, pid, args, label, CLONE, args.pack_shader, seconds, worker, stable_viewport, controlled)
            frame['leftWhiteFraction'] = white_fraction(args.frames / frame['name'])
            ensure({beam['slot'] for beam in frame['flare']['beams']} == {2, 4}, 'The two authored beam draws were not observed')
            samples[label] = frame
            save(args.report, report)
            return frame

        baseline = capture('flare-baseline', FLARE_SECONDS, 'baseline')
        ensure(baseline['flare']['inventory'].get('scanned', 0) > 0, 'The visible stage material inventory could not be read')

        def enabled(frame, select):
            return {draw['id'] for draw in select(frame['flare']) if draw['active'] and draw['enabled']}

        def trial(label, mode, select):
            active = enabled(baseline, select)
            if not active:
                return None
            hidden = capture(f'{label}-hidden', FLARE_SECONDS, mode)
            restored = capture(f'{label}-restored', FLARE_SECONDS, 'observed')
            for frame in (hidden, restored):
                ensure(abs(frame['renderedSeconds'] - baseline['renderedSeconds']) <= .002
                       and frame['viewport'] == baseline['viewport']
                       and max(matrix_delta(baseline['camera'], frame['camera']).values()) <= .004,
                       'The original camera moved between the A/B captures')
            ensure(not enabled(hidden, select) and set(hidden['flare']['hiddenRenderers']) == active
                   and enabled(restored, select) == active,
                   'The isolated visibility override or restoration did not reach the matched actual draw')
            return {'baselineWhite': baseline['leftWhiteFraction'], 'hiddenWhite': hidden['leftWhiteFraction'],
                    'restoredWhite': restored['leftWhiteFraction'], 'renderers': sorted(active)}

        report['enabledAtFlare'] = [beam['slot'] for beam in baseline['flare']['beams'] if beam['active'] and beam['enabled']]
        report['beamAB'] = trial('beam', 'hidden', lambda flare: flare['beams'])
        report['overlayAB'] = trial('overlay', 'overlay-hidden', lambda flare: flare['overlay']['draws'])
        capture('flare-even-tick', EVEN_TICK_SECONDS, 'observed')
        capture('flare-reference', REFERENCE_SECONDS, 'baseline')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('apk', 'pack', 'capture', 'report', 'frames', 'post-observer-server', 'post-observer-toolkit'):
        cli.add_argument(f'--{name}', required=True, type=Path)
    for name in ('serial', 'apk-sha256', 'pack-sha256', 'pack-catalog-sha256', 'pack-shader'):
        cli.add_argument(f'--{name}', required=True)
    args = cli.parse_args()
    report = {'status': 'IN_PROGRESS', 'phase': 'pins', 'apkSha256': args.apk_sha256,
              'packageSha256': args.pack_sha256, 'samples': {}, 'install': {}}
    try:
        _, motion = package_files(args.pack, args.pack_sha256, args.pack_catalog_sha256)
        device = Device('adb', args.serial, isolated_editor=True)

        def booted():
            device.run('connect', args.serial, required=False)
            return device.run('shell', 'getprop', 'sys.boot_completed', required=False).strip() == '1'

        wait_for('the disposable ARM64 Android boot', booted, 150)
        ensure(device.platform()['abi'] == 'arm64-v8a' and device.run('shell', 'id', '-u').strip() == '0'
               and not device.run('shell', 'pm', 'path', APP, required=False).strip(), 'Expected a clean ARM64 guest')
        device.run('shell', 'wm', 'size', '1600x1200')
        device.run('shell', 'wm', 'density', '160')
        user = android_user(device)
        root = f'/data/user/{user}/{APP}/files'
        args.base_apk, args.base_apk_sha256 = args.apk, args.apk_sha256
        report['phase'] = 'install-signed-G'
        install_signed(device, args)
        seed_document(device, args.pack, UPDATE_FILE, args.pack_sha256)
        device.run('shell', 'pm', 'grant', APP, 'android.permission.POST_NOTIFICATIONS')
        device.run('shell', 'appops', 'set', '--uid', APP, 'MANAGE_EXTERNAL_STORAGE', 'allow')
        device.run('shell', 'settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
        pid = launch_stage(device)
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed Stage tools', lambda: ready_tool(admin), 105)
            install_through_picker(device, editor, root, args.capture, UPDATE_FILE, None, report['install'], set())
            verify_catalog(catalog(editor))
            ensure(registry(device, root) == args.pack_catalog_sha256 and stage_motion_receipt(device, root) == motion,
                   'The G catalog and motion must match the exact package')
            report['catalogSha256'] = args.pack_catalog_sha256
            observe(device, 'the original 3D Stage', label=WEB_PREVIEW, seconds=210, enabled=True)
            report['phase'] = 'sample-renderers'
            run_samples(device, pid, args, report)
        report.update(status='PASS_SIGNED_0540_FLARE_DIAGNOSTIC', phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_FLARE_DIAGNOSTIC', failureType=type(error).__name__, issue=str(error)[:240])
        raise
    finally:
        save(args.report, report)


if __name__ == '__main__':
    main()
