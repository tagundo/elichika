"""Observe default skirt playback from the beginning and after an ordinary seek."""
import json

from capture_signed_original_stage import APP, PLAY, SEEK_ACK, live_clock, seek, worker_ready
from editor_transport_qa import ensure, wait_for
from signed_original_post_observer import observe


def native_seek(device, worker, time, tree, select, tap):
    old = {row[1] for row in SEEK_ACK.finditer(device.native_mv_log(worker))}
    held = seek(device, time, tree, select, tap)

    def fresh_ack():
        for row in reversed(list(SEEK_ACK.finditer(device.native_mv_log(worker)))):
            token, requested, director, audio = row.groups()
            if token not in old and abs(float(requested) - held) < .045 and abs(float(director) - held) < .06 \
                    and abs(int(audio) / 1000 - held) < .09:
                return {'token': int(token), 'director': float(director), 'audioMs': int(audio)}
        return None

    return wait_for('the fresh native director/audio seek', fresh_ack, 15)


def sample_playback(device, worker, bridge, phase, anchor, tree, select, tap):
    play = select(tree(device), label=PLAY, enabled=True)
    ensure(play is not None, 'The actual Stage Play control must be active')
    old_tokens = {row[1] for row in SEEK_ACK.finditer(device.native_mv_log(worker))}
    arm = bridge('arm', phase, anchor)
    failure = None
    try:
        tap(device, play)
        wait_for(f'continuous native playback in {phase}', lambda: bridge('progress'),
                 140 if phase == 'continuous' else 34,
                 lambda data: data is not None and data['latest'] >= 83, interval=.6)
    except RuntimeError as error:
        failure = type(error).__name__
    finally:
        result = bridge('finish')
    ensure(result is not None and result['rows'], f'The Original renderer did not report any {phase} skirt poses')
    new_tokens = {row[1] for row in SEEK_ACK.finditer(device.native_mv_log(worker))} - old_tokens
    result.update(attach=arm, interrupted=bool(new_tokens), samplerTimeout=failure)
    return result


def capture_skirt_trace(device, pid, destination, configuration, tree, select, tap):
    worker, _ = wait_for('the signed GL 0540 Original worker', lambda: worker_ready(device, pid), 185, interval=1)
    device.require_same_apk_uid(pid, worker)
    ensure(set(device.original_mappings(worker)) == {'libunity.so', 'libil2cpp.so'}, 'The actor must run in original Unity')
    current = tree(device)
    clock = live_clock(current)
    start = None
    if clock and 0 <= clock[0] <= .22 and select(current, label=PLAY, enabled=True):
        anchor = clock[0]
    else:
        start = native_seek(device, worker, 0, tree, select, tap)
        anchor = start['director']
    proof = {'memberId':9, 'suitId':1000930001, 'originalRuntime':True, 'phaseStarts':{'continuous':start}, 'phases':{}}

    def save():
        destination.write_text(json.dumps(proof, allow_nan=False) + '\n', encoding='utf-8')

    with observe(device, worker, *configuration, skirt_trace=True) as bridge:
        continuous = sample_playback(device, worker, bridge, 'continuous', anchor, tree, select, tap)
        proof['phases']['continuous'] = continuous
        save()
        anchor_after_seek = native_seek(device, worker, 78.65, tree, select, tap)
        proof['phaseStarts']['seek'] = anchor_after_seek
        seek_trace = sample_playback(device, worker, bridge, 'seek', anchor_after_seek['director'], tree, select, tap)
        proof['phases']['seek'] = seek_trace
        save()
    device.require_pid(pid)
    ensure(device.renderer_pid(pid) == worker and any(APP in title for title in device.window_focus()),
           'The trace must retain the same original renderer and app session')
    proof['sameNativeWorker'] = True
    save()
    return {phase:{'rows':len(data['rows']), 'firstPlaying':data['firstPlaying'], 'lastPlaying':data['lastPlaying'],
                   'interrupted':data['interrupted'], 'samplerTimeout':data['samplerTimeout']}
            for phase, data in proof['phases'].items()}
